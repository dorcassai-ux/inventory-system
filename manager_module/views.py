import csv
from datetime import date, timedelta
from decimal import Decimal

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import redirect, render

from accounting.models import Expense, ExpenseCategory, TaxRate
from inventory.models import Product, Supplier
from inventory.services.reorder_service import build_reorder_report
from sales.models import CashDrawer, Customer, ReturnTransaction, Sale


def _default_business_vat_registered():
    try:
        from sales.models import Business
        business = Business.objects.order_by('id').first()
        return bool(business and business.vat_registered)
    except Exception:
        return False


@login_required
def home(request):
    """Manager module dashboard with today + month sales."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this module.")
        return redirect('manager_module_home')

    today = date.today()
    month_start = today.replace(day=1)
    completed = Sale.objects.filter(status='completed')
    today_sales = completed.filter(sale_date__date=today).aggregate(
        total=Sum('total_amount')
    )['total'] or 0
    monthly_sales = completed.filter(sale_date__date__gte=month_start).aggregate(
        total=Sum('total_amount')
    )['total'] or 0

    credit_accounts = Customer.objects.filter(
        is_active=True,
        outstanding_balance__gt=0,
    ).count()
    low_stock_count = 0
    try:
        from inventory.views_stock import get_low_stock_count
        low_stock_count = get_low_stock_count()
    except Exception:
        pass

    return render(request, 'manager_module/home.html', {
        'profile': profile,
        'today_sales': today_sales,
        'monthly_sales': monthly_sales,
        'credit_accounts': credit_accounts,
        'low_stock_count': low_stock_count,
    })


@login_required
def sales_report(request):
    """Unified sales report: summary KPIs + transaction list (no duplicate pages)."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    from inventory.views_reports import get_sales_analysis_context

    analysis = get_sales_analysis_context(request)
    date_from = analysis['date_from']
    date_to = analysis['date_to']

    date_from_str = request.GET.get('date_from', date_from.isoformat())
    date_to_str = request.GET.get('date_to', date_to.isoformat())
    status_filter = request.GET.get('status', '')
    cashier = request.GET.get('cashier', '')
    search = (request.GET.get('search') or '').strip()

    qs = Sale.objects.all().select_related('customer', 'created_by').order_by('-sale_date')
    if date_from_str:
        try:
            qs = qs.filter(sale_date__date__gte=date.fromisoformat(date_from_str))
        except ValueError:
            pass
    if date_to_str:
        try:
            qs = qs.filter(sale_date__date__lte=date.fromisoformat(date_to_str))
        except ValueError:
            pass
    if status_filter:
        qs = qs.filter(status=status_filter)
    if cashier:
        qs = qs.filter(created_by_id=cashier)
    if search:
        qs = qs.filter(
            Q(invoice_number__icontains=search)
            | Q(customer_name__icontains=search)
            | Q(customer__name__icontains=search)
        )

    completed_qs = qs.filter(status='completed')
    summary = completed_qs.aggregate(
        total=Sum('total_amount'),
        vat=Sum('vat_amount'),
        nhil=Sum('nhil_amount'),
        getfund=Sum('getfund_amount'),
        count=Count('id'),
    )
    total_revenue = summary['total'] or Decimal('0')
    active_taxes = list(TaxRate.objects.filter(is_active=True).order_by('code'))
    tax_amount_by_code = {
        'VAT': summary['vat'] or Decimal('0'),
        'NHIL': summary['nhil'] or Decimal('0'),
        'GETFUND': summary['getfund'] or Decimal('0'),
    }
    tax_breakdown = []
    total_tax = Decimal('0')
    for tr in active_taxes:
        amt = tax_amount_by_code.get(tr.code, Decimal('0'))
        total_tax += amt
        tax_breakdown.append({'code': tr.code, 'name': tr.name, 'amount': amt})

    date_from_obj = date.fromisoformat(date_from_str) if date_from_str else None
    date_to_obj = date.fromisoformat(date_to_str) if date_to_str else None
    expense_qs = Expense.objects.filter(status='approved')
    if date_from_obj:
        expense_qs = expense_qs.filter(expense_date__gte=date_from_obj)
    if date_to_obj:
        expense_qs = expense_qs.filter(expense_date__lte=date_to_obj)
    expense_made = expense_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0')
    money_left = total_revenue - total_tax - expense_made

    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')
        response['Content-Disposition'] = (
            f'attachment; filename="sales_report_{date_from_str}_to_{date_to_str}.csv"'
        )
        writer = csv.writer(response)
        writer.writerow(['Sales Report', date_from_str, 'to', date_to_str])
        writer.writerow([])
        writer.writerow(['Metric', 'Value (GH₵)'])
        writer.writerow(['Total Sales', str(analysis.get('total_sales', 0))])
        writer.writerow(['Gross Profit', str(analysis.get('gross_profit', 0))])
        writer.writerow(['Margin %', str(analysis.get('margin_percentage', 0))])
        writer.writerow(['Tax Collected', str(total_tax)])
        writer.writerow(['Expenses', str(expense_made)])
        writer.writerow(['Money Left', str(money_left)])
        writer.writerow([])
        writer.writerow(['Date', 'Invoice', 'Customer', 'Amount', 'Payment', 'Status', 'Cashier'])
        for sale in qs[:5000]:
            cust = sale.customer.name if sale.customer else (sale.customer_name or '—')
            dt_str = sale.sale_date.strftime('%Y-%m-%d %H:%M') if sale.sale_date else ''
            writer.writerow([
                dt_str,
                sale.invoice_number,
                cust,
                str(sale.total_amount),
                sale.get_payment_method_display(),
                sale.get_status_display(),
                sale.created_by.get_full_name() or sale.created_by.username if sale.created_by else '',
            ])
        return response

    paginator = Paginator(qs, 20)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    cashiers = User.objects.filter(
        id__in=Sale.objects.values_list('created_by_id', flat=True).distinct()
    ).order_by('username')
    try:
        cashier_id = int(cashier) if cashier and str(cashier).isdigit() else None
    except (ValueError, TypeError):
        cashier_id = None

    daily_paginator = Paginator(analysis['daily_sales'], 10)
    daily_sales_page = daily_paginator.get_page(request.GET.get('daily_page', 1))

    return render(request, 'manager_module/sales_report.html', {
        'profile': profile,
        'date_from': date_from_str,
        'date_to': date_to_str,
        'status_filter': status_filter,
        'cashier': cashier,
        'cashier_id': cashier_id,
        'search': search,
        'page_obj': page_obj,
        'sales': page_obj,
        'cashiers': cashiers,
        'total_sales': analysis.get('total_sales', 0),
        'gross_profit': analysis.get('gross_profit', 0),
        'margin_percentage': analysis.get('margin_percentage', 0),
        'total_revenue': total_revenue,
        'sales_count': summary['count'] or 0,
        'tax_breakdown': tax_breakdown,
        'total_tax': total_tax,
        'expense_made': expense_made,
        'money_left': money_left,
        'daily_sales_page': daily_sales_page,
        'top_products': analysis.get('top_products', [])[:10],
    })


@login_required
def restock(request):
    """Unified restock view: low-stock alerts + reorder suggestions."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    tab = request.GET.get('tab', 'alerts')
    from inventory.views_stock import get_low_stock_context

    low_ctx, redirect_resp = get_low_stock_context(request)
    if redirect_resp is not None:
        return redirect_resp

    show_all = request.GET.get('view') == 'all'
    search = (request.GET.get('search') or '').strip()
    supplier_id = request.GET.get('supplier') or None
    products_qs = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    reorder_items, reorder_counts = build_reorder_report(
        products_qs,
        show_all=show_all,
        search=search,
        supplier_id=supplier_id,
    )
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    total_est = sum(
        (row['est_cost'] for row in reorder_items if row['needs_reorder']),
        Decimal('0'),
    )

    return render(request, 'manager_module/restock.html', {
        'profile': profile,
        'tab': tab,
        **low_ctx,
        'reorder_items': reorder_items,
        'reorder_counts': reorder_counts,
        'show_all': show_all,
        'search': search,
        'selected_supplier': supplier_id,
        'suppliers': suppliers,
        'total_est': total_est,
    })


def _legacy_redirect(request, target):
    from core.mini_shop import redirect_manager_preserve_query
    return redirect_manager_preserve_query(request, target)


@login_required
def end_of_day_report(request):
    """Z-report: one-page day summary for sales, returns, and cash drawers."""
    profile = request.user.userprofile
    if not profile.has_shop_backoffice:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    report_date_str = request.GET.get('date', date.today().isoformat())
    try:
        report_date = date.fromisoformat(report_date_str)
    except ValueError:
        report_date = date.today()

    sales_qs = Sale.objects.filter(
        sale_date__date=report_date,
        status='completed',
    ).select_related('created_by')
    sales_total = sales_qs.aggregate(t=Sum('total_amount'))['t'] or Decimal('0')
    sales_count = sales_qs.count()
    payment_rows = list(
        sales_qs.values('payment_method').annotate(
            total=Sum('total_amount'),
            count=Count('id'),
        ).order_by('-total')
    )
    payment_labels = dict(Sale.PAYMENT_METHODS)
    for row in payment_rows:
        row['label'] = payment_labels.get(row['payment_method'], row['payment_method'])

    returns_qs = ReturnTransaction.objects.filter(
        created_at__date=report_date,
        status__in=['processed', 'refunded'],
    )
    returns_count = returns_qs.count()
    returns_total = returns_qs.aggregate(t=Sum('refund_amount'))['t'] or Decimal('0')

    drawers_closed = CashDrawer.objects.filter(
        closed_at__date=report_date,
        status='closed',
    ).select_related('user').order_by('-closed_at')
    drawers_open = CashDrawer.objects.filter(status='open').select_related('user')
    flagged_drawers = [d for d in drawers_closed if d.discrepancy_requires_approval]

    cash_sales_total = sum((d.total_cash_sales or Decimal('0')) for d in drawers_closed)
    total_discrepancy = sum((d.discrepancy or Decimal('0')) for d in drawers_closed)

    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')
        response['Content-Disposition'] = f'attachment; filename="z_report_{report_date.isoformat()}.csv"'
        writer = csv.writer(response)
        writer.writerow(['End of day report', report_date.isoformat()])
        writer.writerow([])
        writer.writerow(['Sales count', sales_count])
        writer.writerow(['Sales total (GH₵)', str(sales_total)])
        writer.writerow(['Returns count', returns_count])
        writer.writerow(['Returns total (GH₵)', str(returns_total)])
        writer.writerow([])
        writer.writerow(['Payment method', 'Count', 'Total (GH₵)'])
        for row in payment_rows:
            label = payment_labels.get(row['payment_method'], row['payment_method'])
            writer.writerow([label, row['count'], str(row['total'] or 0)])
        writer.writerow([])
        writer.writerow(['Drawer', 'Cashier', 'Counted', 'Expected', 'Discrepancy'])
        for d in drawers_closed:
            writer.writerow([
                d.drawer_id,
                d.user.get_full_name() or d.user.username,
                str(d.counted_balance or ''),
                str(d.expected_balance or ''),
                str(d.discrepancy or ''),
            ])
        return response

    return render(request, 'manager_module/z_report.html', {
        'profile': profile,
        'report_date': report_date,
        'sales_total': sales_total,
        'sales_count': sales_count,
        'payment_rows': payment_rows,
        'payment_labels': payment_labels,
        'returns_count': returns_count,
        'returns_total': returns_total,
        'drawers_closed': drawers_closed,
        'drawers_open': drawers_open,
        'flagged_drawers': flagged_drawers,
        'cash_sales_total': cash_sales_total,
        'total_discrepancy': total_discrepancy,
    })


@login_required
def redirect_sales_analysis(request):
    resp = _legacy_redirect(request, 'mm_sales_report')
    return resp or redirect('mm_sales_report')


@login_required
def redirect_sales_records(request):
    resp = _legacy_redirect(request, 'mm_sales_report')
    return resp or redirect('mm_sales_report')


@login_required
def redirect_revenue_list(request):
    resp = _legacy_redirect(request, 'mm_sales_report')
    return resp or redirect('mm_sales_report')


@login_required
def redirect_reports_index(request):
    from core.mini_shop import redirect_manager
    resp = redirect_manager(request, 'reports_index')
    return resp or redirect('reports_index')


@login_required
def redirect_low_stock(request):
    resp = _legacy_redirect(request, 'mm_restock')
    return resp or redirect('mm_restock')


@login_required
def redirect_reorder_report(request):
    from django.urls import reverse
    resp = _legacy_redirect(request, 'mm_restock')
    if resp:
        return resp
    url = reverse('mm_restock')
    qs = request.META.get('QUERY_STRING', '')
    if qs:
        return redirect(f'{url}?{qs}')
    return redirect(f'{url}?tab=reorder')
