from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth import logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.models import User
from django.contrib import messages
from django.views.decorators.http import require_POST
from django.db.models import Q, Sum, Count, F, Case, When, Value, DecimalField
from django.http import JsonResponse
from django.http import HttpResponse
from django.utils import timezone
from datetime import date, timedelta
import os
from .models import UserProfile, AuditLog, ActiveSession
from .forms import (
    UserCreateForm, UserEditForm, CreditApprovalForm,
    StockUpdateForm, ExpenseForm, BackupForm
)


class BootstrapPasswordChangeView(auth_views.PasswordChangeView):
    """Password change view that clears first-login enforcement flag."""

    template_name = 'registration/password_change_form.html'

    def form_valid(self, form):
        response = super().form_valid(form)
        profile = getattr(self.request.user, 'userprofile', None)
        if profile and profile.force_password_change:
            profile.force_password_change = False
            profile.save(update_fields=['force_password_change'])
        return response


class RoleAwareLoginView(auth_views.LoginView):
    """
    Login view that enforces first-login password change for bootstrap admin
    and any user marked with force_password_change.
    """
    template_name = 'core/login.html'

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        profile = getattr(user, 'userprofile', None)
        if profile:
            bootstrap_username = os.environ.get('BOOTSTRAP_ADMIN_USERNAME', 'admin').strip() or 'admin'
            bootstrap_password = os.environ.get('BOOTSTRAP_ADMIN_PASSWORD', 'Admin@12345')
            if (
                not profile.force_password_change
                and user.username == bootstrap_username
                and bool(bootstrap_password)
                and user.check_password(bootstrap_password)
            ):
                profile.force_password_change = True
                profile.save(update_fields=['force_password_change'])
            if profile.force_password_change:
                return redirect('password_change')
            if profile.has_shop_backoffice:
                return redirect('manager_module_home')
            if profile.is_sales:
                return redirect('sales_index')
        return response

def get_client_ip(request):
    """Get client IP address from request"""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0]
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip

@require_POST
def logout_view(request):
    """Custom logout view that checks for open drawer and logs the logout action"""
    if request.user.is_authenticated:
        # Get user info before logout
        user = request.user
        username = user.username
        ip_address = get_client_ip(request)
        user_agent = request.META.get('HTTP_USER_AGENT', '')[:500]
        session_key = request.session.session_key
        profile = user.userprofile
        
        # Check if sales personnel has open drawer - require closing before logout
        if profile.is_sales:
            try:
                from sales.models import CashDrawer
                open_drawer = CashDrawer.objects.filter(
                    user=user,
                    status='open'
                ).exclude(is_locked=True).first()
                
                if open_drawer:
                    # Redirect to close drawer page with message
                    messages.warning(request, 'You have an open cash drawer. Please close it before logging out.')
                    return redirect('close_drawer')
            except Exception as e:
                # Don't break logout if check fails
                pass
        
        # Log logout action with timestamp
        try:
            AuditLog.objects.create(
                user=user,
                action_type='logout',
                description=f'User {username} logged out of the system',
                ip_address=ip_address,
                user_agent=user_agent,
            )
        except Exception as e:
            # Don't break logout if logging fails
            pass
        
        # Deactivate session in ActiveSession
        try:
            if session_key:
                ActiveSession.objects.filter(
                    user=user,
                    session_key=session_key
                ).update(is_active=False)
        except Exception:
            pass
        
        # Perform logout
        logout(request)
        
        # Show success message
        messages.success(request, 'You have been successfully logged out.')
    
    # Redirect to login page
    return redirect('login')

@login_required
def dashboard(request):
    from django.utils import timezone
    from django.db.models import Sum, Count, Q, F
    from datetime import date, timedelta
    from sales.models import Sale, Return, CashDrawer, CreditApplication
    from inventory.models import Product, PurchaseOrder, StockBatch
    from accounting.models import Expense, Receivable
    from .models import AuditLog, BackupHistory, SystemMetric, ActiveSession
    
    profile = request.user.userprofile
    today = date.today()
    this_month_start = today.replace(day=1)

    if getattr(settings, 'MINI_SHOP_MODE', True):
        if profile.has_shop_backoffice:
            return redirect('manager_module_home')
        if profile.is_sales:
            return redirect('sales_index')
        if profile.is_stock_keeper:
            messages.warning(
                request,
                'Stock Keeper logins are not used in mini shop mode. '
                'Use Store Manager for back office or Sales Person for POS.',
            )
            logout(request)
            return redirect('login')

    if profile.has_shop_backoffice:
        return redirect('manager_module_home')
    
    # Role-based dashboard data (sales / legacy roles only)
    context = {
        'user': request.user,
        'profile': profile,
    }
    
    # Legacy role dashboards (manager/admin already redirected above)
    if profile.is_accountant:
        template = 'core/dashboard_accounting.html'
        context.setdefault('total_revenue', 0)
        context.setdefault('total_expenses', 0)
        context.setdefault('net_profit', 0)
        context.setdefault('profit', 0)
        context.setdefault('profit_margin', 0)
        context.setdefault('total_receivables', 0)
        context.setdefault('pending_expenses_count', 0)
        context.setdefault('pending_expenses_amount', 0)
        context.setdefault('vat_returns', [])
        context.setdefault('recent_expenses', [])
        context.setdefault('chart_labels', '[]')
        context.setdefault('chart_revenue', '[]')
        context.setdefault('chart_expenses', '[]')
        context.setdefault('chart_cat_labels', '[]')
        context.setdefault('chart_cat_values', '[]')
        # Real database queries for accountant (same as accounting index)
        month_revenue = Sale.objects.filter(
            sale_date__date__gte=this_month_start,
            sale_date__date__lte=today,
            status='completed'
        ).aggregate(total=Sum('total_amount'))
        context['total_revenue'] = month_revenue['total'] or 0
        
        month_expenses = Expense.objects.filter(
            expense_date__gte=this_month_start,
            expense_date__lte=today,
            status='approved'
        ).aggregate(total=Sum('amount'))
        context['total_expenses'] = month_expenses['total'] or 0
        
        context['net_profit'] = context['total_revenue'] - context['total_expenses']
        context['profit'] = context['net_profit']
        if context['total_revenue'] > 0:
            context['profit_margin'] = (context['net_profit'] / context['total_revenue']) * 100
        else:
            context['profit_margin'] = 0
        from accounting.models import Receivable, VATCalculation
        context['total_receivables'] = Receivable.objects.filter(balance__gt=0).aggregate(t=Sum('balance'))['t'] or 0
        context['pending_expenses_count'] = Expense.objects.filter(status='pending').count()
        context['pending_expenses_amount'] = Expense.objects.filter(status='pending').aggregate(t=Sum('amount'))['t'] or 0
        context['vat_returns'] = VATCalculation.objects.filter(is_filed=False).order_by('-period_end')[:5]
        # Chart data: last 6 months
        import json
        chart_labels, chart_revenue, chart_expenses = [], [], []
        for i in range(6):
            d = today.replace(day=1)
            for _ in range(5 - i):
                d = (d - timedelta(days=1)).replace(day=1)
            month_start_i = d
            month_end_i = (month_start_i + timedelta(days=31)).replace(day=1) - timedelta(days=1)
            if month_end_i > today:
                month_end_i = today
            chart_labels.append(month_start_i.strftime('%b %Y'))
            rev = Sale.objects.filter(sale_date__date__gte=month_start_i, sale_date__date__lte=month_end_i, status='completed').aggregate(t=Sum('total_amount'))['t'] or 0
            exp = Expense.objects.filter(expense_date__gte=month_start_i, expense_date__lte=month_end_i, status='approved').aggregate(t=Sum('amount'))['t'] or 0
            chart_revenue.append(float(rev))
            chart_expenses.append(float(exp))
        context['chart_labels'] = json.dumps(chart_labels)
        context['chart_revenue'] = json.dumps(chart_revenue)
        context['chart_expenses'] = json.dumps(chart_expenses)
        expense_by_cat = list(Expense.objects.filter(expense_date__gte=this_month_start, expense_date__lte=today, status='approved').values('category__name').annotate(total=Sum('amount')).order_by('-total')[:8])
        context['chart_cat_labels'] = json.dumps([x['category__name'] or 'Other' for x in expense_by_cat])
        context['chart_cat_values'] = json.dumps([float(x['total']) for x in expense_by_cat])
        context['recent_expenses'] = Expense.objects.filter(status='approved').select_related('category').order_by('-expense_date')[:5]
        # Cash monitoring: same drawers as manager/sales (link to one place)
        from sales.models import CashDrawer
        from sales.views_cash_drawer import recalculate_drawer_totals_from_transactions
        open_drawers_acc = CashDrawer.objects.filter(status='open').exclude(is_locked=True).select_related('user')
        for d in open_drawers_acc:
            recalculate_drawer_totals_from_transactions(d)
        context['open_drawers_count_accountant'] = open_drawers_acc.count()
        context['open_drawers_total_expected_acc'] = sum(d.expected_balance for d in open_drawers_acc)
        # Recent sales (same Sale data as sales module)
        context['recent_sales_accountant'] = Sale.objects.filter(status='completed').select_related('customer', 'created_by').order_by('-sale_date')[:10]
        
    elif profile.is_sales:
        template = 'core/dashboard_sales.html'
        # Real database queries for sales
        # Today's sales
        today_sales = Sale.objects.filter(
            sale_date__date=today,
            status='completed',
            created_by=request.user
        ).aggregate(total=Sum('total_amount'))
        context['today_sales'] = today_sales['total'] or 0
        
        # Transactions today
        context['transactions_today'] = Sale.objects.filter(
            sale_date__date=today,
            created_by=request.user
        ).count()
        
        # Pending returns
        from sales.models import ReturnTransaction
        pending_returns = ReturnTransaction.objects.filter(status='pending').count()
        context['pending_returns'] = pending_returns
        
        # Cash drawer - recalculate from transactions so sales/dashboard always show current data
        from sales.models import CashDrawer
        from sales.views_cash_drawer import recalculate_drawer_totals_from_transactions
        active_drawer = CashDrawer.objects.filter(
            user=request.user,
            status='open'
        ).exclude(is_locked=True).first()
        
        if active_drawer:
            recalculate_drawer_totals_from_transactions(active_drawer)
            active_drawer.refresh_from_db()
            context['cash_drawer'] = active_drawer.current_balance
            context['cash_drawer_expected'] = active_drawer.expected_balance
            context['cash_drawer_opening'] = active_drawer.opening_float
            context['cash_drawer_sales'] = active_drawer.total_cash_sales
            context['active_drawer_id'] = active_drawer.id
        else:
            context['cash_drawer'] = 0
            context['cash_drawer_expected'] = 0
            context['cash_drawer_opening'] = 0
            context['cash_drawer_sales'] = 0
        
        # Recent transactions (last 10)
        context['recent_sales'] = Sale.objects.filter(
            created_by=request.user
        ).select_related('customer').order_by('-sale_date')[:10]
        
        # Daily sales trend with date filtering
        from datetime import timedelta
        date_filter = request.GET.get('date_filter', 'week')  # today, week, month, year, date, custom
        date_from = request.GET.get('date_from', '')
        date_to = request.GET.get('date_to', '')
        actual_date = request.GET.get('actual_date', '')
        
        # Determine date range
        if date_filter == 'date' and actual_date:
            try:
                from datetime import datetime as dt
                actual_date_obj = dt.strptime(actual_date, '%Y-%m-%d').date()
                start_date = actual_date_obj
                end_date = actual_date_obj
                days = [actual_date_obj]
            except ValueError:
                start_date = today - timedelta(days=6)
                end_date = today
                days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
        elif date_filter == 'today':
            start_date = today
            end_date = today
            days = [today]
        elif date_filter == 'week':
            start_date = today - timedelta(days=6)
            end_date = today
            days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
        elif date_filter == 'month':
            start_date = today.replace(day=1)
            end_date = today
            # Get all days in month up to today
            days = []
            current = start_date
            while current <= end_date:
                days.append(current)
                current += timedelta(days=1)
        elif date_filter == 'year':
            start_date = today.replace(month=1, day=1)
            end_date = today
            # Get first day of each month
            days = []
            current = start_date
            while current <= end_date:
                days.append(current)
                if current.month == 12:
                    current = current.replace(year=current.year + 1, month=1)
                else:
                    current = current.replace(month=current.month + 1)
        elif date_filter == 'custom' and date_from and date_to:
            try:
                from datetime import datetime as dt
                start_date = dt.strptime(date_from, '%Y-%m-%d').date()
                end_date = dt.strptime(date_to, '%Y-%m-%d').date()
                days = []
                current = start_date
                while current <= end_date:
                    days.append(current)
                    current += timedelta(days=1)
            except ValueError:
                start_date = today - timedelta(days=6)
                end_date = today
                days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
        else:
            # Default: last 7 days
            start_date = today - timedelta(days=6)
            end_date = today
            days = [start_date + timedelta(days=i) for i in range((end_date - start_date).days + 1)]
        
        daily_sales_data = []
        daily_labels = []
        for day in days:
            day_sales = Sale.objects.filter(
                sale_date__date=day,
                status='completed',
                created_by=request.user
            ).aggregate(total=Sum('total_amount'))
            daily_sales_data.append(float(day_sales['total'] or 0))
            if date_filter == 'year':
                daily_labels.append(day.strftime('%b'))
            else:
                daily_labels.append(day.strftime('%b %d'))
        
        context['daily_sales_data'] = daily_sales_data
        context['daily_labels'] = daily_labels
        context['date_filter'] = date_filter
        context['date_from'] = date_from
        context['date_to'] = date_to
        context['actual_date'] = actual_date
        
        # Top products today
        from sales.models import SaleItem
        top_products = SaleItem.objects.filter(
            sale__sale_date__date=today,
            sale__created_by=request.user,
            sale__status='completed'
        ).values('product__name').annotate(
            total_qty=Sum('quantity'),
            total_revenue=Sum('line_total')
        ).order_by('-total_revenue')[:10]
        
        context['top_products'] = top_products
        
        # Cash drawer transactions history (last 20 transactions)
        from sales.models import CashTransaction
        if active_drawer:
            cash_transactions = CashTransaction.objects.filter(
                drawer=active_drawer
            ).select_related('created_by', 'instructed_by', 'sale').order_by('-created_at')[:20]
        else:
            cash_transactions = CashTransaction.objects.none()
        
        context['cash_transactions'] = cash_transactions
        
        # Loyalty rewards expiring soon (next 30 days) - from database
        from sales.models import LoyaltyProgram
        context['loyalty_expiring_count'] = LoyaltyProgram.objects.filter(
            points_expiry_date__gte=today,
            points_expiry_date__lte=today + timedelta(days=30),
            points__gt=0
        ).count()
        context['cash_drawer_low_threshold'] = 50  # GH₵ below which to show low-cash alert
        
    elif profile.is_stock_keeper:
        template = 'core/dashboard_stock.html'
        from inventory.models import Location
        from django.db.models import Sum, Count, Q
        
        # Total products
        total_products = Product.objects.filter(is_active=True).count()
        context['total_products'] = total_products
        
        # Low stock items (warehouse and shelf)
        low_warehouse_stock = []
        low_shelf_stock = []
        for product in Product.objects.filter(is_active=True):
            if product.is_warehouse_low_stock():
                warehouse_stock = product.get_warehouse_stock()
                low_warehouse_stock.append({
                    'product': product,
                    'current_boxes': warehouse_stock['boxes'],
                    'min_boxes': product.min_warehouse_boxes
                })
            if product.is_shelf_low_stock():
                shelf_stock = product.get_shelf_stock()
                low_shelf_stock.append({
                    'product': product,
                    'current_pieces': shelf_stock['pieces'],
                    'min_pieces': product.min_shelf_pieces
                })
        
        context['low_warehouse_stock'] = low_warehouse_stock[:10]  # Top 10
        context['low_shelf_stock'] = low_shelf_stock[:10]  # Top 10
        context['low_warehouse_count'] = len(low_warehouse_stock)
        context['low_shelf_count'] = len(low_shelf_stock)
        # Main low-stock count aligned with Low Stock page (same logic as manager dashboard)
        from inventory.views_stock import get_low_stock_count
        context['low_stock_items'] = get_low_stock_count()
        
        # Total inventory value (warehouse + shelf) from movement-based stock per product
        from decimal import Decimal
        warehouse_value = 0.0
        shelf_value = 0.0
        total_warehouse_boxes = Decimal('0')
        total_warehouse_pieces = Decimal('0')
        total_shelf_pieces = Decimal('0')
        for product in Product.objects.filter(is_active=True):
            wh = product.get_warehouse_stock()
            sh = product.get_shelf_stock()
            total_warehouse_boxes += wh['boxes']
            total_warehouse_pieces += wh['pieces']
            total_shelf_pieces += sh['pieces']
            warehouse_value += float(wh['boxes'] * product.cost_price)
            if product.conversion_factor and product.conversion_factor > 0:
                shelf_value += float((sh['pieces'] / product.conversion_factor) * product.cost_price)
        context['warehouse_value'] = warehouse_value
        context['shelf_value'] = shelf_value
        context['total_inventory_value'] = warehouse_value + shelf_value
        context['total_warehouse_boxes'] = total_warehouse_boxes
        context['total_warehouse_pieces'] = total_warehouse_pieces
        context['total_shelf_pieces'] = total_shelf_pieces
        
        # Stock by category
        from inventory.models import Category
        categories = Category.objects.all()
        category_data = []
        for category in categories:
            cat_products = Product.objects.filter(category=category, is_active=True)
            cat_warehouse_value = 0
            cat_shelf_value = 0
            for product in cat_products:
                wh_stock = product.get_warehouse_stock()
                sh_stock = product.get_shelf_stock()
                cat_warehouse_value += wh_stock['boxes'] * product.cost_price
                cat_shelf_value += (sh_stock['pieces'] / product.conversion_factor) * product.cost_price if product.conversion_factor > 0 else 0
            category_data.append({
                'category': category,
                'product_count': cat_products.count(),
                'warehouse_value': cat_warehouse_value,
                'shelf_value': cat_shelf_value,
                'total_value': cat_warehouse_value + cat_shelf_value
            })
        category_data.sort(key=lambda x: x['total_value'], reverse=True)
        context['category_data'] = category_data[:5]  # Top 5
        
        # Top moving products (today's sales) - from database; use quantity+unit_type when quantity_retail/bulk are 0
        from sales.models import SaleItem
        from decimal import Decimal
        today_sales = SaleItem.objects.filter(
            sale__sale_date__date=today,
            sale__status='completed'
        ).values('product').annotate(
            total_retail_pieces=Sum(
                Case(
                    When(unit_type='retail', then=F('quantity')),
                    When(unit_type='bulk', then=F('quantity_retail')),
                    default=Value(0),
                    output_field=DecimalField(max_digits=12, decimal_places=3)
                )
            ),
            total_bulk_boxes=Sum(
                Case(
                    When(unit_type='bulk', then=F('quantity')),
                    When(unit_type='retail', then=F('quantity_bulk')),
                    default=Value(0),
                    output_field=DecimalField(max_digits=12, decimal_places=3)
                )
            ),
            total_value=Sum('line_total')
        ).order_by('-total_value')[:10]
        
        top_products = []
        product_ids = [s['product'] for s in today_sales]
        products_by_id = {p.id: p for p in Product.objects.filter(id__in=product_ids).select_related('category')} if product_ids else {}
        for sale_data in today_sales:
            product = products_by_id.get(sale_data['product'])
            if not product:
                continue
            top_products.append({
                'product': product,
                'retail_pieces': sale_data['total_retail_pieces'] or Decimal('0'),
                'bulk_boxes': sale_data['total_bulk_boxes'] or Decimal('0'),
                'total_value': sale_data['total_value'] or Decimal('0')
            })
        context['top_products'] = top_products
        
        # Pending break-bulk transfers
        from inventory.models import BreakBulkTransfer
        pending_transfers = BreakBulkTransfer.objects.filter(status='pending').count()
        context['pending_transfers'] = pending_transfers
        
        # Expiring soon (within 30 days)
        expiring_soon = StockBatch.objects.filter(
            expiry_date__lte=today + timedelta(days=30),
            expiry_date__gte=today,
            is_available=True
        ).count()
        context['expiring_soon'] = expiring_soon
        
        # Pending deliveries (count and list for table)
        pending_po_qs = PurchaseOrder.objects.filter(
            status__in=['ordered', 'partial']
        ).select_related('supplier').order_by('-order_date')
        context['pending_deliveries'] = pending_po_qs.count()
        context['pending_po_list'] = list(pending_po_qs[:15])
        
        # Expiring batches (for Expiry Timeline widget) - next 30 days
        expiring_batches = StockBatch.objects.filter(
            expiry_date__lte=today + timedelta(days=30),
            expiry_date__gte=today,
            is_available=True,
            quantity__gt=0
        ).select_related('product').order_by('expiry_date')[:20]
        context['expiring_batches'] = [
            {
                'batch': b,
                'product_name': b.product.name,
                'batch_number': b.batch_number,
                'expiry_date': b.expiry_date,
                'days_left': (b.expiry_date - today).days,
                'quantity': b.quantity,
            }
            for b in expiring_batches
        ]
        
        # Chart data: stock by category (safe for template json_script)
        chart_labels = [c['category'].name for c in context['category_data']]
        max_val = max((float(c['total_value']) for c in context['category_data']), default=1)
        chart_values = [
            round(100 * float(c['total_value']) / max_val) if max_val else 0
            for c in context['category_data']
        ]
        context['chart_data'] = {'labels': chart_labels, 'values': chart_values}
        
    else:
        template = 'core/dashboard.html'
        context.setdefault('total_sales', 0)
        context.setdefault('low_stock_items', 0)
        if getattr(profile, 'is_admin', False) or getattr(profile, 'is_manager', False):
            from sales.models import Sale
            from django.db.models import Sum
            month_sales_g = Sale.objects.filter(
                sale_date__date__gte=this_month_start,
                status='completed'
            ).aggregate(total=Sum('total_amount'))
            context['total_sales'] = month_sales_g['total'] or 0
            from inventory.views_stock import get_low_stock_count
            context['low_stock_items'] = get_low_stock_count()
    
    return render(request, template, context)

@login_required
def profile_view(request):
    return render(request, 'core/profile.html', {'profile': request.user.userprofile})


def service_worker_js(request):
    js = r"""
const CACHE_NAME = 'inventory-system-v1';
const CDN_ASSETS = [
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css',
  'https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js',
  'https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js',
  'https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.2/css/all.min.css'
];

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(['/login/']).catch(() => null))
  );
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) => Promise.all(keys.map((k) => (k !== CACHE_NAME ? caches.delete(k) : null))))
  );
  self.clients.claim();
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);

  // Cache-first for known CDN assets (supports offline after first successful fetch)
  if (CDN_ASSETS.includes(url.href)) {
    event.respondWith(
      caches.match(req).then((cached) => {
        if (cached) return cached;
        return fetch(req).then((resp) => {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          return resp;
        });
      })
    );
    return;
  }

  // Network-first for app pages with offline fallback to cache
  if (req.mode === 'navigate') {
    event.respondWith(
      fetch(req)
        .then((resp) => {
          const clone = resp.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, clone));
          return resp;
        })
        .catch(() => caches.match(req).then((cached) => cached || caches.match('/login/')))
    );
    return;
  }
});
"""
    return HttpResponse(js, content_type='application/javascript')

# ============ ADMIN VIEWS ============

@login_required
def user_management(request):
    """View all users (admin or users with can_manage_users, e.g. store manager)"""
    profile = request.user.userprofile
    if not (profile.has_shop_backoffice or profile.can_manage_users):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('manager_module_home')

    in_manager_module = request.path.startswith('/manager-module/')
    users = User.objects.all().select_related('userprofile')
    context = {
        'users': users,
        'profile': profile,
        'mini_shop_mode': getattr(settings, 'MINI_SHOP_MODE', False),
        'in_manager_module': in_manager_module,
        'create_user_url': 'mm_create_user',
    }
    return render(request, 'core/user_management.html', context)

@login_required
def create_user(request):
    """Create a new user (Admin/Manager)"""
    profile = request.user.userprofile
    if not (profile.has_shop_backoffice or profile.can_manage_users):
        messages.error(request, "You don't have permission to create users.")
        return redirect('manager_module_home')

    users_list_url = 'mm_user_management'

    if request.method == 'POST':
        form = UserCreateForm(request.POST)
        if form.is_valid():
            user = form.save()
            AuditLog.objects.create(
                user=request.user,
                action_type='create',
                description=f'User created: {user.username} with role {user.userprofile.get_role_display()}',
                ip_address=get_client_ip(request),
                related_object_type='User',
                related_object_id=user.id
            )
            messages.success(request, f'User {user.username} created successfully!')
            return redirect(users_list_url)
    else:
        form = UserCreateForm()

    context = {
        'form': form,
        'profile': profile,
        'mini_shop_mode': getattr(settings, 'MINI_SHOP_MODE', False),
        'users_list_url': users_list_url,
    }
    return render(request, 'core/create_user.html', context)

@login_required
def edit_user(request, user_id):
    """Edit an existing user (admin or users with can_manage_users)"""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.can_manage_users):
        messages.error(request, "You don't have permission to edit users.")
        return redirect('dashboard')
    
    user = get_object_or_404(User, id=user_id)
    
    if request.method == 'POST':
        form = UserEditForm(request.POST, instance=user)
        if form.is_valid():
            form.save()
            # Log the action
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                description=f'User updated: {user.username}',
                ip_address=get_client_ip(request),
                related_object_type='User',
                related_object_id=user.id
            )
            messages.success(request, f'User {user.username} updated successfully!')
            return redirect('user_management')
    else:
        form = UserEditForm(instance=user)
    
    context = {
        'form': form,
        'user_obj': user,
        'profile': profile,
    }
    return render(request, 'core/edit_user.html', context)

@login_required
def delete_user(request, user_id):
    """Delete a user (Admin only)"""
    profile = request.user.userprofile
    if not profile.is_admin:
        messages.error(request, "You don't have permission to delete users.")
        return redirect('dashboard')
    
    user = get_object_or_404(User, id=user_id)
    
    if request.method == 'POST':
        username = user.username
        user_id = user.id
        user.delete()
        # Log the action
        AuditLog.objects.create(
            user=request.user,
            action_type='delete',
            description=f'User deleted: {username}',
            ip_address=get_client_ip(request),
            related_object_type='User',
            related_object_id=user_id
        )
        messages.success(request, f'User {username} deleted successfully!')
        return redirect('user_management')
    
    context = {
        'user_obj': user,
        'profile': profile,
    }
    return render(request, 'core/delete_user.html', context)

@login_required
def view_user_profile(request, user_id):
    """View a user's profile and details (Admin)."""
    profile = request.user.userprofile
    if not profile.is_admin and not getattr(profile, 'can_manage_users', False):
        messages.error(request, "You don't have permission to view user profiles.")
        return redirect('dashboard')
    target_user = get_object_or_404(User, id=user_id)
    target_profile = target_user.userprofile
    context = {
        'profile': profile,
        'user_obj': target_user,
        'target_profile': target_profile,
    }
    return render(request, 'core/view_user_profile.html', context)


@login_required
def view_user_dashboard(request, user_id):
    """View another user's dashboard (Admin/Manager)"""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.is_manager):
        messages.error(request, "You don't have permission to view other users' dashboards.")
        return redirect('dashboard')
    
    target_user = get_object_or_404(User, id=user_id)
    target_profile = target_user.userprofile
    
    # Render the appropriate dashboard template for the target user
    context = {
        'user': target_user,
        'profile': target_profile,
        'viewing_as': request.user,
    }
    
    # Determine which dashboard template to use
    if target_profile.has_shop_backoffice:
        return redirect('manager_module_home')
    elif target_profile.is_manager:
        template = 'core/dashboard_manager.html'
    elif target_profile.is_accountant:
        template = 'core/dashboard_accounting.html'
    elif target_profile.is_sales:
        template = 'core/dashboard_sales.html'
    elif target_profile.is_stock_keeper:
        template = 'core/dashboard_stock.html'
    else:
        template = 'core/dashboard.html'
    
    return render(request, template, context)

# ============ MANAGER VIEWS ============

@login_required
def credit_approvals(request):
    """Full credit list with pagination, filter, and action buttons. Plus table of all customers who bought on credit."""
    from django.conf import settings
    if getattr(settings, 'MINI_SHOP_MODE', True):
        messages.info(
            request,
            'Credit is handled at POS when you sell on account. '
            'Manage customer credit limits under Sales → Customers.',
        )
        profile = request.user.userprofile
        if profile.is_manager:
            return redirect('mm_sales_report')
        return redirect('dashboard')
    from sales.models import CreditApplication, Sale, Customer
    from django.core.paginator import Paginator
    from django.db.models import Sum, Max
    
    profile = request.user.userprofile
    if not (profile.is_manager or profile.can_approve_credit):
        messages.error(request, "You don't have permission to approve credits.")
        return redirect('dashboard')
    
    status_filter = request.GET.get('status', '')
    search = request.GET.get('search', '').strip()
    qs = CreditApplication.objects.all().select_related('customer', 'approver').order_by('-created_at')
    if status_filter and status_filter in ('pending', 'approved', 'rejected'):
        qs = qs.filter(status=status_filter)
    if search:
        qs = qs.filter(
            Q(customer__name__icontains=search) |
            Q(customer__phone__icontains=search) |
            Q(purpose__icontains=search)
        )
    paginator = Paginator(qs, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    # All customers who have bought on credit (at least one completed sale with payment_method='credit')
    credit_sales = Sale.objects.filter(
        payment_method='credit',
        status='completed',
        customer_id__isnull=False
    ).values('customer_id').annotate(
        total_credit_sales=Sum('total_amount'),
        last_credit_sale=Max('sale_date')
    ).order_by('-last_credit_sale')
    customer_ids = [r['customer_id'] for r in credit_sales]
    credit_customers = Customer.objects.filter(id__in=customer_ids).order_by('name') if customer_ids else []
    # Build list with totals and last sale
    credit_sales_map = {r['customer_id']: r for r in credit_sales}
    credit_customers_list = []
    for c in credit_customers:
        info = credit_sales_map.get(c.id, {})
        credit_customers_list.append({
            'customer': c,
            'total_credit_sales': info.get('total_credit_sales') or 0,
            'last_credit_sale': info.get('last_credit_sale'),
        })
    
    context = {
        'credit_list': list(page_obj.object_list),
        'page_obj': page_obj,
        'status_filter': status_filter,
        'search': search,
        'profile': profile,
        'credit_customers_list': credit_customers_list,
    }
    return render(request, 'core/credit_approvals.html', context)

@login_required
def approve_credit(request, credit_id):
    """Approve or reject a credit sale"""
    from django.conf import settings
    if getattr(settings, 'MINI_SHOP_MODE', True):
        messages.info(request, 'Credit approvals are not used in mini shop mode.')
        return redirect('manager_module_home')
    from sales.models import CreditApplication
    
    profile = request.user.userprofile
    if not (profile.is_manager or profile.can_approve_credit):
        messages.error(request, "You don't have permission to approve credits.")
        return redirect('dashboard')
    
    credit = get_object_or_404(CreditApplication, id=credit_id)
    
    if request.method == 'POST':
        form = CreditApprovalForm(request.POST)
        if form.is_valid():
            action = form.cleaned_data['action']
            notes = form.cleaned_data.get('notes', '')
            
            credit.status = 'approved' if action == 'approve' else 'rejected'
            credit.approver = request.user
            credit.approval_date = timezone.now()
            credit.approval_notes = notes
            credit.save()
            
            # Update customer credit limit if approved
            if action == 'approve':
                credit.customer.credit_limit = credit.requested_amount
                credit.customer.save()
            
            # Log the action
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                description=f'Credit application {action}d: {credit.customer.name} - ${credit.requested_amount}',
                ip_address=get_client_ip(request),
                related_object_type='CreditApplication',
                related_object_id=credit.id
            )
            
            messages.success(request, f'Credit {action}d successfully!')
            return redirect('credit_approvals')
    else:
        form = CreditApprovalForm()
    
    context = {
        'form': form,
        'credit': credit,
        'profile': profile,
    }
    return render(request, 'core/approve_credit.html', context)

# ============ STOCK KEEPER VIEWS ============

@login_required
def update_stock(request, product_id):
    """Update stock level for a product"""
    from inventory.models import Product, StockAdjustment
    from inventory.utils_movements import create_adjustment_movement
    
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to update stock.")
        return redirect('dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    
    if request.method == 'POST':
        form = StockUpdateForm(request.POST)
        if form.is_valid():
            quantity = form.cleaned_data['quantity']
            adjustment_type = form.cleaned_data['adjustment_type']
            notes = form.cleaned_data.get('notes', '')
            
            previous_stock = product.get_current_stock(unit_type='retail')
            
            # Determine adjustment quantity (in retail units / pieces)
            if adjustment_type == 'add':
                adjustment_qty = quantity
            elif adjustment_type == 'remove':
                adjustment_qty = -quantity
            else:  # set
                current = product.get_current_stock(unit_type='retail')
                adjustment_qty = quantity - current
            
            # Create stock adjustment movement (source of truth); unit_type is 'piece' for retail
            create_adjustment_movement(
                product=product,
                quantity=adjustment_qty,
                unit_type='piece',  # retail/pieces
                adjustment_type=adjustment_type,
                location=None,  # Total stock adjustment
                reference_type='StockAdjustment',
                reference_id='',
                created_by=request.user,
                notes=notes
            )
            
            new_stock = product.get_current_stock(unit_type='retail')
            
            # Create stock adjustment record (for audit/history)
            StockAdjustment.objects.create(
                product=product,
                adjustment_type=adjustment_type,
                quantity=abs(adjustment_qty),
                previous_stock=previous_stock,
                new_stock=new_stock,
                reason=notes,
                adjusted_by=request.user,
                is_approved=True  # Auto-approve for stock keepers
            )
            
            # Log the action
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                description=f'Stock updated: {product.name} - {adjustment_type} {quantity}',
                ip_address=get_client_ip(request),
                related_object_type='Product',
                related_object_id=product.id
            )
            
            messages.success(request, f'Stock updated successfully!')
            return redirect('product_list')
    else:
        form = StockUpdateForm()
    
    context = {
        'form': form,
        'product': product,
        'profile': profile,
    }
    return render(request, 'core/update_stock.html', context)

# ============ ACCOUNTANT VIEWS ============

@login_required
def record_expense(request):
    """Record a new expense (Accountant)"""
    from accounting.models import Expense, ExpenseCategory
    
    profile = request.user.userprofile
    if not profile.is_accountant:
        messages.error(request, "You don't have permission to record expenses.")
        return redirect('dashboard')
    
    if request.method == 'POST':
        from accounting.forms import ExpenseForm as AccountingExpenseForm
        form = AccountingExpenseForm(request.POST, request.FILES)
        if form.is_valid():
            expense = form.save(commit=False)
            expense.recorded_by = request.user
            # Auto-approve if amount is less than threshold
            if expense.amount < 1000:
                expense.is_approved = True
            else:
                expense.requires_approval = True
            expense.save()
            
            # Log the action
            AuditLog.objects.create(
                user=request.user,
                action_type='create',
                description=f'Expense recorded: {expense.category.name} - ${expense.amount}',
                ip_address=get_client_ip(request),
                related_object_type='Expense',
                related_object_id=expense.id
            )
            
            messages.success(request, 'Expense recorded successfully!')
            return redirect('dashboard')
    else:
        from accounting.forms import ExpenseForm as AccountingExpenseForm
        form = AccountingExpenseForm()
    
    context = {
        'form': form,
        'profile': profile,
    }
    return render(request, 'core/record_expense.html', context)

# ============ SYSTEM VIEWS (manager module) ============

from . import views_admin
from . import views_api

# Alias system views

audit_logs = views_admin.audit_logs
export_audit_logs = views_admin.export_audit_logs
system_settings = views_admin.system_settings
network_config = views_admin.network_config
system_metrics = views_admin.system_metrics
database_backup = views_admin.database_backup
database_restore = views_admin.database_restore

# Alias API views
dashboard_metrics = views_api.dashboard_metrics
sales_chart_data = views_api.sales_chart_data
expense_chart_data = views_api.expense_chart_data
recent_transactions = views_api.recent_transactions

# Import manager views
from . import views_manager

# Alias manager views - only import functions that exist
kpis_dashboard = views_manager.kpis_dashboard
# Other manager views will be imported as they are added to views_manager
