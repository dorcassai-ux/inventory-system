from django.http import JsonResponse
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_http_methods
from django.db.models import Sum, Count, F, Q
from django.utils import timezone
from datetime import date, timedelta
from sales.models import Sale, Return, CashDrawer, CreditApplication, Customer
from inventory.models import Product, PurchaseOrder, StockBatch
from accounting.models import Expense, Receivable
from .models import SystemMetric, BackupHistory, AuditLog, ActiveSession, SalesTarget

@login_required
@require_http_methods(["GET"])
def dashboard_metrics(request):
    """AJAX endpoint for real-time dashboard metrics"""
    profile = request.user.userprofile
    today = date.today()
    this_month_start = today.replace(day=1)
    
    metrics = {}
    
    if profile.is_admin:
        # Admin metrics
        metrics['total_users'] = {
            'value': request.user.__class__.objects.filter(is_active=True).count(),
            'trend': 'up'  # Would calculate from previous period
        }
        metrics['active_users'] = ActiveSession.objects.filter(is_active=True).count()
        metrics['security_alerts'] = AuditLog.objects.filter(
            action_type='security_alert',
            timestamp__gte=timezone.now() - timedelta(days=7)
        ).count()
        
        last_backup = BackupHistory.objects.filter(status='success').order_by('-created_at').first()
        metrics['last_backup'] = {
            'date': last_backup.created_at.isoformat() if last_backup else None,
            'size': last_backup.backup_size if last_backup else 0,
            'status': last_backup.status if last_backup else 'none'
        }
        
        # System metrics
        try:
            import psutil
            metrics['cpu_usage'] = psutil.cpu_percent(interval=0.1)
            metrics['memory_usage'] = psutil.virtual_memory().percent
        except ImportError:
            cpu_metric = SystemMetric.objects.filter(metric_type='cpu').order_by('-timestamp').first()
            memory_metric = SystemMetric.objects.filter(metric_type='memory').order_by('-timestamp').first()
            metrics['cpu_usage'] = cpu_metric.value if cpu_metric else 0
            metrics['memory_usage'] = memory_metric.value if memory_metric else 0
        
    elif profile.is_manager:
        # Manager metrics
        month_sales = Sale.objects.filter(
            sale_date__date__gte=this_month_start,
            status='completed'
        ).aggregate(total=Sum('total_amount'))
        metrics['total_sales'] = float(month_sales['total'] or 0)
        
        metrics['low_stock_items'] = Product.objects.filter(
            current_stock__lte=F('min_stock_level'),
            is_active=True
        ).count()
        
        metrics['pending_credits'] = CreditApplication.objects.filter(status='pending').count()
        
        # Target achievement
        monthly_target = SalesTarget.objects.filter(
            period_type='monthly',
            target_date__year=today.year,
            target_date__month=today.month
        ).first()
        if monthly_target:
            monthly_target.achieved_amount = month_sales['total'] or 0
            monthly_target.save()
            metrics['target_achievement'] = float(monthly_target.achievement_percentage)
        else:
            metrics['target_achievement'] = 0
        
    elif profile.is_accountant:
        # Accountant metrics
        month_revenue = Sale.objects.filter(
            sale_date__date__gte=this_month_start,
            status='completed'
        ).aggregate(total=Sum('total_amount'))
        metrics['total_revenue'] = float(month_revenue['total'] or 0)
        
        month_expenses = Expense.objects.filter(
            expense_date__gte=this_month_start,
            is_approved=True
        ).aggregate(total=Sum('amount'))
        metrics['total_expenses'] = float(month_expenses['total'] or 0)
        
        metrics['net_profit'] = metrics['total_revenue'] - metrics['total_expenses']
        if metrics['total_revenue'] > 0:
            metrics['profit_margin'] = (metrics['net_profit'] / metrics['total_revenue']) * 100
        else:
            metrics['profit_margin'] = 0
        
    elif profile.is_sales:
        # Sales metrics
        today_sales = Sale.objects.filter(
            sale_date__date=today,
            status='completed',
            created_by=request.user
        ).aggregate(total=Sum('total_amount'))
        metrics['today_sales'] = float(today_sales['total'] or 0)
        
        metrics['transactions_today'] = Sale.objects.filter(
            sale_date__date=today,
            created_by=request.user
        ).count()
        
        metrics['pending_returns'] = Return.objects.filter(status='pending').count()
        
        latest_drawer = CashDrawer.objects.filter(user=request.user).order_by('-created_at').first()
        if latest_drawer and latest_drawer.action == 'open':
            metrics['cash_drawer'] = float(latest_drawer.opening_balance)
        else:
            metrics['cash_drawer'] = 0
        
    elif profile.is_stock_keeper:
        # Stock Keeper metrics
        metrics['low_stock_items'] = Product.objects.filter(
            current_stock__lte=F('min_stock_level'),
            is_active=True
        ).count()
        
        metrics['expiring_soon'] = StockBatch.objects.filter(
            expiry_date__lte=today + timedelta(days=30),
            expiry_date__gte=today,
            is_available=True
        ).count()
        
        metrics['pending_deliveries'] = PurchaseOrder.objects.filter(
            status__in=['ordered', 'partial']
        ).count()
    
    return JsonResponse(metrics)

@login_required
@require_http_methods(["GET"])
def sales_chart_data(request):
    """AJAX endpoint for sales chart data"""
    profile = request.user.userprofile
    period = request.GET.get('period', 'week')  # day, week, month, quarter
    
    today = date.today()
    
    if period == 'day':
        start_date = today
        end_date = today
    elif period == 'week':
        start_date = today - timedelta(days=7)
        end_date = today
    elif period == 'month':
        start_date = today.replace(day=1)
        end_date = today
    elif period == 'quarter':
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        start_date = today.replace(month=quarter_start_month, day=1)
        end_date = today
    else:
        start_date = today - timedelta(days=7)
        end_date = today
    
    # Get sales data grouped by date
    sales_data = Sale.objects.filter(
        sale_date__date__gte=start_date,
        sale_date__date__lte=end_date,
        status='completed'
    ).extra(
        select={'day': "date(sale_date)"}
    ).values('day').annotate(
        total=Sum('total_amount'),
        count=Count('id')
    ).order_by('day')
    
    # Get targets if available
    targets_data = []
    if profile.is_manager:
        targets = SalesTarget.objects.filter(
            target_date__gte=start_date,
            target_date__lte=end_date
        )
        for target in targets:
            targets_data.append({
                'date': target.target_date.isoformat(),
                'target': float(target.target_amount),
                'achieved': float(target.achieved_amount)
            })
    
    return JsonResponse({
        'sales': list(sales_data),
        'targets': targets_data,
        'period': period
    })

@login_required
@require_http_methods(["GET"])
def expense_chart_data(request):
    """AJAX endpoint for expense chart data"""
    period = request.GET.get('period', 'month')
    today = date.today()
    
    if period == 'month':
        start_date = today.replace(day=1)
        end_date = today
    elif period == 'quarter':
        quarter_start_month = ((today.month - 1) // 3) * 3 + 1
        start_date = today.replace(month=quarter_start_month, day=1)
        end_date = today
    else:
        start_date = today.replace(day=1)
        end_date = today
    
    # Expenses by category
    expenses_by_category = Expense.objects.filter(
        expense_date__gte=start_date,
        expense_date__lte=end_date,
        is_approved=True
    ).values('category__name').annotate(
        total=Sum('amount')
    ).order_by('-total')
    
    # Expenses over time
    expenses_over_time = Expense.objects.filter(
        expense_date__gte=start_date,
        expense_date__lte=end_date,
        is_approved=True
    ).extra(
        select={'day': "date(expense_date)"}
    ).values('day').annotate(
        total=Sum('amount')
    ).order_by('day')
    
    return JsonResponse({
        'by_category': list(expenses_by_category),
        'over_time': list(expenses_over_time),
        'period': period
    })

@login_required
@require_http_methods(["GET"])
def recent_transactions(request):
    """AJAX endpoint for recent transactions feed"""
    limit = int(request.GET.get('limit', 10))
    
    recent_sales = Sale.objects.filter(
        status='completed'
    ).select_related('customer', 'created_by').order_by('-sale_date')[:limit]
    
    transactions = []
    for sale in recent_sales:
        transactions.append({
            'id': sale.id,
            'invoice_number': sale.invoice_number,
            'customer': sale.customer.name if sale.customer else sale.customer_name,
            'amount': float(sale.total_amount),
            'payment_method': sale.get_payment_method_display(),
            'date': sale.sale_date.isoformat(),
            'user': sale.created_by.username
        })
    
    return JsonResponse({'transactions': transactions})
