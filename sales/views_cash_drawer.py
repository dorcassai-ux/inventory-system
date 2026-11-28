"""
Cash Drawer Management Views
Complete cash drawer system with real-time tracking, security, and manager monitoring
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .permissions import pos_operator_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.utils import timezone
from django.db.models import Sum, Q, Count
from django.core.paginator import Paginator
from decimal import Decimal
from datetime import timedelta, datetime as dt, date
from .models import (
    CashDrawer, CashTransaction, DrawerDenomination, Sale, ReturnTransaction, Receipt
)
from .forms import (
    CashDrawerForm, CashDrawerCloseForm, CashDropForm, PaidOutForm
)
from .utils import log_sales_audit

def get_or_create_active_drawer(user):
    """Get active drawer for user or return None"""
    return CashDrawer.objects.filter(
        user=user,
        status='open'
    ).exclude(is_locked=True).first()


def sync_drawer_from_sales(drawer):
    """
    Ensure all completed cash sales (from Sale/Receipt) for this drawer's user and session
    are recorded as CashTransactions so the drawer balance reflects every sale.
    Call this before recalculating totals so current_balance / expected_balance stay in sync with sales.
    """
    if not drawer or drawer.status != 'open':
        return
    # Sales by this user, cash, completed, since drawer opened
    cash_sales = Sale.objects.filter(
        created_by=drawer.user,
        payment_method='cash',
        status='completed',
        sale_date__gte=drawer.opened_at
    ).order_by('sale_date')
    existing_sale_ids = set(
        drawer.cash_transactions.filter(sale__isnull=False).values_list('sale_id', flat=True)
    )
    for sale in cash_sales:
        if sale.id in existing_sale_ids:
            continue
        # Amount: from Receipt (amount_paid) if available, else sale.total_amount
        receipt = Receipt.objects.filter(
            sale=sale, payment_method='cash', receipt_type='sale'
        ).order_by('issued_at').first()
        amount = (receipt.amount_paid if receipt else sale.total_amount) or Decimal('0')
        if amount <= 0:
            continue
        CashTransaction.objects.create(
            drawer=drawer,
            transaction_type='sale',
            amount=amount,
            sale=sale,
            description=f"Cash sale: {sale.invoice_number} - GH₵{amount}",
            notes=f'Synced from sales at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")}. Invoice: {sale.invoice_number}',
            created_by=sale.created_by
        )
        existing_sale_ids.add(sale.id)


def recalculate_drawer_totals_from_transactions(drawer):
    """
    Sync all cash sales from Sale/Receipt into the drawer, then recalculate totals from CashTransactions.
    Keeps current_balance = expected_balance so the drawer reflects every sale.
    """
    if not drawer:
        return
    drawer.refresh_from_db()
    sync_drawer_from_sales(drawer)
    drawer.refresh_from_db()
    transactions = drawer.cash_transactions.all()
    drawer.total_cash_sales = transactions.filter(transaction_type='sale').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0')
    drawer.total_cash_refunds = transactions.filter(transaction_type='refund').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0')
    drawer.total_cash_drops = transactions.filter(transaction_type='drop').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0')
    drawer.total_paid_outs = transactions.filter(transaction_type='paid_out').aggregate(
        total=Sum('amount')
    )['total'] or Decimal('0')
    drawer.calculate_expected_balance()
    drawer.current_balance = drawer.expected_balance
    drawer.save(update_fields=['total_cash_sales', 'total_cash_refunds', 'total_cash_drops', 'total_paid_outs', 'expected_balance', 'current_balance'])

@pos_operator_required
def open_drawer(request):
    """Open cash drawer - start new session"""
    profile = request.user.userprofile
    
    # Check if drawer is already open
    active_drawer = get_or_create_active_drawer(request.user)
    if active_drawer:
        messages.warning(request, f'You already have an open drawer: {active_drawer.drawer_id}')
        return redirect('drawer_status')
    
    if request.method == 'POST':
        form = CashDrawerForm(request.POST)
        if form.is_valid():
            opening_float = form.cleaned_data['opening_float']
            opening_notes = form.cleaned_data.get('opening_notes', '')
            
            with transaction.atomic():
                # Create new drawer session with complete audit trail
                drawer = CashDrawer.objects.create(
                    user=request.user,
                    status='open',
                    opening_float=opening_float,
                    current_balance=opening_float,
                    expected_balance=opening_float,
                    opening_notes=opening_notes,
                    opened_at=timezone.now()
                )
                
                # Create opening float transaction with full details
                CashTransaction.objects.create(
                    drawer=drawer,
                    transaction_type='float',
                    amount=opening_float,
                    description=f'Opening float - Drawer opened by {request.user.username}',
                    notes=f'Drawer {drawer.drawer_id} opened at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")}. Opening amount: GH₵{opening_float}. {opening_notes}',
                    created_by=request.user
                )
                
                # Log drawer opening in audit log
                from core.models import AuditLog
                AuditLog.objects.create(
                    user=request.user,
                    action_type='drawer_opened',
                    description=f'Cash drawer {drawer.drawer_id} opened with float GH₵{opening_float}',
                    ip_address=request.META.get('REMOTE_ADDR', ''),
                )
                
                # Initialize denominations
                denominations = ['200', '100', '50', '20', '10', '5', '2', '1', '0.50', '0.20', '0.10', '0.05']
                for denom in denominations:
                    DrawerDenomination.objects.create(
                        drawer=drawer,
                        denomination=denom,
                        count=0,
                        opening_count=0
                    )
            
            # TODO: Open physical drawer hardware here
            # open_physical_drawer()
            
            log_sales_audit(
                'drawer_opened',
                request.user,
                description=f"Drawer {drawer.drawer_id} opened with float: GH₵{opening_float}",
                request=request
            )
            
            messages.success(request, f'Cash drawer opened! Drawer ID: {drawer.drawer_id}')
            return redirect('drawer_status')
    else:
        form = CashDrawerForm()
    
    # Get drawer history with date filtering
    from datetime import timedelta, datetime as dt
    today = timezone.now().date()
    
    date_filter = request.GET.get('date_filter', 'all')
    actual_date = request.GET.get('actual_date', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    
    drawer_history = CashDrawer.objects.filter(
        user=request.user,
        status='closed'
    ).select_related('user')
    
    # Apply date filters
    if date_filter == 'today':
        drawer_history = drawer_history.filter(closed_at__date=today)
    elif date_filter == 'week':
        start_of_week = today - timedelta(days=today.weekday())
        drawer_history = drawer_history.filter(closed_at__date__gte=start_of_week, closed_at__date__lte=today)
    elif date_filter == 'month':
        start_of_month = today.replace(day=1)
        drawer_history = drawer_history.filter(closed_at__date__gte=start_of_month, closed_at__date__lte=today)
    elif date_filter == 'year':
        start_of_year = today.replace(month=1, day=1)
        drawer_history = drawer_history.filter(closed_at__date__gte=start_of_year, closed_at__date__lte=today)
    elif date_filter == 'date' and actual_date:
        try:
            selected_date = dt.strptime(actual_date, '%Y-%m-%d').date()
            drawer_history = drawer_history.filter(closed_at__date=selected_date)
        except ValueError:
            pass  # Invalid date format, ignore filter
    elif date_filter == 'custom' and date_from and date_to:
        try:
            start_date = dt.strptime(date_from, '%Y-%m-%d').date()
            end_date = dt.strptime(date_to, '%Y-%m-%d').date()
            drawer_history = drawer_history.filter(closed_at__date__gte=start_date, closed_at__date__lte=end_date)
        except ValueError:
            pass  # Invalid date format, ignore filter
    
    # Order by most recent first and limit
    drawer_history = drawer_history.order_by('-closed_at')[:100]
    
    context = {
        'form': form,
        'drawer_history': drawer_history,
        'date_filter': date_filter,
        'actual_date': actual_date,
        'date_from': date_from,
        'date_to': date_to,
        'profile': profile,
    }
    return render(request, 'sales/cash_drawer/open_drawer.html', context)

@pos_operator_required
def drawer_status(request):
    """View current drawer status and balance"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    drawer = get_or_create_active_drawer(request.user)
    
    if not drawer:
        messages.info(request, 'You do not have an open drawer. Please open a drawer first.')
        return redirect('open_drawer')
    
    # Recalculate totals from transactions so drawer always shows current data (e.g. after a sale)
    recalculate_drawer_totals_from_transactions(drawer)
    
    # Paginate recent transactions
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    transactions_qs = drawer.cash_transactions.all().select_related('created_by', 'instructed_by', 'sale').order_by('-created_at')
    paginator = Paginator(transactions_qs, 15)
    try:
        transactions_page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        transactions_page = paginator.page(1)
    
    # Get denominations
    denominations = drawer.denominations.all().order_by('-denomination')
    
    # Calculate totals from denominations
    total_from_denominations = sum(denom.total_value for denom in denominations)
    
    # Get managers for instructed_by dropdown
    from django.contrib.auth.models import User
    from core.models import UserProfile
    # Query by role field, not property
    managers = User.objects.filter(
        userprofile__role__in=['manager', 'admin']
    ).distinct()
    
    context = {
        'drawer': drawer,
        'recent_transactions': transactions_page.object_list,
        'transactions_page': transactions_page,
        'denominations': denominations,
        'total_from_denominations': total_from_denominations,
        'managers': managers,
        'profile': profile,
    }
    return render(request, 'sales/cash_drawer/drawer_status.html', context)

@pos_operator_required
@transaction.atomic
def cash_drop(request):
    """Remove cash from drawer to safe"""
    profile = request.user.userprofile
    if not profile.is_sales:
        return JsonResponse({'success': False, 'error': 'Permission denied'})
    
    drawer = get_or_create_active_drawer(request.user)
    if not drawer:
        return JsonResponse({'success': False, 'error': 'No open drawer found'})
    
    if request.method == 'POST':
        form = CashDropForm(request.POST)
        if form.is_valid():
            amount = form.cleaned_data['amount']
            description = form.cleaned_data.get('description', 'Cash drop to safe')
            notes = form.cleaned_data.get('notes', '')
            
            # Check if amount exceeds expected balance (what should be in drawer)
            drawer.calculate_expected_balance()
            if amount > drawer.expected_balance:
                return JsonResponse({'success': False, 'error': f'Amount exceeds expected balance of GH₵{drawer.expected_balance}'})
            
            # Check if approval is required (drops > GH₵ 5000)
            requires_approval = amount > Decimal('5000')
            
            if requires_approval and not profile.is_manager:
                # Request manager approval
                return JsonResponse({
                    'success': False,
                    'requires_approval': True,
                    'message': 'Manager approval required for cash drops over GH₵ 5,000'
                })
            
            # Get instructed_by from form
            instructed_by = form.cleaned_data.get('instructed_by')
            if not instructed_by:
                # If not provided, use current user if they're a manager
                instructed_by = request.user if profile.is_manager else None
            
            # Create cash drop transaction with complete details
            cash_transaction = CashTransaction.objects.create(
                drawer=drawer,
                transaction_type='drop',
                amount=amount,
                description=f"Cash drop: {description}",
                notes=f'Cash drop of GH₵{amount} at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")} by {request.user.username}. Instructed by: {instructed_by.get_full_name() if instructed_by else "N/A"}. {notes}',
                requires_approval=requires_approval,
                approved_by=request.user if profile.is_manager else None,
                approved_at=timezone.now() if profile.is_manager else None,
                instructed_by=instructed_by,
                created_by=request.user
            )
            
            # Update drawer totals and keep current_balance in sync with expected
            drawer.total_cash_drops += amount
            drawer.calculate_expected_balance()
            drawer.current_balance = drawer.expected_balance
            drawer.save(update_fields=['total_cash_drops', 'expected_balance', 'current_balance', 'last_activity'])
            
            log_sales_audit(
                'cash_drop',
                request.user,
                description=f"Cash drop: GH₵{amount} - {description}",
                request=request
            )
            
            return JsonResponse({
                'success': True,
                'message': f'Cash drop of GH₵{amount} recorded',
                'new_balance': float(drawer.current_balance)
            })
    
    return JsonResponse({'success': False, 'error': 'Invalid request'})

@pos_operator_required
@transaction.atomic
def paid_out(request):
    """Record paid out transaction (petty cash, expenses)"""
    profile = request.user.userprofile
    if not profile.is_sales:
        return JsonResponse({'success': False, 'error': 'Permission denied'})
    
    drawer = get_or_create_active_drawer(request.user)
    if not drawer:
        return JsonResponse({'success': False, 'error': 'No open drawer found'})
    
    if request.method == 'POST':
        form = PaidOutForm(request.POST)
        if form.is_valid():
            amount = form.cleaned_data['amount']
            description = form.cleaned_data['description']
            notes = form.cleaned_data.get('notes', '')
            
            # Check if amount exceeds expected balance (what should be in drawer)
            drawer.calculate_expected_balance()
            if amount > drawer.expected_balance:
                return JsonResponse({'success': False, 'error': f'Amount exceeds expected balance of GH₵{drawer.expected_balance}'})
            
            # Get instructed_by from form
            instructed_by = form.cleaned_data.get('instructed_by')
            if not instructed_by:
                # If not provided, use current user if they're a manager
                instructed_by = request.user if profile.is_manager else None
            
            # Create paid out transaction with complete details
            cash_transaction = CashTransaction.objects.create(
                drawer=drawer,
                transaction_type='paid_out',
                amount=amount,
                description=f"Paid out: {description}",
                notes=f'Paid out GH₵{amount} at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")} by {request.user.username}. Instructed by: {instructed_by.get_full_name() if instructed_by else "N/A"}. {notes}',
                instructed_by=instructed_by,
                created_by=request.user
            )
            
            # Update drawer totals and keep current_balance in sync with expected
            drawer.total_paid_outs += amount
            drawer.calculate_expected_balance()
            drawer.current_balance = drawer.expected_balance
            drawer.save(update_fields=['total_paid_outs', 'expected_balance', 'current_balance', 'last_activity'])
            
            log_sales_audit(
                'paid_out',
                request.user,
                description=f"Paid out: GH₵{amount} - {description}",
                request=request
            )
            
            return JsonResponse({
                'success': True,
                'message': f'Paid out of GH₵{amount} recorded',
                'new_balance': float(drawer.current_balance)
            })
    
    return JsonResponse({'success': False, 'error': 'Invalid request'})

@pos_operator_required
@transaction.atomic
def close_drawer(request):
    """Close drawer and reconcile"""
    profile = request.user.userprofile
    drawer = get_or_create_active_drawer(request.user)
    if not drawer:
        messages.warning(request, 'You do not have an open drawer.')
        return redirect('open_drawer')
    
    if request.method == 'POST':
        form = CashDrawerCloseForm(request.POST)
        if form.is_valid():
            counted_balance = form.cleaned_data['counted_balance']
            closing_notes = form.cleaned_data.get('closing_notes', '')
            
            # Recalculate all totals from transactions before closing
            from django.db.models import Sum
            transactions = drawer.cash_transactions.all()
            
            drawer.total_cash_sales = transactions.filter(transaction_type='sale').aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            
            drawer.total_cash_refunds = transactions.filter(transaction_type='refund').aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            
            drawer.total_cash_drops = transactions.filter(transaction_type='drop').aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            
            drawer.total_paid_outs = transactions.filter(transaction_type='paid_out').aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            
            # Set counted balance (physical count) and update current balance
            drawer.counted_balance = counted_balance
            drawer.current_balance = counted_balance  # Current balance comes from physical count only
            
            # Get discrepancy explanation from form
            discrepancy_explanation = form.cleaned_data.get('discrepancy_explanation', '')
            
            # Calculate discrepancy: counted_balance - expected_balance
            # Don't save yet - we'll save everything together at the end
            drawer.calculate_expected_balance()
            drawer.calculate_discrepancy(save=False)
            
            # Check if explanation is required (discrepancy > GH₵5.00)
            if abs(drawer.discrepancy) > Decimal('5.00') and not discrepancy_explanation:
                form.add_error('discrepancy_explanation', 'Explanation is required for discrepancies above GH₵5.00')
                # Re-render form with error
                denominations = drawer.denominations.all().order_by('-denomination')
                context = {
                    'drawer': drawer,
                    'form': form,
                    'denominations': denominations,
                    'profile': profile,
                }
                return render(request, 'sales/cash_drawer/close_drawer.html', context)
            
            # Set discrepancy explanation
            drawer.discrepancy_explanation = discrepancy_explanation
            
            # Flag large discrepancies for manager review (cashier can still close shift)
            if abs(drawer.discrepancy) > Decimal('20.00'):
                drawer.discrepancy_requires_approval = True
                messages.warning(
                    request,
                    f'Large discrepancy (GH₵{abs(drawer.discrepancy):.2f}) flagged — '
                    'manager can review in Cash monitoring.',
                )
            
            # Create closing transaction with complete details
            CashTransaction.objects.create(
                drawer=drawer,
                transaction_type='count',
                amount=counted_balance,
                description=f'Drawer closed by {request.user.username}',
                notes=f'Drawer {drawer.drawer_id} closed at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")}. '
                      f'Opened: {drawer.opened_at.strftime("%Y-%m-%d %H:%M")} by {drawer.user.username}. '
                      f'Opening Float: GH₵{drawer.opening_float}. '
                      f'Counted: GH₵{counted_balance}, Expected: GH₵{drawer.expected_balance}, '
                      f'Discrepancy: GH₵{drawer.discrepancy}. '
                      f'Total Sales: GH₵{drawer.total_cash_sales}, Refunds: GH₵{drawer.total_cash_refunds}, '
                      f'Drops: GH₵{drawer.total_cash_drops}, Paid Outs: GH₵{drawer.total_paid_outs}. '
                      f'{closing_notes}',
                created_by=request.user
            )
            
            # Update drawer status and save all changes together
            drawer.status = 'closed'
            drawer.closed_at = timezone.now()
            drawer.closing_notes = closing_notes
            
            # Ensure all calculated fields are saved
            try:
                drawer.save()
            except Exception as e:
                import traceback
                messages.error(request, f'Error closing drawer: {str(e)}')
                print(f"Error saving drawer: {e}")
                print(traceback.format_exc())
                # Re-render form with error
                denominations = drawer.denominations.all().order_by('-denomination')
                context = {
                    'drawer': drawer,
                    'form': form,
                    'denominations': denominations,
                    'profile': profile,
                }
                return render(request, 'sales/cash_drawer/close_drawer.html', context)
            
            # Log drawer closing in audit log with complete details
            from core.models import AuditLog
            AuditLog.objects.create(
                user=request.user,
                action_type='drawer_closed',
                description=f'Cash drawer {drawer.drawer_id} closed. '
                           f'Opened: {drawer.opened_at.strftime("%Y-%m-%d %H:%M")} by {drawer.user.username}. '
                           f'Opening Float: GH₵{drawer.opening_float}. '
                           f'Total Sales: GH₵{drawer.total_cash_sales}, Refunds: GH₵{drawer.total_cash_refunds}, '
                           f'Drops: GH₵{drawer.total_cash_drops}, Paid Outs: GH₵{drawer.total_paid_outs}. '
                           f'Counted: GH₵{counted_balance}, Expected: GH₵{drawer.expected_balance}, '
                           f'Discrepancy: GH₵{drawer.discrepancy}',
                ip_address=request.META.get('REMOTE_ADDR', ''),
            )
            
            log_sales_audit(
                'drawer_closed',
                request.user,
                description=f"Drawer {drawer.drawer_id} closed. Counted: GH₵{counted_balance}, Discrepancy: GH₵{drawer.discrepancy}",
                request=request
            )
            
            if drawer.discrepancy != 0:
                messages.warning(request, f'Drawer closed with discrepancy: GH₵{drawer.discrepancy}')
            else:
                messages.success(request, 'Drawer closed successfully with no discrepancy!')
            
            return redirect('drawer_status')
        else:
            # Form is invalid - show errors
            messages.error(request, 'Please correct the errors below.')
            # Recalculate expected balance for display
            drawer.calculate_expected_balance()
    else:
        # Pre-fill with expected balance
        drawer.calculate_expected_balance()
        form = CashDrawerCloseForm(initial={
            'counted_balance': drawer.expected_balance
        })
    
    # Get denominations for counting
    denominations = drawer.denominations.all().order_by('-denomination')
    
    context = {
        'drawer': drawer,
        'form': form,
        'denominations': denominations,
        'profile': profile,
    }
    return render(request, 'sales/cash_drawer/close_drawer.html', context)

@login_required
def manager_cash_monitoring(request):
    """Manager/Accountant dashboard for monitoring all cash drawers with real database data"""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_cash_monitoring')
    if resp:
        return resp
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_accountant):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get all open drawers with real-time calculations (totals from transactions for consistency)
    open_drawers = CashDrawer.objects.filter(status='open').select_related('user').order_by('-opened_at')
    
    # Recalculate totals from transactions so manager sees same data as sales (after each sale)
    for drawer in open_drawers:
        recalculate_drawer_totals_from_transactions(drawer)
    
    # Calculate totals from database
    total_open_balance = sum(drawer.current_balance for drawer in open_drawers)
    total_expected = sum(drawer.expected_balance for drawer in open_drawers)
    total_cash_sales = sum(drawer.total_cash_sales for drawer in open_drawers)
    total_cash_refunds = sum(drawer.total_cash_refunds for drawer in open_drawers)
    total_cash_drops = sum(drawer.total_cash_drops for drawer in open_drawers)
    total_paid_outs = sum(drawer.total_paid_outs for drawer in open_drawers)
    
    # Get recent transactions across all drawers (last 50)
    recent_transactions = CashTransaction.objects.filter(
        drawer__status='open'
    ).select_related('drawer', 'created_by', 'sale', 'return_transaction').order_by('-created_at')[:50]
    
    # Get drawers with discrepancies (if any are in reconciling status)
    reconciling_drawers = CashDrawer.objects.filter(status='reconciling').select_related('user')
    
    # Get today's statistics
    from datetime import date
    today = date.today()
    today_drawers = CashDrawer.objects.filter(
        opened_at__date=today
    ).select_related('user')
    
    today_total_sales = sum(drawer.total_cash_sales for drawer in today_drawers)
    today_total_refunds = sum(drawer.total_cash_refunds for drawer in today_drawers)
    today_closed_drawers = CashDrawer.objects.filter(
        closed_at__date=today,
        status='closed'
    ).count()
    
    # Get drawers with large discrepancies (over GH₵ 10)
    drawers_with_discrepancies = []
    for drawer in open_drawers:
        if drawer.counted_balance is not None:
            drawer.calculate_discrepancy()
            if abs(drawer.discrepancy) > Decimal('10'):
                drawers_with_discrepancies.append(drawer)
    
    # Get locked drawers
    locked_drawers = CashDrawer.objects.filter(
        is_locked=True,
        status='open'
    ).select_related('user', 'locked_by').order_by('-locked_at')
    
    # Get transaction statistics by type
    transaction_stats = CashTransaction.objects.filter(
        drawer__status='open',
        created_at__date=today
    ).values('transaction_type').annotate(
        total_amount=Sum('amount'),
        count=Count('id')
    ).order_by('-total_amount')
    
    # Transaction filter params (read before use in tx_cashier_id)
    tx_date_from = request.GET.get('tx_date_from', '')
    tx_date_to = request.GET.get('tx_date_to', '')
    tx_type = request.GET.get('tx_type', '')
    tx_cashier = request.GET.get('tx_cashier', '')
    
    # Full drawer records (all drawers initiated by sales personnel) with pagination and filters
    drawer_date_from = request.GET.get('drawer_date_from', '')
    drawer_date_to = request.GET.get('drawer_date_to', '')
    drawer_cashier = request.GET.get('drawer_cashier', '')
    drawer_status_filter = request.GET.get('drawer_status', '')  # open, closed, all
    drawer_list_qs = CashDrawer.objects.all().select_related('user').order_by('-opened_at')
    if drawer_date_from:
        try:
            d = dt.strptime(drawer_date_from, '%Y-%m-%d').date()
            drawer_list_qs = drawer_list_qs.filter(opened_at__date__gte=d)
        except ValueError:
            pass
    if drawer_date_to:
        try:
            d = dt.strptime(drawer_date_to, '%Y-%m-%d').date()
            drawer_list_qs = drawer_list_qs.filter(opened_at__date__lte=d)
        except ValueError:
            pass
    if drawer_cashier:
        drawer_list_qs = drawer_list_qs.filter(user_id=drawer_cashier)
    if drawer_status_filter == 'open':
        drawer_list_qs = drawer_list_qs.filter(status='open')
    elif drawer_status_filter == 'closed':
        drawer_list_qs = drawer_list_qs.filter(status='closed')
    drawer_paginator = Paginator(drawer_list_qs, 15)
    drawer_page = request.GET.get('drawer_page', 1)
    drawer_page_obj = drawer_paginator.get_page(drawer_page)
    from django.contrib.auth.models import User
    from core.models import UserProfile
    sales_user_ids = list(CashDrawer.objects.values_list('user_id', flat=True).distinct())
    drawer_cashiers = User.objects.filter(id__in=sales_user_ids).order_by('username') if sales_user_ids else User.objects.filter(userprofile__role='sales').order_by('username')
    try:
        drawer_cashier_id = int(drawer_cashier) if drawer_cashier and str(drawer_cashier).isdigit() else None
    except (ValueError, TypeError):
        drawer_cashier_id = None
    try:
        tx_cashier_id = int(tx_cashier) if tx_cashier and str(tx_cashier).isdigit() else None
    except (ValueError, TypeError):
        tx_cashier_id = None
    
    # All transactions with pagination and filters
    tx_list_qs = CashTransaction.objects.all().select_related(
        'drawer', 'created_by', 'sale', 'return_transaction'
    ).order_by('-created_at')
    if tx_date_from:
        try:
            d = dt.strptime(tx_date_from, '%Y-%m-%d').date()
            tx_list_qs = tx_list_qs.filter(created_at__date__gte=d)
        except ValueError:
            pass
    if tx_date_to:
        try:
            d = dt.strptime(tx_date_to, '%Y-%m-%d').date()
            tx_list_qs = tx_list_qs.filter(created_at__date__lte=d)
        except ValueError:
            pass
    if tx_type:
        tx_list_qs = tx_list_qs.filter(transaction_type=tx_type)
    if tx_cashier:
        tx_list_qs = tx_list_qs.filter(created_by_id=tx_cashier)
    tx_invoice = (request.GET.get('tx_invoice', '') or '').strip()
    if tx_invoice:
        tx_list_qs = tx_list_qs.filter(sale__isnull=False, sale__invoice_number__icontains=tx_invoice)
    tx_paginator = Paginator(tx_list_qs, 25)
    tx_page = request.GET.get('tx_page', 1)
    tx_page_obj = tx_paginator.get_page(tx_page)
    
    context = {
        'open_drawers': open_drawers,
        'total_open_balance': total_open_balance,
        'total_expected': total_expected,
        'total_cash_sales': total_cash_sales,
        'total_cash_refunds': total_cash_refunds,
        'total_cash_drops': total_cash_drops,
        'total_paid_outs': total_paid_outs,
        'recent_transactions': recent_transactions,
        'reconciling_drawers': reconciling_drawers,
        'drawers_with_discrepancies': drawers_with_discrepancies,
        'locked_drawers': locked_drawers,
        'today_total_sales': today_total_sales,
        'today_total_refunds': today_total_refunds,
        'today_closed_drawers': today_closed_drawers,
        'transaction_stats': transaction_stats,
        'profile': profile,
        'drawer_page_obj': drawer_page_obj,
        'drawer_date_from': drawer_date_from,
        'drawer_date_to': drawer_date_to,
        'drawer_cashier': drawer_cashier,
        'drawer_status_filter': drawer_status_filter,
        'drawer_cashiers': drawer_cashiers,
        'drawer_cashier_id': drawer_cashier_id,
        'tx_cashier_id': tx_cashier_id,
        'tx_page_obj': tx_page_obj,
        'tx_date_from': tx_date_from,
        'tx_date_to': tx_date_to,
        'tx_type': tx_type,
        'tx_cashier': tx_cashier,
        'tx_invoice': tx_invoice,
        'tx_type_choices': CashTransaction.TRANSACTION_TYPES,
    }
    return render(request, 'core/cash_monitoring.html', context)


@login_required
def manager_drawer_detail(request, drawer_id):
    """View a single cash drawer's details and transactions (manager/accountant)."""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_accountant):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    drawer = get_object_or_404(CashDrawer, id=drawer_id)
    recalculate_drawer_totals_from_transactions(drawer)
    if drawer.counted_balance is not None:
        drawer.calculate_discrepancy()
    transactions = drawer.cash_transactions.all().select_related(
        'created_by', 'sale', 'return_transaction'
    ).order_by('-created_at')[:200]
    context = {
        'drawer': drawer,
        'transactions': transactions,
        'profile': profile,
    }
    return render(request, 'core/drawer_detail.html', context)

def record_cash_sale(drawer, sale, amount):
    """
    Record cash sale in drawer (called from POS).
    Updates total_cash_sales, expected_balance, and current_balance so drawer status reflects the sale.
    NOTE: This function is NOT decorated with @login_required because it's called from within
    an already-authenticated view (complete_sale).
    """
    if not drawer or drawer.status != 'open':
        print(f"Warning: Cannot record cash sale - drawer is None or not open. Drawer: {drawer}, Status: {drawer.status if drawer else 'None'}")
        return False
    
    try:
        with transaction.atomic():
            # Use latest drawer state from DB (avoid stale totals)
            drawer.refresh_from_db()
            if drawer.status != 'open':
                return False

            # Create cash sale transaction (source of truth for totals)
            CashTransaction.objects.create(
                drawer=drawer,
                transaction_type='sale',
                amount=amount,
                sale=sale,
                description=f"Cash sale: {sale.invoice_number} - GH₵{amount}",
                notes=f'Sale recorded at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")} by {sale.created_by.username}. Invoice: {sale.invoice_number}',
                created_by=sale.created_by
            )

            # Recompute totals from all transactions and persist (expected + current so UI updates)
            drawer.total_cash_sales = drawer.cash_transactions.filter(transaction_type='sale').aggregate(
                total=Sum('amount')
            )['total'] or Decimal('0')
            drawer.calculate_expected_balance()
            drawer.current_balance = drawer.expected_balance
            drawer.save(update_fields=['total_cash_sales', 'expected_balance', 'current_balance', 'last_activity'])
            
            print(f"Successfully recorded cash sale: {sale.invoice_number}, Amount: GH₵{amount}, Expected: GH₵{drawer.expected_balance}")
        
        return True
    except Exception as e:
        import traceback
        print(f"Error recording cash sale: {e}")
        print(traceback.format_exc())
        return False

@login_required
@transaction.atomic
def record_cash_refund(drawer, return_transaction, amount):
    """Record cash refund in drawer (called from returns)"""
    if not drawer or drawer.status != 'open':
        return False
    
    try:
        # Create cash refund transaction with complete details
        CashTransaction.objects.create(
            drawer=drawer,
            transaction_type='refund',
            amount=amount,
            return_transaction=return_transaction,
            description=f"Cash refund: {return_transaction.return_number} - GH₵{amount}",
            notes=f'Cash refund of GH₵{amount} at {timezone.now().strftime("%Y-%m-%d %H:%M:%S")} by {return_transaction.processed_by.username}. Return: {return_transaction.return_number}',
            created_by=return_transaction.processed_by
        )
        
        # Update drawer totals and keep current_balance in sync with expected
        drawer.total_cash_refunds += amount
        drawer.calculate_expected_balance()
        drawer.current_balance = drawer.expected_balance
        drawer.save(update_fields=['total_cash_refunds', 'expected_balance', 'current_balance', 'last_activity'])
        
        return True
    except Exception as e:
        print(f"Error recording cash refund: {e}")
        return False
