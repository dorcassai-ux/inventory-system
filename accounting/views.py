from typing import cast

from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.forms import ModelChoiceField
from django.core.paginator import Paginator
from django.db.models import Sum, Count, Q, F
from django.db import IntegrityError, transaction
from django.db.utils import OperationalError, ProgrammingError
from django.http import JsonResponse, HttpResponse, HttpResponseForbidden
from django.utils import timezone
from datetime import date, timedelta
from decimal import Decimal

from .models import (
    VATCalculation, VATReturn, Expense, ExpenseCategory, TaxRate, Tax, PurchaseTax, TaxDeletionLog,
    Receivable, Payable, CustomerPayment, PaymentAllocation, SupplierPayment, SupplierPaymentAllocation,
    FinancialPeriod, FixedAsset, Budget,
)
from .forms import (
    VATCalculationForm, VATReturnForm, VATReturnUpdateForm, ExpenseForm, ExpenseCategoryForm,
    TaxRateForm, TaxForm, ReceivableForm, PayableForm, CustomerPaymentForm, SupplierPaymentForm, FinancialReportParamForm,
)
from sales.models import Sale, SaleItem, SaleTax, Customer, ReturnTransaction, Business
from sales.tax_service import get_default_business, compute_input_tax_on_exclusive_net
from inventory.models import Supplier, StockMovement

from .services.vat_period import (
    build_vat_dashboard_context,
    compute_vat_period_totals,
    output_vat_by_tax_name,
    snapshot_sales_purchases_for_period,
)
from .services.vat_return_pdf import build_vat_return_pdf


def _set_model_choice_queryset(form, field_name: str, queryset) -> None:
    cast(ModelChoiceField, form.fields[field_name]).queryset = queryset


def _load_pos_taxes_queryset():
    """Return (list|queryset, load_error). load_error True if DB schema/query failed."""
    try:
        qs = list(Tax.objects.select_related('business').order_by('business__name', 'name'))
        return qs, False
    except (OperationalError, ProgrammingError):
        return [], True


def _accountant_required(view_func):
    """Decorator: allow accountant, manager, or admin."""
    def wrapper(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not profile:
            messages.error(request, "Profile required.")
            return redirect('manager_module_home')
        if not profile.has_shop_backoffice:
            messages.error(request, "You don't have permission to access this page.")
            return redirect('manager_module_home' if getattr(settings, 'MINI_SHOP_MODE', True) else 'dashboard')
        return view_func(request, *args, **kwargs)
    return wrapper


@login_required
def index(request):
    """Accountant dashboard with real KPIs."""
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'mm_pl_statement')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    today = date.today()
    month_start = today.replace(day=1)
    # Total revenue (this month)
    total_revenue = Sale.objects.filter(
        sale_date__date__gte=month_start,
        sale_date__date__lte=today,
        status='completed'
    ).aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    # Total expenses (this month, approved)
    total_expenses = Expense.objects.filter(
        expense_date__gte=month_start,
        expense_date__lte=today,
        status='approved'
    ).aggregate(t=Sum('amount'))['t'] or Decimal('0')
    # Profit
    profit = total_revenue - total_expenses
    # Receivables (total outstanding)
    total_receivables = Receivable.objects.filter(balance__gt=0).aggregate(t=Sum('balance'))['t'] or Decimal('0')
    # Pending expenses (for approval)
    pending_expenses_count = Expense.objects.filter(status='pending').count()
    pending_expenses_amount = Expense.objects.filter(status='pending').aggregate(t=Sum('amount'))['t'] or Decimal('0')
    vat_returns = VATCalculation.objects.filter(is_filed=False).order_by('-period_end')[:5]
    # Chart: last 6 months revenue vs expenses (oldest to newest)
    chart_labels = []
    chart_revenue = []
    chart_expenses = []
    for i in range(6):
        d = today.replace(day=1)
        for _ in range(5 - i):  # 5 months ago, 4, 3, 2, 1, 0 (current)
            d = (d - timedelta(days=1)).replace(day=1)
        month_start_i = d
        month_end_i = (month_start_i + timedelta(days=31)).replace(day=1) - timedelta(days=1)
        if month_end_i > today:
            month_end_i = today
        chart_labels.append(month_start_i.strftime('%b %Y'))
        rev = Sale.objects.filter(sale_date__date__gte=month_start_i, sale_date__date__lte=month_end_i, status='completed').aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
        exp = Expense.objects.filter(expense_date__gte=month_start_i, expense_date__lte=month_end_i, status='approved').aggregate(t=Sum('amount'))['t'] or Decimal('0')
        chart_revenue.append(float(rev))
        chart_expenses.append(float(exp))
    expense_by_cat = list(Expense.objects.filter(expense_date__gte=month_start, expense_date__lte=today, status='approved').values('category__name').annotate(total=Sum('amount')).order_by('-total')[:8])
    chart_cat_labels = [x['category__name'] or 'Other' for x in expense_by_cat]
    chart_cat_values = [float(x['total']) for x in expense_by_cat]
    recent_expenses = Expense.objects.filter(status='approved').select_related('category').order_by('-expense_date')[:5]
    import json
    context = {
        'profile': profile,
        'total_revenue': total_revenue,
        'total_expenses': total_expenses,
        'profit': profit,
        'total_receivables': total_receivables,
        'pending_expenses_count': pending_expenses_count,
        'pending_expenses_amount': pending_expenses_amount,
        'vat_returns': vat_returns,
        'chart_labels': json.dumps(chart_labels),
        'chart_revenue': json.dumps(chart_revenue),
        'chart_expenses': json.dumps(chart_expenses),
        'chart_cat_labels': json.dumps(chart_cat_labels),
        'chart_cat_values': json.dumps(chart_cat_values),
        'recent_expenses': recent_expenses,
    }
    return render(request, 'core/dashboard_accounting.html', context)

@login_required
def expense_list(request):
    """List expenses with filters and approval actions."""
    from core.mini_shop import redirect_legacy_accounting
    resp = redirect_legacy_accounting(request, 'mm_expense_list')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    qs = Expense.objects.all().select_related('category', 'recorded_by', 'approved_by').order_by('-expense_date')
    status_filter = request.GET.get('status')
    category_filter = request.GET.get('category')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    if status_filter:
        qs = qs.filter(status=status_filter)
    if category_filter:
        qs = qs.filter(category_id=category_filter)
    if date_from:
        try:
            qs = qs.filter(expense_date__gte=date.fromisoformat(date_from))
        except ValueError:
            pass
    if date_to:
        try:
            qs = qs.filter(expense_date__lte=date.fromisoformat(date_to))
        except ValueError:
            pass
    categories = ExpenseCategory.objects.filter(is_active=True).order_by('name')
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    paginator = Paginator(qs, 25)
    try:
        page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        page = paginator.page(1)
    context = {
        'expenses': page,
        'categories': categories,
        'profile': profile,
        'status_filter': status_filter,
        'category_filter': category_filter,
        'date_from': date_from,
        'date_to': date_to,
        'expense_list_url': 'mm_expense_list',
        'expense_add_url': 'mm_expense_add',
        'via_manager_module': True,
    }
    return render(request, 'accounting/expense_list.html', context)


@login_required
def expense_add(request):
    """Add new expense (accountant module)."""
    from core.mini_shop import redirect_legacy_accounting
    resp = redirect_legacy_accounting(request, 'mm_expense_add')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.recorded_by = request.user
            if expense.status == 'pending' or expense.requires_approval:
                expense.status = 'pending'
            elif expense.status == 'draft':
                pass
            expense.save()
            messages.success(request, f'Expense {expense.expense_id} recorded.')
            return redirect('mm_expense_list')
    else:
        from django.conf import settings
        initial_status = 'approved' if getattr(settings, 'MINI_SHOP_MODE', True) and profile.has_shop_backoffice else 'draft'
        form = ExpenseForm(initial={'status': initial_status})
    _set_model_choice_queryset(
        form, 'category', ExpenseCategory.objects.filter(is_active=True).order_by('name')
    )
    context = {
        'form': form,
        'profile': profile,
        'expense_list_url': 'mm_expense_list',
        'via_manager_module': True,
    }
    return render(request, 'accounting/expense_form.html', context)


@login_required
def expense_edit(request, expense_id):
    """Edit expense (draft or pending only)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    expense = get_object_or_404(Expense, id=expense_id)
    if expense.status == 'approved':
        messages.error(request, "Approved expenses cannot be edited.")
        return redirect('expense_list')

    if request.method == 'POST':
        form = ExpenseForm(request.POST, request.FILES, instance=expense)
        if form.is_valid():
            form.save()
            messages.success(request, f'Expense {expense.expense_id} updated.')
            return redirect('expense_list')
    else:
        form = ExpenseForm(instance=expense)
    _set_model_choice_queryset(
        form, 'category', ExpenseCategory.objects.filter(is_active=True).order_by('name')
    )
    context = {'form': form, 'expense': expense, 'profile': profile}
    return render(request, 'accounting/expense_form.html', context)


@login_required
def expense_approve(request, expense_id):
    """Approve or reject expense (manager/accountant)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    expense = get_object_or_404(Expense, id=expense_id)
    if expense.status != 'pending':
        messages.warning(request, "Only pending expenses can be approved/rejected.")
        return redirect('expense_list')

    action = request.POST.get('action')  # approve or reject
    if request.method == 'POST' and action:
        notes = request.POST.get('approval_notes', '')
        if action == 'approve':
            expense.status = 'approved'
            expense.is_approved = True
            expense.approved_by = request.user
            expense.approved_at = timezone.now()
            expense.approval_notes = notes
            expense.save()
            messages.success(request, f'Expense {expense.expense_id} approved.')
        else:
            expense.status = 'rejected'
            expense.approved_by = request.user
            expense.approved_at = timezone.now()
            expense.approval_notes = notes
            expense.save()
            messages.success(request, f'Expense {expense.expense_id} rejected.')
        return redirect('expense_list')

    context = {'expense': expense, 'profile': profile}
    return render(request, 'accounting/expense_approve.html', context)


@login_required
def vat_returns(request):
    """VAT Returns Management"""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    from sales.models import Business
    default_business = Business.objects.order_by('id').first()
    if default_business and not default_business.vat_registered:
        messages.info(
            request,
            'VAT returns are only needed when your business is VAT registered. '
            'Enable this under Money → Tax setup.',
        )
        if getattr(request.resolver_match, 'url_name', None) == 'mm_vat_returns':
            return redirect('mm_tax_management')
        return redirect('tax_management')
    
    gra_vat_returns = VATReturn.objects.select_related('business').order_by('-period_end')

    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    gra_paginator = Paginator(gra_vat_returns, 15)
    try:
        gra_page = gra_paginator.page(int(request.GET.get('gra_page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        gra_page = gra_paginator.page(1)
    context = {
        'gra_vat_returns': gra_page,
        'profile': profile,
    }
    return render(request, 'accounting/vat_returns.html', context)


@login_required
def vat_legacy_snapshots(request):
    """Legacy VAT snapshots page (separate from GRA return workflow)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    qs = VATCalculation.objects.all().order_by('-period_end')
    status_filter = request.GET.get('status', '')
    if status_filter == 'filed':
        qs = qs.filter(is_filed=True)
    elif status_filter == 'pending':
        qs = qs.filter(is_filed=False)

    if request.method == 'POST':
        form = VATCalculationForm(request.POST)
        if form.is_valid():
            period_start = form.cleaned_data['period_start']
            period_end = form.cleaned_data['period_end']
            totals = compute_vat_period_totals(
                period_start,
                period_end,
                business=None,
                include_expense_input_vat=True,
            )
            vat_calc = form.save(commit=False)
            vat_calc.sales_vat = totals.output_vat
            vat_calc.purchase_vat = totals.total_input_vat
            vat_calc.net_vat = totals.net_vat
            vat_calc.created_by = request.user
            vat_calc.save()
            messages.success(request, 'Legacy VAT snapshot saved.')
            return redirect('vat_legacy_snapshots')
    else:
        form = VATCalculationForm()

    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    paginator = Paginator(qs, 15)
    try:
        page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        page = paginator.page(1)

    return render(request, 'accounting/vat_legacy_snapshots.html', {
        'vat_returns': page,
        'form': form,
        'status_filter': status_filter,
        'profile': profile,
    })


@login_required
def vat_return_generate(request):
    """Generate GRA-compliant VAT return for a period (output VAT from sales, input VAT from expenses)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    from sales.models import Business
    default_business = Business.objects.order_by('id').first()
    if default_business and not default_business.vat_registered:
        messages.info(request, 'Enable VAT registered under Tax setup before generating returns.')
        if getattr(request.resolver_match, 'url_name', None) == 'mm_vat_return_generate':
            return redirect('mm_tax_management')
        return redirect('tax_management')

    if request.method == 'POST':
        form = VATReturnForm(request.POST)
        if form.is_valid():
            period_start = form.cleaned_data['period_start']
            period_end = form.cleaned_data['period_end']
            bus = form.cleaned_data.get('business')
            require_inv = bool(form.cleaned_data.get('require_supplier_invoice_for_input'))
            totals = compute_vat_period_totals(
                period_start,
                period_end,
                business=bus,
                include_expense_input_vat=(bus is None),
                require_supplier_invoice_for_input=require_inv,
            )
            inv_in = totals.input_vat_inventory + totals.input_vat_legacy
            snap = snapshot_sales_purchases_for_period(period_start, period_end, business=bus)

            vat_return = form.save(commit=False)
            vat_return.output_vat = totals.output_vat
            vat_return.output_vat_nhil = totals.output_nhil
            vat_return.output_vat_getfund = totals.output_getfund
            vat_return.output_levies_other = totals.output_levies_other
            vat_return.input_vat_inventory = inv_in
            vat_return.input_vat_expenses = totals.input_vat_expenses
            vat_return.input_vat = totals.total_input_vat
            vat_return.other_input_taxes = totals.other_input_taxes
            vat_return.net_vat_payable = totals.net_vat
            vat_return.require_supplier_invoice_for_input = require_inv
            vat_return.taxpayer_snapshot_name = bus.name if bus else 'All businesses'
            vat_return.taxpayer_snapshot_tin = (bus.tin_number or '') if bus else ''
            vat_return.snapshot_total_sales_amount = snap['snapshot_total_sales_amount']
            vat_return.snapshot_taxable_supplies = snap['snapshot_taxable_supplies']
            vat_return.snapshot_exempt_zero_rated_sales = snap['snapshot_exempt_zero_rated_sales']
            vat_return.snapshot_total_purchase_cost = snap['snapshot_total_purchase_cost']
            adj = form.cleaned_data.get('adjustments_total')
            if adj is None:
                adj = Decimal('0')
            vat_return.adjustments_total = adj
            vat_return.filing_status = 'calculated'
            vat_return.created_by = request.user
            try:
                vat_return.save()
            except IntegrityError:
                messages.error(
                    request,
                    'A VAT return for this period (and business scope) already exists. Open it or choose different dates.',
                )
            else:
                messages.success(
                    request,
                    f'VAT return saved for {period_start} to {period_end}. Net VAT (VAT-like): GH₵{totals.net_vat}',
                )
                return redirect('vat_returns')
    else:
        form = VATReturnForm()
        # Default to current month
        today = date.today()
        form.initial = {
            'period_start': today.replace(day=1),
            'period_end': today,
            'period_type': 'monthly',
        }
    context = {'form': form, 'profile': profile}
    return render(request, 'accounting/vat_return_generate.html', context)


@login_required
def revenue_list(request):
    """Revenue/sales list with filters, summary, expense made, money left, and category breakdown."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_sales_report')
    if resp:
        return resp
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    qs = Sale.objects.filter(status='completed').select_related('customer', 'created_by').order_by('-sale_date')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    search = request.GET.get('search', '').strip()
    date_from_obj = None
    date_to_obj = None
    if date_from:
        try:
            date_from_obj = date.fromisoformat(date_from)
            qs = qs.filter(sale_date__date__gte=date_from_obj)
        except ValueError:
            pass
    if date_to:
        try:
            date_to_obj = date.fromisoformat(date_to)
            qs = qs.filter(sale_date__date__lte=date_to_obj)
        except ValueError:
            pass
    if search:
        q = Q(customer__name__icontains=search) | Q(invoice_number__icontains=search)
        if str(search).isdigit():
            q |= Q(id=int(search))
        qs = qs.filter(q)
    summary = qs.aggregate(
        total=Sum('total_amount'),
        vat=Sum('vat_amount'),
        nhil=Sum('nhil_amount'),
        getfund=Sum('getfund_amount'),
        count=Count('id'),
    )
    total_revenue = summary['total'] or Decimal('0')
    # Only include taxes that are active in TaxRate (from database)
    active_taxes = list(TaxRate.objects.filter(is_active=True).order_by('code'))
    tax_amount_by_code = {
        'VAT': summary['vat'] or Decimal('0'),
        'NHIL': summary['nhil'] or Decimal('0'),
        'GETFUND': summary['getfund'] or Decimal('0'),
    }
    total_tax = Decimal('0')
    tax_breakdown = []
    for tr in active_taxes:
        amt = tax_amount_by_code.get(tr.code, Decimal('0'))
        total_tax += amt
        tax_breakdown.append({'code': tr.code, 'name': tr.name, 'amount': amt})
    # Expense made in same period (approved only)
    expense_qs = Expense.objects.filter(status='approved')
    if date_from_obj:
        expense_qs = expense_qs.filter(expense_date__gte=date_from_obj)
    if date_to_obj:
        expense_qs = expense_qs.filter(expense_date__lte=date_to_obj)
    expense_summary = expense_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0')
    money_left = total_revenue - total_tax - expense_summary
    # Category breakdown: only active taxes (from DB), then expense categories
    category_breakdown = [{'category': tb['name'], 'type': 'Tax', 'amount': tb['amount']} for tb in tax_breakdown]
    for cat in ExpenseCategory.objects.filter(is_active=True).order_by('name'):
        cat_total = expense_qs.filter(category=cat).aggregate(t=Sum('amount'))['t'] or Decimal('0')
        category_breakdown.append({'category': cat.name, 'type': 'Expense', 'amount': cat_total})
    paginator = Paginator(qs, 25)
    page_num = request.GET.get('page', 1)
    try:
        page = paginator.page(int(page_num))
    except (PageNotAnInteger, ValueError, EmptyPage):
        page = paginator.page(1)
    context = {
        'sales': page,
        'summary': summary,
        'tax_breakdown': tax_breakdown,
        'expense_made': expense_summary,
        'money_left': money_left,
        'total_tax': total_tax,
        'category_breakdown': category_breakdown,
        'profile': profile,
        'date_from': date_from,
        'date_to': date_to,
        'search': search,
    }
    return render(request, 'accounting/revenue_list.html', context)

@login_required
def view_gra_vat_return(request, pk):
    """Saved GRA VAT return detail + tax-line breakdown (Tax Management data)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    gra = get_object_or_404(VATReturn, pk=pk)
    bus = gra.business
    ps, pe = gra.period_start, gra.period_end

    output_by_tax = output_vat_by_tax_name(ps, pe, business=bus)

    purchase_taxes = PurchaseTax.objects.filter(
        movement__movement_type='purchase',
        movement__is_reversed=False,
        movement__created_at__date__gte=ps,
        movement__created_at__date__lte=pe,
    )
    if bus:
        purchase_taxes = purchase_taxes.filter(business=bus)
    if gra.require_supplier_invoice_for_input:
        purchase_taxes = purchase_taxes.filter(
            Q(movement__supplier_invoice_number__isnull=False)
            & ~Q(movement__supplier_invoice_number='')
        )
    input_by_tax = (
        purchase_taxes.values('tax_name', 'tax_category')
        .annotate(total=Sum('tax_amount'))
        .order_by('tax_category', 'tax_name')
    )

    context = {
        'gra': gra,
        'output_by_tax': output_by_tax,
        'input_by_tax': input_by_tax,
        'profile': profile,
    }
    return render(request, 'accounting/view_gra_vat_return.html', context)


@login_required
def view_vat_return(request, vat_id):
    """Legacy VAT calculation snapshot — summary sales list for the period."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    vat_calc = get_object_or_404(VATCalculation, id=vat_id)
    sales = (
        Sale.objects.filter(
            sale_date__date__gte=vat_calc.period_start,
            sale_date__date__lte=vat_calc.period_end,
            status='completed',
        )
        .select_related('customer', 'business')
        .order_by('-sale_date')
    )

    context = {
        'vat_calc': vat_calc,
        'sales': sales,
        'profile': profile,
    }
    return render(request, 'accounting/view_vat_return.html', context)


@login_required
def vat_dashboard(request):
    """GRA-style VAT dashboard — single source via build_vat_dashboard_context."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    today = date.today()
    df_s = request.GET.get('date_from', today.replace(day=1).isoformat())
    dt_s = request.GET.get('date_to', today.isoformat())
    try:
        d0, d1 = date.fromisoformat(df_s), date.fromisoformat(dt_s)
    except ValueError:
        d0, d1 = today.replace(day=1), today
    if d0 > d1:
        d0, d1 = d1, d0

    bus = None
    bid = request.GET.get('business')
    if bid and str(bid).isdigit():
        bus = Business.objects.filter(pk=int(bid)).first()
    strict = request.GET.get('strict_invoice') == '1'

    bundle = build_vat_dashboard_context(
        d0, d1, business=bus, require_supplier_invoice_for_input=strict,
    )
    tot = bundle['totals']
    snap = bundle['snapshot']

    import json

    chart_vat_json = json.dumps({
        'labels': ['Output VAT (VAT-like)', 'Input VAT (total)', 'Net VAT'],
        'data': [float(tot.output_vat), float(tot.total_input_vat), float(tot.net_vat)],
    })
    chart_sp_json = json.dumps({
        'labels': ['Total sales', 'Purchase cost (scope)'],
        'data': [float(snap['snapshot_total_sales_amount']), float(snap['snapshot_total_purchase_cost'])],
    })
    pie_labels = ['Output VAT', 'Other output levies', 'Input VAT', 'Other input taxes']
    pie_data = [
        float(tot.output_vat),
        float(tot.other_output_taxes),
        float(tot.total_input_vat),
        float(tot.other_input_taxes),
    ]
    chart_pie_json = json.dumps({'labels': pie_labels, 'data': pie_data})

    context = {
        'profile': profile,
        'bundle': bundle,
        'date_from': d0.isoformat(),
        'date_to': d1.isoformat(),
        'business': bus,
        'businesses': Business.objects.order_by('name'),
        'strict_invoice': strict,
        'chart_vat_json': chart_vat_json,
        'chart_sp_json': chart_sp_json,
        'chart_pie_json': chart_pie_json,
    }
    return render(request, 'accounting/vat_dashboard.html', context)


@login_required
def vat_return_pdf(request, pk):
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')
    vr = get_object_or_404(VATReturn, pk=pk)
    pdf_bytes = build_vat_return_pdf(vr)
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="vat-return-{vr.pk}.pdf"'
    return response


@login_required
def vat_return_edit(request, pk):
    """Adjustments, notes, filing status, and in-system declaration."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    vr = get_object_or_404(VATReturn, pk=pk)
    if request.method == 'POST':
        form = VATReturnUpdateForm(request.POST, instance=vr)
        if form.is_valid():
            vr = form.save(commit=False)
            if request.POST.get('declare'):
                vr.declared_at = timezone.now()
            vr.save()
            messages.success(request, 'VAT return updated.')
            return redirect('view_gra_vat_return', pk=vr.pk)
    else:
        form = VATReturnUpdateForm(instance=vr)
    return render(request, 'accounting/vat_return_edit.html', {
        'form': form, 'gra': vr, 'profile': profile,
    })


def _recoverable_input_vat_for_movement(m: StockMovement) -> Decimal:
    """Sum VAT_LIKE purchase tax lines; if none, fall back to movement.input_vat_amount."""
    vat_like: Decimal = sum(
        (pt.tax_amount for pt in m.purchase_taxes.all() if pt.tax_category == Tax.Category.VAT_LIKE),
        Decimal('0'),
    )
    if vat_like == 0 and (m.input_vat_amount or 0) != 0:
        return Decimal(m.input_vat_amount or 0)
    return Decimal(vat_like)


@login_required
def purchase_supplier_invoices(request):
    """Record supplier tax invoice on purchase movements (finance step)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    if request.method == 'POST':
        mid = request.POST.get('movement_id')
        inv = (request.POST.get('invoice_number') or '').strip()
        d_raw = (request.POST.get('invoice_date') or '').strip()
        if mid and inv:
            m = get_object_or_404(StockMovement, pk=int(mid), movement_type='purchase')
            m.supplier_invoice_number = inv[:100]
            if d_raw:
                try:
                    m.supplier_invoice_date = date.fromisoformat(d_raw)
                except ValueError:
                    pass
            m.supplier_invoice_recorded_by = request.user
            m.supplier_invoice_recorded_at = timezone.now()
            m.save()
            messages.success(request, f'Invoice {inv} recorded on {m.movement_id}.')
        return redirect('purchase_supplier_invoices')

    pending = (
        StockMovement.objects.filter(movement_type='purchase', is_reversed=False)
        .filter(Q(supplier_invoice_number__isnull=True) | Q(supplier_invoice_number=''))
        .select_related('product', 'created_by')
        .prefetch_related('purchase_taxes')
        .order_by('-created_at')[:250]
    )
    for m in pending:
        m.recoverable_input_vat_display = _recoverable_input_vat_for_movement(m)

    recorded_qs = (
        StockMovement.objects.filter(movement_type='purchase', is_reversed=False)
        .filter(Q(supplier_invoice_number__isnull=False) & ~Q(supplier_invoice_number=''))
        .select_related('product', 'created_by', 'supplier_invoice_recorded_by')
        .prefetch_related('purchase_taxes')
        .order_by('-supplier_invoice_recorded_at', '-created_at')
    )
    rec_from = (request.GET.get('recorded_from') or '').strip()
    rec_to = (request.GET.get('recorded_to') or '').strip()
    try:
        if rec_from:
            recorded_qs = recorded_qs.filter(supplier_invoice_recorded_at__date__gte=date.fromisoformat(rec_from))
        if rec_to:
            recorded_qs = recorded_qs.filter(supplier_invoice_recorded_at__date__lte=date.fromisoformat(rec_to))
    except ValueError:
        pass

    paginator = Paginator(recorded_qs, 50)
    page_obj = paginator.get_page(request.GET.get('page'))
    for m in page_obj:
        m.recoverable_input_vat_display = _recoverable_input_vat_for_movement(m)

    return render(request, 'accounting/purchase_supplier_invoices.html', {
        'pending': pending,
        'recorded_page': page_obj,
        'recorded_from': rec_from,
        'recorded_to': rec_to,
        'profile': profile,
    })


@login_required
def purchase_supplier_invoice_detail(request, pk):
    """Single purchase movement: supplier invoice metadata + input tax lines (GRA audit trail)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    m = get_object_or_404(
        StockMovement.objects.filter(movement_type='purchase', is_reversed=False)
        .select_related('product', 'created_by', 'supplier_invoice_recorded_by', 'batch')
        .prefetch_related('purchase_taxes__business'),
        pk=pk,
    )

    if request.method == 'POST' and request.POST.get('action') == 'apply_exclusive_input_tax':
        if not m.supplier_invoice_number:
            messages.error(
                request,
                'Record the supplier tax invoice number first (link it to this movement from Supplier invoices).',
            )
            return redirect('purchase_supplier_invoice_detail', pk=pk)
        biz = get_default_business()
        if not biz or not getattr(biz, 'vat_registered', False):
            messages.error(request, 'VAT-registered business is required in Tax / Business settings.')
            return redirect('purchase_supplier_invoice_detail', pk=pk)
        with transaction.atomic():
            locked = (
                StockMovement.objects.select_for_update()
                .filter(pk=m.pk, movement_type='purchase', is_reversed=False)
                .first()
            )
            if not locked:
                messages.error(request, 'Movement not found.')
                return redirect('purchase_supplier_invoices')
            if locked.purchase_taxes.exists():
                messages.error(request, 'Purchase tax lines already exist for this movement.')
                return redirect('purchase_supplier_invoice_detail', pk=pk)
            if (locked.total_cost or Decimal('0')) <= 0:
                messages.error(request, 'Net stock cost must be greater than zero.')
                return redirect('purchase_supplier_invoice_detail', pk=pk)
            res = compute_input_tax_on_exclusive_net(business=biz, net_total=locked.total_cost)
            if not res.lines:
                messages.warning(
                    request,
                    'No active taxes are configured for the default business — add taxes under Tax Management.',
                )
                return redirect('purchase_supplier_invoice_detail', pk=pk)
            PurchaseTax.objects.bulk_create(
                [
                    PurchaseTax(
                        movement=locked,
                        business_id=biz.pk,
                        tax_name=ln.name,
                        tax_rate=ln.rate,
                        tax_amount=ln.amount,
                        tax_category=getattr(ln, 'category', Tax.Category.VAT_LIKE),
                    )
                    for ln in res.lines
                ]
            )
            vat_like = sum(
                (ln.amount for ln in res.lines if getattr(ln, 'category', '') == Tax.Category.VAT_LIKE),
                Decimal('0'),
            ).quantize(Decimal('0.01'))
            locked.input_vat_amount = vat_like
            locked.save(update_fields=['input_vat_amount'])
        messages.success(
            request,
            'Input tax lines were saved from the net stock cost using your Tax Management rates.',
        )
        return redirect('purchase_supplier_invoice_detail', pk=pk)

    purchase_taxes = list(m.purchase_taxes.all().order_by('id'))
    vat_like_total = sum(
        (pt.tax_amount for pt in purchase_taxes if pt.tax_category == Tax.Category.VAT_LIKE),
        Decimal('0'),
    )
    other_input_total = sum(
        (pt.tax_amount for pt in purchase_taxes if pt.tax_category != Tax.Category.VAT_LIKE),
        Decimal('0'),
    )
    if not purchase_taxes and (m.input_vat_amount or 0):
        vat_like_total = m.input_vat_amount or Decimal('0')

    biz = get_default_business()
    exclusive_preview = None
    can_show_exclusive_preview = (
        not purchase_taxes
        and (m.total_cost or Decimal('0')) > 0
        and biz
        and getattr(biz, 'vat_registered', False)
    )
    if can_show_exclusive_preview and biz is not None:
        exclusive_preview = compute_input_tax_on_exclusive_net(business=biz, net_total=m.total_cost)

    return render(request, 'accounting/purchase_supplier_invoice_detail.html', {
        'm': m,
        'purchase_taxes': purchase_taxes,
        'vat_like_total': vat_like_total,
        'other_input_total': other_input_total,
        'profile': profile,
        'default_business': biz,
        'exclusive_preview': exclusive_preview,
        'can_apply_exclusive_input_tax': can_show_exclusive_preview and bool(m.supplier_invoice_number),
    })


@login_required
def gra_tax_compliance(request):
    """
    Single reference for how input/output tax is calculated and stored (GRA-oriented controls).
    Not legal advice — your adviser confirms filing obligations.
    """
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')
    return render(request, 'accounting/gra_tax_compliance.html', {'profile': profile})


@login_required
def pl_statement(request):
    """Profit & Loss Statement. Supports period (month/quarter/year) or date_from/date_to filter."""
    from core.mini_shop import redirect_legacy_accounting
    resp = redirect_legacy_accounting(request, 'mm_pl_statement')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')
    
    period = request.GET.get('period', 'month')
    basis = request.GET.get('basis', 'accrual')  # accrual or cash
    date_from_str = request.GET.get('date_from', '').strip()
    date_to_str = request.GET.get('date_to', '').strip()
    
    today = date.today()
    
    if date_from_str and date_to_str:
        try:
            start_date = date.fromisoformat(date_from_str)
            end_date = date.fromisoformat(date_to_str)
            if start_date > end_date:
                start_date, end_date = end_date, start_date
            prev_days = (end_date - start_date).days + 1
            prev_end = start_date - timedelta(days=1)
            prev_start = prev_end - timedelta(days=prev_days - 1)
        except ValueError:
            date_from_str = date_to_str = ''
            start_date = today.replace(day=1)
            end_date = today
            prev_start = (start_date - timedelta(days=1)).replace(day=1)
            prev_end = start_date - timedelta(days=1)
    else:
        date_from_str = date_to_str = ''
        if period == 'month':
            start_date = today.replace(day=1)
            end_date = today
            prev_start = (start_date - timedelta(days=1)).replace(day=1)
            prev_end = start_date - timedelta(days=1)
        elif period == 'quarter':
            quarter_start_month = ((today.month - 1) // 3) * 3 + 1
            start_date = today.replace(month=quarter_start_month, day=1)
            end_date = today
            prev_start = (start_date - timedelta(days=90)).replace(day=1)
            prev_end = start_date - timedelta(days=1)
        else:  # year
            start_date = today.replace(month=1, day=1)
            end_date = today
            prev_start = (start_date - timedelta(days=365)).replace(day=1)
            prev_end = start_date - timedelta(days=1)
    
    # Revenue
    if basis == 'accrual':
        revenue = Sale.objects.filter(
            sale_date__date__gte=start_date,
            sale_date__date__lte=end_date,
            status='completed'
        ).aggregate(total=Sum('total_amount'))['total'] or 0
        
        prev_revenue = Sale.objects.filter(
            sale_date__date__gte=prev_start,
            sale_date__date__lte=prev_end,
            status='completed'
        ).aggregate(total=Sum('total_amount'))['total'] or 0
    else:  # cash basis
        revenue = Sale.objects.filter(
            sale_date__date__gte=start_date,
            sale_date__date__lte=end_date,
            status='completed',
            payment_method__in=['cash', 'card']
        ).aggregate(total=Sum('total_amount'))['total'] or 0
        
        prev_revenue = Sale.objects.filter(
            sale_date__date__gte=prev_start,
            sale_date__date__lte=prev_end,
            status='completed',
            payment_method__in=['cash', 'card']
        ).aggregate(total=Sum('total_amount'))['total'] or 0
    
    # Less: returns/refunds (processed in period) – reduces revenue
    returns_refund = ReturnTransaction.objects.filter(
        status__in=['processed', 'refunded'],
        processed_at__date__gte=start_date,
        processed_at__date__lte=end_date
    ).aggregate(total=Sum('refund_amount'))['total'] or Decimal('0')
    prev_returns_refund = ReturnTransaction.objects.filter(
        status__in=['processed', 'refunded'],
        processed_at__date__gte=prev_start,
        processed_at__date__lte=prev_end
    ).aggregate(total=Sum('refund_amount'))['total'] or Decimal('0')
    revenue = revenue - returns_refund
    prev_revenue = prev_revenue - prev_returns_refund
    
    # Cost of Goods Sold (prefer frozen snapshot; fallback for legacy rows without snapshot)
    cogs_qs = SaleItem.objects.filter(
        sale__sale_date__date__gte=start_date,
        sale__sale_date__date__lte=end_date,
        sale__status='completed'
    )
    cogs_from_snapshot = cogs_qs.aggregate(total=Sum('cogs_amount'))['total'] or Decimal('0')
    cogs_legacy = cogs_qs.filter(cogs_amount__isnull=True).aggregate(
        total=Sum(F('quantity') * F('product__cost_price'))
    )['total'] or Decimal('0')
    cogs = cogs_from_snapshot + cogs_legacy
    
    # Gross Profit
    gross_profit = revenue - cogs
    gross_margin = (gross_profit / revenue * 100) if revenue > 0 else 0
    
    # Operating Expenses
    operating_expenses = Expense.objects.filter(
        expense_date__gte=start_date,
        expense_date__lte=end_date,
        is_approved=True
    ).aggregate(total=Sum('amount'))['total'] or 0
    
    # Net Profit
    net_profit = gross_profit - operating_expenses
    net_margin = (net_profit / revenue * 100) if revenue > 0 else 0
    
    # Previous period comparison
    prev_cogs_qs = SaleItem.objects.filter(
        sale__sale_date__date__gte=prev_start,
        sale__sale_date__date__lte=prev_end,
        sale__status='completed'
    )
    prev_cogs_from_snapshot = prev_cogs_qs.aggregate(total=Sum('cogs_amount'))['total'] or Decimal('0')
    prev_cogs_legacy = prev_cogs_qs.filter(cogs_amount__isnull=True).aggregate(
        total=Sum(F('quantity') * F('product__cost_price'))
    )['total'] or Decimal('0')
    prev_cogs = prev_cogs_from_snapshot + prev_cogs_legacy
    
    prev_gross_profit = prev_revenue - prev_cogs
    prev_operating_expenses = Expense.objects.filter(
        expense_date__gte=prev_start,
        expense_date__lte=prev_end,
        is_approved=True
    ).aggregate(total=Sum('amount'))['total'] or 0
    prev_net_profit = prev_gross_profit - prev_operating_expenses
    
    context = {
        'period': period,
        'basis': basis,
        'start_date': start_date,
        'end_date': end_date,
        'date_from': date_from_str,
        'date_to': date_to_str,
        'revenue': revenue,
        'returns_refund': returns_refund,
        'cogs': cogs,
        'cogs_snapshot_amount': cogs_from_snapshot,
        'cogs_legacy_amount': cogs_legacy,
        'gross_profit': gross_profit,
        'gross_margin': gross_margin,
        'operating_expenses': operating_expenses,
        'net_profit': net_profit,
        'net_margin': net_margin,
        'prev_revenue': prev_revenue,
        'prev_net_profit': prev_net_profit,
        'revenue_change': ((revenue - prev_revenue) / prev_revenue * 100) if prev_revenue > 0 else 0,
        'profit_change': ((net_profit - prev_net_profit) / abs(prev_net_profit) * 100) if prev_net_profit != 0 else 0,
        'profile': profile,
    }
    return render(request, 'accounting/pl_statement.html', context)

@login_required
def receivables_aging(request):
    """Receivables Aging Report. Optional date range filter on due_date."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')
    
    today = date.today()
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    date_from_obj = None
    date_to_obj = None
    if date_from:
        try:
            date_from_obj = date.fromisoformat(date_from)
        except ValueError:
            pass
    if date_to:
        try:
            date_to_obj = date.fromisoformat(date_to)
        except ValueError:
            pass

    # Get all receivables (optionally filter by due date range)
    receivables = Receivable.objects.filter(
        balance__gt=0
    ).select_related('customer', 'invoice').order_by('due_date')
    if date_from_obj:
        receivables = receivables.filter(due_date__gte=date_from_obj)
    if date_to_obj:
        receivables = receivables.filter(due_date__lte=date_to_obj)
    
    # Age buckets
    current = receivables.filter(due_date__gte=today)
    days_30 = receivables.filter(
        due_date__lt=today,
        due_date__gte=today - timedelta(days=30)
    )
    days_60 = receivables.filter(
        due_date__lt=today - timedelta(days=30),
        due_date__gte=today - timedelta(days=60)
    )
    days_90 = receivables.filter(
        due_date__lt=today - timedelta(days=60),
        due_date__gte=today - timedelta(days=90)
    )
    days_over_90 = receivables.filter(due_date__lt=today - timedelta(days=90))
    
    # Calculate totals
    aging_summary = {
        'current': current.aggregate(total=Sum('balance'))['total'] or 0,
        'days_30': days_30.aggregate(total=Sum('balance'))['total'] or 0,
        'days_60': days_60.aggregate(total=Sum('balance'))['total'] or 0,
        'days_90': days_90.aggregate(total=Sum('balance'))['total'] or 0,
        'over_90': days_over_90.aggregate(total=Sum('balance'))['total'] or 0,
    }
    aging_summary['total'] = sum(aging_summary.values())

    from django.core.paginator import Paginator
    paginator = Paginator(receivables, 25)
    page = request.GET.get('page', 1)
    receivables_page = paginator.get_page(page)
    
    context = {
        'receivables': receivables,
        'receivables_page': receivables_page,
        'current': current,
        'days_30': days_30,
        'days_60': days_60,
        'days_90': days_90,
        'days_over_90': days_over_90,
        'aging_summary': aging_summary,
        'profile': profile,
        'date_from': date_from or '',
        'date_to': date_to or '',
    }
    return render(request, 'accounting/receivables_aging.html', context)


@login_required
def payment_allocate(request):
    """Customer payment entry and allocation to open invoices (receivables)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    from django.db import transaction

    # All active customers for dropdown (so list is always populated)
    all_customers = Customer.objects.filter(is_active=True).order_by('name')
    # Customers with open receivables (for message when none)
    customers_with_ar = Customer.objects.filter(
        receivables__balance__gt=0
    ).distinct().order_by('name')

    customer_id = request.GET.get('customer_id') or request.POST.get('customer_id')
    customer = None
    open_receivables = []

    if customer_id:
        try:
            customer = Customer.objects.get(pk=int(customer_id))
            open_receivables = list(
                Receivable.objects.filter(customer=customer, balance__gt=0)
                .select_related('invoice').order_by('due_date')
            )
        except (ValueError, Customer.DoesNotExist):
            customer = None
            open_receivables = []

    # POST: save payment and allocations
    if request.method == 'POST' and customer and request.POST.get('action') == 'save_payment':
        payment_form = CustomerPaymentForm(request.POST)
        if payment_form.is_valid():
            amount = payment_form.cleaned_data['amount']
            auto_allocate = request.POST.get('auto_allocate') == 'on'
            with transaction.atomic():
                payment = payment_form.save(commit=False)
                payment.recorded_by = request.user
                payment.customer = customer
                payment.save()

                if auto_allocate:
                    remaining = amount
                    for rec in open_receivables:
                        if remaining <= 0 or rec.balance <= 0:
                            break
                        alloc_amt = min(remaining, rec.balance)
                        PaymentAllocation.objects.create(
                            payment=payment, receivable=rec, amount_allocated=alloc_amt
                        )
                        rec.paid_amount += alloc_amt
                        rec.balance = rec.amount - rec.paid_amount
                        rec.update_status()
                        remaining -= alloc_amt
                else:
                    for rec in open_receivables:
                        key = f'allocation_{rec.pk}'
                        val = request.POST.get(key)
                        if not val:
                            continue
                        try:
                            alloc_amt = Decimal(val)
                        except (ValueError, TypeError):
                            continue
                        if alloc_amt <= 0 or alloc_amt > rec.balance:
                            continue
                        PaymentAllocation.objects.create(
                            payment=payment, receivable=rec, amount_allocated=alloc_amt
                        )
                        rec.paid_amount += alloc_amt
                        rec.balance = rec.amount - rec.paid_amount
                        rec.update_status()

            messages.success(request, f'Payment of GH₵{amount} recorded and allocated.')
            return redirect('receivables_aging')
        # form invalid: fall through to show form again with errors
    elif request.method == 'POST' and customer_id and request.POST.get('action') == 'select_customer':
        return redirect(reverse('payment_allocate') + '?customer_id=' + str(customer_id))

    payment_form = CustomerPaymentForm(initial={'payment_date': date.today()})
    _set_model_choice_queryset(payment_form, 'customer', customers_with_ar)
    if customer:
        payment_form.fields['customer'].initial = customer.pk

    context = {
        'profile': profile,
        'all_customers': all_customers,
        'customers_with_ar': customers_with_ar,
        'customer': customer,
        'open_receivables': open_receivables,
        'payment_form': payment_form,
    }
    return render(request, 'accounting/payment_allocate.html', context)


@login_required
def payables_aging(request):
    """Payables Aging Report"""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')
    
    today = date.today()
    
    payables = Payable.objects.filter(
        balance__gt=0
    ).select_related('supplier').order_by('due_date')
    
    # Age buckets
    current = payables.filter(due_date__gte=today)
    days_30 = payables.filter(
        due_date__lt=today,
        due_date__gte=today - timedelta(days=30)
    )
    days_60 = payables.filter(
        due_date__lt=today - timedelta(days=30),
        due_date__gte=today - timedelta(days=60)
    )
    days_90 = payables.filter(
        due_date__lt=today - timedelta(days=60),
        due_date__gte=today - timedelta(days=90)
    )
    days_over_90 = payables.filter(due_date__lt=today - timedelta(days=90))
    
    aging_summary = {
        'current': current.aggregate(total=Sum('balance'))['total'] or 0,
        'days_30': days_30.aggregate(total=Sum('balance'))['total'] or 0,
        'days_60': days_60.aggregate(total=Sum('balance'))['total'] or 0,
        'days_90': days_90.aggregate(total=Sum('balance'))['total'] or 0,
        'over_90': days_over_90.aggregate(total=Sum('balance'))['total'] or 0,
    }
    aging_summary['total'] = sum(aging_summary.values())

    from django.core.paginator import Paginator
    paginator = Paginator(payables, 25)
    page = request.GET.get('page', 1)
    payables_page = paginator.get_page(page)
    
    _attach_payable_tax_breakdown(payables_page)
    context = {
        'payables': payables,
        'payables_page': payables_page,
        'current': current,
        'days_30': days_30,
        'days_60': days_60,
        'days_90': days_90,
        'days_over_90': days_over_90,
        'aging_summary': aging_summary,
        'profile': profile,
    }
    return render(request, 'accounting/payables_aging.html', context)


@login_required
def supplier_payment_allocate(request):
    """Simple supplier payment entry with automatic allocation to oldest open payables."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission.")
        return redirect('manager_module_home')

    supplier_id = request.GET.get('supplier_id') or request.POST.get('supplier_id')
    supplier = None
    open_payables = []
    if supplier_id:
        try:
            supplier = Supplier.objects.get(pk=int(supplier_id))
            open_payables = list(
                Payable.objects.filter(supplier=supplier, balance__gt=0).order_by('due_date', 'id')
            )
            _attach_payable_tax_breakdown(open_payables)
        except (ValueError, Supplier.DoesNotExist):
            supplier = None
            open_payables = []

    if request.method == 'POST' and request.POST.get('action') == 'save_supplier_payment':
        form = SupplierPaymentForm(request.POST)
        if form.is_valid():
            chosen_supplier = form.cleaned_data['supplier']
            amount = form.cleaned_data['amount']
            with transaction.atomic():
                payment = form.save(commit=False)
                payment.recorded_by = request.user
                payment.save()

                remaining = amount
                payables_qs = Payable.objects.select_for_update().filter(
                    supplier=chosen_supplier, balance__gt=0
                ).order_by('due_date', 'id')
                for p in payables_qs:
                    if remaining <= 0:
                        break
                    alloc_amt = min(remaining, p.balance)
                    if alloc_amt <= 0:
                        continue
                    SupplierPaymentAllocation.objects.create(
                        payment=payment,
                        payable=p,
                        amount_allocated=alloc_amt,
                    )
                    p.paid_amount += alloc_amt
                    p.balance = p.amount - p.paid_amount
                    p.update_status()
                    remaining -= alloc_amt

            if remaining > 0:
                messages.warning(
                    request,
                    f'Payment saved. GH₵{remaining:.2f} is unallocated because no open payables remain for this supplier.',
                )
            else:
                messages.success(request, 'Supplier payment recorded and allocated to open invoices.')
            return redirect(reverse('supplier_payment_allocate') + f'?supplier_id={chosen_supplier.id}')
    else:
        form = SupplierPaymentForm(initial={'payment_date': date.today()})

    _set_model_choice_queryset(
        form, 'supplier', Supplier.objects.filter(is_active=True).order_by('name')
    )
    if supplier:
        form.fields['supplier'].initial = supplier.pk

    recent_payments = SupplierPayment.objects.select_related('supplier', 'recorded_by').order_by('-payment_date', '-id')[:20]
    return render(request, 'accounting/supplier_payment_allocate.html', {
        'profile': profile,
        'form': form,
        'supplier': supplier,
        'open_payables': open_payables,
        'recent_payments': recent_payments,
    })


def _attach_payable_tax_breakdown(payables):
    """Attach tax breakdown fields to payable rows using purchase tax snapshots."""
    rows = list(payables)
    refs = [p.invoice_number for p in rows if p.invoice_number]
    if not refs:
        return
    tax_rows = (
        PurchaseTax.objects.filter(
            movement__movement_type='purchase',
            movement__is_reversed=False,
            movement__reference_id__in=refs,
        )
        .values('movement__reference_id')
        .annotate(
            vat_like=Sum('tax_amount', filter=Q(tax_category=Tax.Category.VAT_LIKE)),
            other_tax=Sum('tax_amount', filter=~Q(tax_category=Tax.Category.VAT_LIKE)),
        )
    )
    lookup = {
        r['movement__reference_id']: (
            r['vat_like'] or Decimal('0'),
            r['other_tax'] or Decimal('0'),
        )
        for r in tax_rows
    }
    for p in rows:
        vat_like, other_tax = lookup.get(p.invoice_number, (Decimal('0'), Decimal('0')))
        p.input_vat_display = vat_like
        p.other_tax_display = other_tax

@login_required
def tax_management(request):
    """Tax Management"""
    from core.mini_shop import redirect_legacy_accounting
    resp = redirect_legacy_accounting(request, 'mm_tax_management')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    from sales.models import Business
    from manager_module.utils import is_manager_module_request
    default_business = Business.objects.order_by('id').first()
    if request.method == 'POST' and request.POST.get('action') == 'save_business_tax':
        if default_business:
            default_business.vat_registered = request.POST.get('vat_registered') == 'on'
            default_business.tin_number = (request.POST.get('tin_number') or '').strip()
            default_business.prices_tax_inclusive = request.POST.get('prices_tax_inclusive') == 'on'
            default_business.save()
            messages.success(request, 'Business tax settings saved.')
        else:
            messages.error(request, 'No business profile found. Contact administrator.')
        if is_manager_module_request(request):
            return redirect('mm_tax_management')
        return redirect('tax_management')
    
    # Pending VAT (unfiled) from database
    vat_calculations = VATCalculation.objects.filter(is_filed=False).order_by('period_end')
    gra_unfiled = VATReturn.objects.filter(filing_status__in=['draft', 'calculated']).order_by('period_end')
    
    # Upcoming tax due dates: derived from unfiled returns (due = period_end + 20 days)
    today = date.today()
    VAT_DUE_DAYS_AFTER_PERIOD = 20
    upcoming_due_dates = []
    seen = set()
    for v in gra_unfiled:
        due = v.period_end + timedelta(days=VAT_DUE_DAYS_AFTER_PERIOD)
        if due >= today and due not in seen:
            seen.add(due)
            upcoming_due_dates.append({
                'type': 'VAT Return',
                'due_date': due,
                'days_remaining': (due - today).days,
                'period_label': f"{v.period_start.strftime('%b %d')} - {v.period_end.strftime('%b %d, %Y')}",
            })
    for v in vat_calculations:
        due = v.period_end + timedelta(days=VAT_DUE_DAYS_AFTER_PERIOD)
        if due >= today and due not in seen:
            seen.add(due)
            upcoming_due_dates.append({
                'type': 'VAT Return',
                'due_date': due,
                'days_remaining': (due - today).days,
                'period_label': f"{v.period_start.strftime('%b %d')} - {v.period_end.strftime('%b %d, %Y')}",
            })
    upcoming_due_dates.sort(key=lambda x: x['due_date'])
    upcoming_due_dates = upcoming_due_dates[:10]
    
    # Pending: both legacy VATCalculation and GRA VATReturn (unfiled)
    gra_pending = VATReturn.objects.filter(filing_status__in=['draft', 'calculated']).order_by('-period_end')[:20]

    pos_taxes_load_error = False
    selected_business_id = (request.GET.get('business') or '').strip()
    show_all_taxes = request.GET.get('show_all_taxes') == '1'
    tax_businesses = Business.objects.order_by('name')
    try:
        pos_qs = Tax.objects.select_related('business')
        if selected_business_id.isdigit():
            pos_qs = pos_qs.filter(business_id=int(selected_business_id))
        if not show_all_taxes:
            pos_qs = pos_qs.filter(active=True)
        pos_qs = pos_qs.order_by('business__name', 'name')
        pos_paginator = Paginator(pos_qs, 20)
        pos_taxes_page = pos_paginator.get_page(request.GET.get('tax_page'))
    except (OperationalError, ProgrammingError):
        pos_taxes_page = Paginator([], 20).get_page(1)
        pos_taxes_load_error = True
        messages.warning(
            request,
            'Tax list could not be loaded. Run database migrations if you recently upgraded the app.',
        )

    context = {
        'vat_calculations': vat_calculations,
        'gra_pending_returns': gra_pending,
        'upcoming_due_dates': upcoming_due_dates,
        'pos_taxes': pos_taxes_page.object_list,
        'pos_taxes_page': pos_taxes_page,
        'pos_taxes_load_error': pos_taxes_load_error,
        'tax_businesses': tax_businesses,
        'selected_business_id': selected_business_id,
        'show_all_taxes': show_all_taxes,
        'profile': profile,
        'default_business': default_business,
        'via_manager_module': True,
    }
    return render(request, 'accounting/tax_management.html', context)


@login_required
def tax_on_goods(request):
    """Create or update tax on goods (VAT, NHIL, GETFund, other). Affects sales and receipt calculation."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    tax_rates = TaxRate.objects.all().order_by('code')
    form = TaxRateForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_by = request.user
        obj.save()
        messages.success(request, f'Tax "{obj.name}" saved. It will apply to new sales and receipts.')
        return redirect('tax_on_goods')
    context = {'tax_rates': tax_rates, 'form': form, 'profile': profile}
    return render(request, 'accounting/tax_on_goods.html', context)


@login_required
def tax_rate_edit(request, pk):
    """Edit existing tax rate."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    tax_rate = get_object_or_404(TaxRate, pk=pk)
    form = TaxRateForm(request.POST or None, instance=tax_rate)
    if request.method == 'POST' and form.is_valid():
        obj = form.save(commit=False)
        obj.updated_by = request.user
        obj.save()
        messages.success(request, f'Tax "{obj.name}" updated. New sales will use the updated rate.')
        return redirect('tax_on_goods')
    context = {'tax_rate': tax_rate, 'form': form, 'profile': profile}
    return render(request, 'accounting/tax_rate_edit.html', context)


@login_required
def calculate_vat(request):
    """Calculate VAT for a period"""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')
    
    if request.method == 'POST':
        form = VATCalculationForm(request.POST)
        if form.is_valid():
            period_start = form.cleaned_data['period_start']
            period_end = form.cleaned_data['period_end']

            totals = compute_vat_period_totals(
                period_start,
                period_end,
                business=None,
                include_expense_input_vat=True,
            )
            cat_vat = Tax.Category.VAT_LIKE
            vat_sale_lines = (
                SaleTax.objects.filter(
                    tax_category=cat_vat,
                    sale__sale_date__date__gte=period_start,
                    sale__sale_date__date__lte=period_end,
                    sale__status='completed',
                    sale__supply_vat_treatment=Sale.SupplyVatTreatment.STANDARD,
                )
                .select_related('sale')
                .order_by('sale__sale_date', 'sale_id', 'id')
            )

            context = {
                'period_start': period_start,
                'period_end': period_end,
                'sales_vat': totals.output_vat,
                'other_output_taxes': totals.other_output_taxes,
                'purchase_vat': totals.total_input_vat,
                'other_input_taxes': totals.other_input_taxes,
                'net_vat': totals.net_vat,
                'vat_sale_lines': vat_sale_lines,
                'legacy_input_vat': totals.input_vat_legacy,
                'profile': profile,
            }
            return render(request, 'accounting/vat_calculation_result.html', context)
    else:
        form = VATCalculationForm()
    
    context = {
        'form': form,
        'profile': profile,
    }
    return render(request, 'accounting/calculate_vat.html', context)


@login_required
def accounting_reports(request):
    """Accounting reports hub: list report types with Print and Export (CSV) options. Supports date filter."""
    from core.mini_shop import redirect_legacy_accounting
    resp = redirect_legacy_accounting(request, 'mm_reports_builder')
    if resp:
        return resp
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')
    today = date.today()
    month_start = today.replace(day=1)
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    try:
        date_from_obj = date.fromisoformat(date_from) if date_from else month_start
    except ValueError:
        date_from_obj = month_start
        date_from = month_start.isoformat()
    try:
        date_to_obj = date.fromisoformat(date_to) if date_to else today
    except ValueError:
        date_to_obj = today
        date_to = today.isoformat()
    if not date_from:
        date_from = date_from_obj.isoformat()
    if not date_to:
        date_to = date_to_obj.isoformat()
    context = {
        'profile': profile,
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'accounting/accounting_reports.html', context)


@login_required
def accounting_report_print(request, report_type):
    """Render report with only the table for printing (no sidebar/nav). Uses same GET params as list views."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        return HttpResponseForbidden()
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    date_from_obj = None
    date_to_obj = None
    if date_from:
        try:
            date_from_obj = date.fromisoformat(date_from)
        except ValueError:
            pass
    if date_to:
        try:
            date_to_obj = date.fromisoformat(date_to)
        except ValueError:
            pass
    today = date.today()
    month_start = today.replace(day=1)
    if not date_from_obj:
        date_from_obj = month_start
    if not date_to_obj:
        date_to_obj = today
    context = {'date_from': date_from_obj, 'date_to': date_to_obj, 'report_type': report_type}
    if report_type == 'revenue':
        qs = Sale.objects.filter(status='completed', sale_date__date__gte=date_from_obj, sale_date__date__lte=date_to_obj).select_related('customer').order_by('-sale_date')[:500]
        context['sales'] = qs
        return render(request, 'accounting/print/revenue_print.html', context)
    if report_type == 'expenses':
        qs = Expense.objects.filter(expense_date__gte=date_from_obj, expense_date__lte=date_to_obj).select_related('category').order_by('-expense_date')[:500]
        context['expenses'] = qs
        return render(request, 'accounting/print/expenses_print.html', context)
    if report_type == 'pl':
        rev = Sale.objects.filter(sale_date__date__gte=date_from_obj, sale_date__date__lte=date_to_obj, status='completed').aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
        exp = Expense.objects.filter(expense_date__gte=date_from_obj, expense_date__lte=date_to_obj, status='approved').aggregate(t=Sum('amount'))['t'] or Decimal('0')
        context['revenue'] = rev
        context['expenses'] = exp
        context['net_profit'] = rev - exp
        return render(request, 'accounting/print/pl_print.html', context)
    if report_type == 'vat':
        vat_list = VATCalculation.objects.filter(period_end__gte=date_from_obj, period_start__lte=date_to_obj).order_by('-period_end')[:50]
        context['vat_returns'] = vat_list
        return render(request, 'accounting/print/vat_print.html', context)
    if report_type == 'receivables':
        from .models import Receivable
        recs = Receivable.objects.filter(balance__gt=0)
        if date_from_obj:
            recs = recs.filter(due_date__gte=date_from_obj)
        if date_to_obj:
            recs = recs.filter(due_date__lte=date_to_obj)
        recs = recs.select_related('customer', 'invoice').order_by('due_date')[:200]
        context['receivables'] = recs
        return render(request, 'accounting/print/receivables_print.html', context)
    if report_type == 'payables':
        from .models import Payable
        payables = Payable.objects.filter(balance__gt=0)
        if date_from_obj:
            payables = payables.filter(due_date__gte=date_from_obj)
        if date_to_obj:
            payables = payables.filter(due_date__lte=date_to_obj)
        payables = payables.select_related('supplier').order_by('due_date')[:200]
        context['payables'] = payables
        return render(request, 'accounting/print/payables_print.html', context)
    return HttpResponse('Invalid report type', status=400)


@login_required
def accounting_report_export(request, report_type):
    """Export accounting report as CSV. Accepts date_from, date_to for intelligent export."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        return HttpResponseForbidden()
    from csv import writer as csv_writer
    from io import StringIO
    today = date.today()
    month_start = today.replace(day=1)
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    try:
        date_from_obj = date.fromisoformat(date_from) if date_from else month_start
    except ValueError:
        date_from_obj = month_start
    try:
        date_to_obj = date.fromisoformat(date_to) if date_to else today
    except ValueError:
        date_to_obj = today
    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="accounting_{report_type}_{date_from_obj.isoformat()}_to_{date_to_obj.isoformat()}.csv"'
    out = StringIO()
    w = csv_writer(out)
    if report_type == 'revenue':
        w.writerow(['Date', 'Sale ID', 'Invoice', 'Customer', 'Total (GH₵)', 'VAT', 'NHIL', 'GETFund', 'Remaining'])
        for s in Sale.objects.filter(status='completed', sale_date__date__gte=date_from_obj, sale_date__date__lte=date_to_obj).select_related('customer').order_by('-sale_date')[:2000]:
            rem = (s.total_amount or 0) - (s.vat_amount or 0) - (s.nhil_amount or 0) - (s.getfund_amount or 0)
            w.writerow([
                s.sale_date.strftime('%Y-%m-%d %H:%M'),
                s.pk,
                getattr(s, 'invoice_number', ''),
                (s.customer.name if s.customer else 'Walk-in'),
                str(s.total_amount),
                str(s.vat_amount or 0),
                str(s.nhil_amount or 0),
                str(s.getfund_amount or 0),
                str(rem),
            ])
    elif report_type == 'expenses':
        w.writerow(['Date', 'Expense ID', 'Category', 'Vendor', 'Amount (GH₵)', 'Status'])
        for e in Expense.objects.filter(expense_date__gte=date_from_obj, expense_date__lte=date_to_obj).select_related('category').order_by('-expense_date')[:2000]:
            w.writerow([str(e.expense_date), e.expense_id or e.pk, e.category.name, e.vendor or '', str(e.amount), e.status])
    elif report_type == 'pl_summary':
        rev = Sale.objects.filter(sale_date__date__gte=date_from_obj, sale_date__date__lte=date_to_obj, status='completed').aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
        exp = Expense.objects.filter(expense_date__gte=date_from_obj, expense_date__lte=date_to_obj, status='approved').aggregate(t=Sum('amount'))['t'] or Decimal('0')
        w.writerow(['Metric', 'Amount (GH₵)'])
        w.writerow(['Revenue', str(rev)])
        w.writerow(['Expenses', str(exp)])
        w.writerow(['Net Profit', str(rev - exp)])
    else:
        return HttpResponse('Invalid report type', status=400)
    response.write(out.getvalue())
    return response


# ---------------------------------------------------------------------------
# POS sales taxes (accountant-controlled; POS read-only)
# ---------------------------------------------------------------------------


@login_required
@_accountant_required
def pos_sales_taxes(request):
    """Legacy URL: POS tax list now lives on Tax Management."""
    return redirect(reverse('tax_management') + '#pos-sales-taxes')


@login_required
@_accountant_required
def pos_tax_edit(request, pk=None):
    """Create or edit a POS tax definition for one business (decimal rate, e.g. 0.125)."""
    instance = get_object_or_404(Tax, pk=pk) if pk else None
    initial = {}
    if instance is None and request.method == 'GET':
        bid = request.GET.get('business')
        if bid and bid.isdigit():
            initial['business'] = int(bid)
    if request.method == 'POST':
        form = TaxForm(request.POST, instance=instance)
        if form.is_valid():
            form.save()
            messages.success(request, 'Tax saved. POS applies it for that business when active and in date range.')
            return redirect(reverse('tax_management') + '#pos-sales-taxes')
    else:
        form = TaxForm(instance=instance, initial=initial)
    return render(request, 'accounting/pos_tax_form.html', {
        'form': form,
        'tax': instance,
        'profile': request.user.userprofile,
    })


@login_required
@_accountant_required
def pos_tax_delete(request, pk):
    """
    Safe delete for tax definitions:
    - logs who deleted and when
    - deactivates tax for forward use only
    - keeps historical SaleTax/PurchaseTax snapshots unchanged
    """
    if request.method != 'POST':
        return redirect(reverse('tax_management') + '#pos-sales-taxes')

    tax = get_object_or_404(Tax, pk=pk)
    if not tax.active:
        messages.info(request, f'Tax "{tax.name}" is already inactive.')
        return redirect(reverse('tax_management') + '#pos-sales-taxes')

    reason = (request.POST.get('reason') or '').strip()
    log_saved = True
    with transaction.atomic():
        try:
            TaxDeletionLog.objects.create(
                tax=tax,
                deleted_by=request.user,
                reason=reason[:255],
                tax_name_snapshot=tax.name,
                tax_rate_snapshot=tax.rate,
                tax_category_snapshot=tax.category,
                business_name_snapshot=tax.business.name,
            )
        except (OperationalError, ProgrammingError):
            # Keep forward-only deactivation working even if migration is pending.
            log_saved = False
        tax.active = False
        if not tax.valid_to:
            tax.valid_to = timezone.localdate()
        tax.save(update_fields=['active', 'valid_to', 'updated_at'])

    if log_saved:
        messages.success(
            request,
            f'Tax "{tax.name}" was deactivated and logged. Past transactions are unchanged; only future calculations are affected.',
        )
    else:
        messages.warning(
            request,
            f'Tax "{tax.name}" was deactivated for future use. Apply migrations to enable deletion logging.',
        )
    return redirect(reverse('tax_management') + '#pos-sales-taxes')
