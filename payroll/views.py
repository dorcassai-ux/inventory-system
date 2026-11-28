"""
Payroll views: Admin (employee CRUD), Accountant (read employees, create payments, history).
"""
from django import forms
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, Sum
from django.http import HttpResponseForbidden
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from datetime import date, timedelta

from .models import Employee, SalaryPayment
from .forms import EmployeeForm, SalaryPaymentForm
from .services import create_expense_for_salary_payment

# Month names for payroll period dropdowns
MONTH_NAMES = ['January', 'February', 'March', 'April', 'May', 'June',
              'July', 'August', 'September', 'October', 'November', 'December']


def _payroll_period_choices():
    """Build (value, label) choices for payment period: last 24 months + next 2, e.g. 'January 2024'."""
    today = date.today()
    first = today.replace(day=1)
    choices = []
    for i in range(-2, 25):
        month = first.month + i
        year = first.year
        while month > 12:
            month -= 12
            year += 1
        while month < 1:
            month += 12
            year -= 1
        try:
            d = date(year, month, 1)
        except ValueError:
            continue
        label = d.strftime('%B %Y')
        choices.append((label, label))
    return list(reversed(choices))


def _payroll_years():
    """Years for filter: current ± 5."""
    y = date.today().year
    return list(range(y - 5, y + 2))


def _payroll_month_choices():
    """Month choices for filter: 1=January, ..., 12=December."""
    from calendar import month_name
    return [(i, month_name[i]) for i in range(1, 13)]


def _profile(request):
    return getattr(request.user, 'userprofile', None)


def _require_admin(request):
    profile = _profile(request)
    if not profile or not profile.is_admin:
        messages.error(request, "You don't have permission to access this page.")
        return None
    return profile


def _require_accountant(request):
    """Accountant or Admin can process payroll (create/edit payments). Manager = summary only."""
    profile = _profile(request)
    if not profile or not (profile.is_accountant or profile.is_admin):
        messages.error(request, "You don't have permission to access this page.")
        return None
    return profile


def _require_payroll_access(request):
    """Admin and Accountant: full access. Manager: summary/reports only (no employee edit, no create payment)."""
    profile = _profile(request)
    if not profile:
        return None
    if profile.is_admin or profile.is_accountant or profile.is_manager:
        return profile
    messages.error(request, "You don't have permission to access payroll.")
    return None


# ---------- Admin: Employee CRUD ----------

@login_required
def employee_list(request):
    """List employees for Payroll (accountant/manager). Admin is redirected to admin module employees."""
    profile = _require_payroll_access(request)
    if not profile:
        return redirect('dashboard')
    if profile.is_admin:
        return redirect('admin_employee_list')
    if profile.is_manager and not profile.is_accountant:
        return redirect('payroll:payroll_summary')

    qs = Employee.objects.filter(is_archived=False).order_by('-is_active', 'name')
    search = request.GET.get('search', '').strip()
    active_filter = request.GET.get('active', '')
    if search:
        qs = qs.filter(
            Q(name__icontains=search) |
            Q(employee_id__icontains=search) |
            Q(position__icontains=search) |
            Q(department__icontains=search)
        )
    if active_filter == '1':
        qs = qs.filter(is_active=True)
    elif active_filter == '0':
        qs = qs.filter(is_active=False)

    context = {
        'profile': profile,
        'employees': qs,
        'employee_count': qs.count(),
        'search': search,
        'active_filter': active_filter,
    }
    return render(request, 'payroll/employee_list.html', context)


@login_required
def employee_detail(request, pk):
    """View employee details and full payment history. Any payroll role can view."""
    profile = _require_payroll_access(request)
    if not profile:
        return redirect('dashboard')
    if profile.is_manager and not profile.is_accountant and not profile.is_admin:
        return redirect('payroll:payroll_summary')
    employee = get_object_or_404(Employee, pk=pk)
    payments = SalaryPayment.objects.filter(employee=employee).select_related('employee').order_by('-payment_date')
    context = {
        'profile': profile,
        'employee': employee,
        'payments': payments,
    }
    return render(request, 'payroll/employee_detail.html', context)


@login_required
@require_http_methods(['GET', 'POST'])
def employee_add(request):
    """Admin only: add employee."""
    profile = _require_admin(request)
    if not profile:
        return redirect('dashboard')

    if request.method == 'POST':
        form = EmployeeForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.created_by = request.user
            obj.save()
            messages.success(request, f'Employee {obj.name} added successfully.')
            return redirect('payroll:employee_list')
    else:
        form = EmployeeForm()
    return render(request, 'payroll/employee_form.html', {
        'profile': profile,
        'form': form,
        'title': 'Add Employee',
        'submit_label': 'Add Employee',
    })


@login_required
@require_http_methods(['GET', 'POST'])
def employee_edit(request, pk):
    """Admin only: edit employee (including deactivate via is_active)."""
    profile = _require_admin(request)
    if not profile:
        return redirect('dashboard')

    employee = get_object_or_404(Employee, pk=pk)
    if request.method == 'POST':
        form = EmployeeForm(request.POST, instance=employee)
        if form.is_valid():
            form.save()
            messages.success(request, f'Employee {employee.name} updated.')
            return redirect('payroll:employee_list')
    else:
        form = EmployeeForm(instance=employee)
    return render(request, 'payroll/employee_form.html', {
        'profile': profile,
        'form': form,
        'employee': employee,
        'title': 'Edit Employee',
        'submit_label': 'Save Changes',
    })


@login_required
@require_http_methods(['POST'])
def employee_deactivate(request, pk):
    """Admin only: soft-deactivate employee."""
    profile = _require_admin(request)
    if not profile:
        return redirect('dashboard')

    employee = get_object_or_404(Employee, pk=pk)
    employee.is_active = False
    employee.save(update_fields=['is_active', 'updated_at'])
    messages.success(request, f'{employee.name} has been deactivated.')
    return redirect('payroll:employee_list')


# ---------- Accountant: Payroll processing ----------

@login_required
@require_http_methods(['GET', 'POST'])
def salary_payment_create(request, employee_id=None):
    """Create salary payment. Pre-fill employee and previous month if GET with employee_id."""
    profile = _require_accountant(request)
    if not profile:
        return redirect('dashboard')

    employee = None
    if employee_id:
        employee = get_object_or_404(Employee, pk=employee_id, is_active=True)

    period_choices = _payroll_period_choices()
    if request.method == 'POST':
        form = SalaryPaymentForm(request.POST)
        form.fields['payment_period'].widget = forms.Select(choices=period_choices)
        if form.is_valid():
            try:
                sp = form.save(commit=False)
                sp.created_by = request.user
                sp.status = 'draft'
                sp.save()
                # Optional: "Approve & Pay" from form submit button
                action = request.POST.get('action', '')
                if action == 'approve_and_pay':
                    sp.status = 'paid'
                    sp.approved_by = request.user
                    sp.save()
                    create_expense_for_salary_payment(sp, recorded_by=request.user)
                    messages.success(request, f'Salary payment {sp.payment_id} approved and paid; expense recorded.')
                else:
                    messages.success(request, f'Salary payment {sp.payment_id} saved as draft.')
                return redirect('payroll:payment_detail', pk=sp.pk)
            except Exception as e:
                if 'unique' in str(e).lower() or 'duplicate' in str(e).lower():
                    messages.error(request, 'A payment for this employee and period already exists.')
                else:
                    messages.error(request, str(e))
    else:
        # Default period = previous month
        today = date.today()
        first_this_month = today.replace(day=1)
        prev_month = first_this_month.replace(month=first_this_month.month - 1) if first_this_month.month > 1 else first_this_month.replace(year=first_this_month.year - 1, month=12)
        period_str = prev_month.strftime('%B %Y')
        initial = {
            'payment_period': period_str,
            'payment_date': today,
            'employee': employee,
            'basic_salary': employee.monthly_salary if employee else None,
        }
        form = SalaryPaymentForm(initial=initial)
        if employee:
            form.fields['employee'].queryset = Employee.objects.filter(is_active=True).order_by('name')
        form.fields['payment_period'].widget = forms.Select(choices=_payroll_period_choices())

    return render(request, 'payroll/salary_payment_form.html', {
        'profile': profile,
        'form': form,
        'employee': employee,
        'period_choices': _payroll_period_choices(),
    })


@login_required
@require_http_methods(['GET', 'POST'])
def payment_edit(request, pk):
    """Edit draft payment only. Accountant/Admin."""
    profile = _require_accountant(request)
    if not profile:
        return redirect('dashboard')

    payment = get_object_or_404(SalaryPayment.objects.select_related('employee'), pk=pk)
    if payment.status != 'draft':
        messages.error(request, 'Only draft payments can be edited.')
        return redirect('payroll:payment_detail', pk=pk)

    period_choices = _payroll_period_choices()
    if request.method == 'POST':
        form = SalaryPaymentForm(request.POST, instance=payment)
        form.fields['payment_period'].widget = forms.Select(choices=period_choices)
        if form.is_valid():
            form.save()
            messages.success(request, f'Payment {payment.payment_id} updated.')
            return redirect('payroll:payment_detail', pk=pk)
    else:
        form = SalaryPaymentForm(instance=payment)
        form.fields['employee'].queryset = Employee.objects.filter(is_active=True).order_by('name')
        form.fields['payment_period'].widget = forms.Select(choices=period_choices)

    return render(request, 'payroll/salary_payment_form.html', {
        'profile': profile,
        'form': form,
        'employee': payment.employee,
        'payment': payment,
        'period_choices': period_choices,
        'is_edit': True,
    })


@login_required
def payment_list(request):
    """Payment history with filters. Manager: redirect to summary only."""
    profile = _require_payroll_access(request)
    if not profile:
        return redirect('dashboard')
    if profile.is_manager and not profile.is_accountant and not profile.is_admin:
        return redirect('payroll:payroll_summary')
    if not (profile.is_accountant or profile.is_admin):
        return redirect('dashboard')

    qs = SalaryPayment.objects.select_related('employee', 'created_by').all().order_by('-payment_date', '-created_at')
    emp_id = request.GET.get('employee', '')
    period = request.GET.get('period', '')
    status = request.GET.get('status', '')
    if emp_id:
        qs = qs.filter(employee_id=emp_id)
    if period:
        qs = qs.filter(payment_period__icontains=period)
    if status:
        qs = qs.filter(status=status)

    context = {
        'profile': profile,
        'payments': qs,
        'employees': Employee.objects.filter(is_active=True).order_by('name'),
        'filter_employee': emp_id,
        'filter_period': period,
        'filter_status': status,
    }
    return render(request, 'payroll/payment_list.html', context)


@login_required
def payment_detail(request, pk):
    """View single payment with full breakdown."""
    profile = _require_accountant(request)
    if not profile:
        return redirect('dashboard')

    payment = get_object_or_404(SalaryPayment.objects.select_related('employee', 'expense'), pk=pk)
    return render(request, 'payroll/payment_detail.html', {
        'profile': profile,
        'payment': payment,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def payment_approve_and_pay(request, pk):
    """Set status to paid and create expense. Accountant only."""
    profile = _require_accountant(request)
    if not profile:
        return redirect('dashboard')

    payment = get_object_or_404(SalaryPayment, pk=pk)
    if payment.status == 'paid':
        messages.info(request, 'This payment is already paid.')
        return redirect('payroll:payment_detail', pk=pk)
    if payment.status == 'cancelled':
        messages.error(request, 'Cancelled payments cannot be paid.')
        return redirect('payroll:payment_detail', pk=pk)

    if request.method == 'POST':
        payment.status = 'paid'
        payment.approved_by = request.user
        payment.save()
        create_expense_for_salary_payment(payment, recorded_by=request.user)
        messages.success(request, f'Payment {payment.payment_id} marked as paid and expense recorded.')
        return redirect('payroll:payment_detail', pk=pk)

    return render(request, 'payroll/payment_approve_confirm.html', {
        'profile': profile,
        'payment': payment,
    })


# ---------- Optional: Manager payroll summary ----------

@login_required
def payroll_summary(request):
    """Manager (or Admin/Accountant): Salary expense report and monthly tax summary for GRA."""
    profile = _profile(request)
    if not profile or not (profile.is_manager or profile.is_admin or profile.is_accountant):
        messages.error(request, "You don't have permission to view payroll summary.")
        return redirect('dashboard')

    period = request.GET.get('period', '')
    filter_month = request.GET.get('month', '')
    filter_year = request.GET.get('year', '')
    from calendar import month_name
    payments = SalaryPayment.objects.filter(status='paid').select_related('employee')
    if period:
        payments = payments.filter(payment_period__icontains=period)
    if filter_month and filter_year:
        month_str = month_name[int(filter_month)]
        payments = payments.filter(
            payment_period__icontains=month_str
        ).filter(payment_period__icontains=filter_year)
    elif filter_year:
        payments = payments.filter(payment_period__icontains=filter_year)
    total_salary = payments.aggregate(s=Sum('net_pay'))['s'] or 0
    total_employer_ssnit = payments.aggregate(s=Sum('employer_ssnit'))['s'] or 0
    total_paye = payments.aggregate(s=Sum('paye_tax'))['s'] or 0
    total_employee_ssnit = payments.aggregate(s=Sum('employee_ssnit'))['s'] or 0
    total_salary_expense = total_salary + total_employer_ssnit  # employer cost

    # Salary expense by department (same filter as payments)
    by_dept = list(payments.values('employee__department').annotate(
        total_net=Sum('net_pay'),
        total_employer=Sum('employer_ssnit'),
    ).order_by('-total_net'))
    for r in by_dept:
        r['department'] = r['employee__department'] or 'Unset'
        r['total_cost'] = (r['total_net'] or 0) + (r['total_employer'] or 0)

    # Monthly tax summary (last 12 months) for GRA
    from django.db.models.functions import TruncMonth
    monthly_tax = list(SalaryPayment.objects.filter(status='paid').annotate(
        month=TruncMonth('payment_date')
    ).values('month').annotate(
        paye=Sum('paye_tax'),
        emp_ssnit=Sum('employee_ssnit'),
        er_ssnit=Sum('employer_ssnit'),
    ).order_by('-month')[:12])

    context = {
        'profile': profile,
        'payments': list(payments[:100]),
        'total_salary': total_salary,
        'total_employer_ssnit': total_employer_ssnit,
        'total_paye': total_paye,
        'total_employee_ssnit': total_employee_ssnit,
        'total_salary_expense': total_salary_expense,
        'filter_period': period,
        'filter_month': filter_month,
        'filter_year': filter_year,
        'month_choices': _payroll_month_choices(),
        'year_choices': _payroll_years(),
        'by_department': by_dept,
        'monthly_tax_summary': monthly_tax,
    }
    return render(request, 'payroll/payroll_summary.html', context)
