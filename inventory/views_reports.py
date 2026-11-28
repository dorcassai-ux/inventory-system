from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum, Count, Q, F
from django.http import HttpResponse
from django.utils import timezone
from datetime import date, timedelta
from decimal import Decimal
import csv
from inventory.models import Product, Location, StockLocation, PurchaseOrder, GoodsReceivingNote, GRNItem, BreakBulkTransfer
from sales.models import Sale, SaleItem

@login_required
def daily_stock_report(request):
    """Daily Stock Report for Stock Manager"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get date range from request
    report_date = request.GET.get('date', date.today().isoformat())
    try:
        report_date = date.fromisoformat(report_date)
    except (ValueError, TypeError):
        report_date = date.today()
    
    # Calculate previous day for comparison
    prev_date = report_date - timedelta(days=1)
    
    # Get all products
    products = Product.objects.filter(is_active=True).order_by('name')
    
    # Get warehouse and shelf locations
    warehouse_locations = Location.objects.filter(
        location_type__in=['warehouse', 'cold_storage', 'frozen', 'dry_storage']
    )
    shelf_locations = Location.objects.filter(location_type='shop_floor')
    
    # Prepare product data
    product_data = []
    total_warehouse_value = Decimal('0')
    total_shelf_value = Decimal('0')
    total_warehouse_boxes = Decimal('0')
    total_warehouse_pieces = Decimal('0')
    total_shelf_pieces = Decimal('0')
    
    for product in products:
        warehouse_stock = product.get_warehouse_stock()
        shelf_stock = product.get_shelf_stock()
        
        warehouse_value = warehouse_stock['boxes'] * product.cost_price
        shelf_value = (shelf_stock['pieces'] / product.conversion_factor) * product.cost_price if product.conversion_factor > 0 else Decimal('0')
        
        total_warehouse_value += warehouse_value
        total_shelf_value += shelf_value
        total_warehouse_boxes += warehouse_stock['boxes']
        total_warehouse_pieces += warehouse_stock['pieces']
        total_shelf_pieces += shelf_stock['pieces']
        
        # Get today's movements
        today_sales_retail = SaleItem.objects.filter(
            sale__sale_date__date=report_date,
            sale__status='completed',
            product=product,
            unit_type='retail'
        ).aggregate(total=Sum('quantity_retail'))['total'] or Decimal('0')
        
        today_sales_bulk = SaleItem.objects.filter(
            sale__sale_date__date=report_date,
            sale__status='completed',
            product=product,
            unit_type='bulk'
        ).aggregate(total=Sum('quantity_bulk'))['total'] or Decimal('0')
        
        # Get today's receipts for this product (from GRN items)
        today_received = GRNItem.objects.filter(
            grn__received_date=report_date,
            grn__status='completed',
            purchase_order_item__product=product
        ).aggregate(total=Sum('accepted_quantity'))['total'] or Decimal('0')
        
        # Get today's break-bulk
        today_break_bulk = BreakBulkTransfer.objects.filter(
            completed_at__date=report_date,
            status='completed',
            product=product
        ).aggregate(total=Sum('quantity_bulk'))['total'] or Decimal('0')
        
        # Shelf pieces as boxes equivalent (for display; no div filter in template)
        cf = product.conversion_factor or 0
        shelf_boxes_equiv = (shelf_stock['pieces'] / cf) if cf > 0 else None

        product_data.append({
            'product': product,
            'warehouse_boxes': warehouse_stock['boxes'],
            'warehouse_pieces': warehouse_stock['pieces'],
            'shelf_pieces': shelf_stock['pieces'],
            'shelf_boxes_equiv': shelf_boxes_equiv,
            'warehouse_value': warehouse_value,
            'shelf_value': shelf_value,
            'total_value': warehouse_value + shelf_value,
            'today_sales_retail': today_sales_retail,
            'today_sales_bulk': today_sales_bulk,
            'today_received': today_received,
            'today_break_bulk': today_break_bulk,
            'is_warehouse_low': product.is_warehouse_low_stock(),
            'is_shelf_low': product.is_shelf_low_stock(),
        })
    
    # Summary statistics
    summary = {
        'report_date': report_date,
        'total_products': products.count(),
        'total_warehouse_boxes': total_warehouse_boxes,
        'total_warehouse_pieces': total_warehouse_pieces,
        'total_shelf_pieces': total_shelf_pieces,
        'total_warehouse_value': total_warehouse_value,
        'total_shelf_value': total_shelf_value,
        'total_inventory_value': total_warehouse_value + total_shelf_value,
        'low_warehouse_count': sum(1 for p in product_data if p['is_warehouse_low']),
        'low_shelf_count': sum(1 for p in product_data if p['is_shelf_low']),
    }
    
    if request.GET.get('export') == 'csv':
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response.write('\ufeff')
        response['Content-Disposition'] = f'attachment; filename="daily_stock_{report_date.isoformat()}.csv"'
        w = csv.writer(response)
        w.writerow(['Daily Stock Report', report_date.isoformat()])
        w.writerow(['Product', 'Warehouse (boxes)', 'Shelf (pieces)', 'Total Value', 'Low Warehouse', 'Low Shelf'])
        for p in product_data:
            w.writerow([
                p['product'].name,
                str(p['warehouse_boxes']),
                str(p['shelf_pieces']),
                str(p['total_value']),
                'Yes' if p['is_warehouse_low'] else '',
                'Yes' if p['is_shelf_low'] else '',
            ])
        w.writerow([])
        w.writerow(['Summary', 'Value'])
        w.writerow(['Total Warehouse Value', str(summary['total_warehouse_value'])])
        w.writerow(['Total Shelf Value', str(summary['total_shelf_value'])])
        w.writerow(['Total Inventory Value', str(summary['total_inventory_value'])])
        return response
    
    context = {
        'product_data': product_data,
        'summary': summary,
        'profile': profile,
    }
    return render(request, 'inventory/reports/daily_stock_report.html', context)


def get_sales_analysis_context(request):
    """Shared context for Sales Analysis (used by inventory and manager modules)."""
    date_from = request.GET.get('date_from', (date.today() - timedelta(days=30)).isoformat())
    date_to = request.GET.get('date_to', date.today().isoformat())
    try:
        date_from = date.fromisoformat(date_from)
        date_to = date.fromisoformat(date_to)
    except (ValueError, TypeError):
        date_from = date.today() - timedelta(days=30)
        date_to = date.today()
    
    sales = Sale.objects.filter(
        sale_date__date__gte=date_from,
        sale_date__date__lte=date_to,
        status='completed'
    )
    
    # Calculate totals
    total_sales = sales.aggregate(total=Sum('total_amount'))['total'] or Decimal('0')
    
    # Retail vs Wholesale breakdown
    retail_sales = SaleItem.objects.filter(
        sale__in=sales,
        unit_type='retail'
    ).aggregate(
        total_pieces=Sum('quantity_retail'),
        total_value=Sum('line_total')
    )
    
    wholesale_sales = SaleItem.objects.filter(
        sale__in=sales,
        unit_type='bulk'
    ).aggregate(
        total_boxes=Sum('quantity_bulk'),
        total_value=Sum('line_total')
    )
    
    retail_value = retail_sales['total_value'] or Decimal('0')
    wholesale_value = wholesale_sales['total_value'] or Decimal('0')
    
    retail_percentage = (retail_value / total_sales * 100) if total_sales > 0 else Decimal('0')
    wholesale_percentage = (wholesale_value / total_sales * 100) if total_sales > 0 else Decimal('0')
    
    # Top products by value
    top_products = SaleItem.objects.filter(
        sale__in=sales
    ).values('product').annotate(
        total_retail_pieces=Sum('quantity_retail'),
        total_bulk_boxes=Sum('quantity_bulk'),
        total_value=Sum('line_total'),
        product_name=F('product__name')
    ).order_by('-total_value')[:10]
    
    # Add product details
    top_products_list = []
    for item in top_products:
        product = Product.objects.get(id=item['product'])
        top_products_list.append({
            'product': product,
            'retail_pieces': item['total_retail_pieces'] or Decimal('0'),
            'bulk_boxes': item['total_bulk_boxes'] or Decimal('0'),
            'total_value': item['total_value'] or Decimal('0'),
            'retail_percentage': (item['total_value'] / total_sales * 100) if total_sales > 0 else Decimal('0'),
        })
    
    # Sales by day
    daily_sales = sales.values('sale_date__date').annotate(
        total=Sum('total_amount'),
        count=Count('id')
    ).order_by('sale_date__date')
    
    # Profit margin analysis (simplified)
    # Calculate cost of goods sold
    cogs = Decimal('0')
    for sale_item in SaleItem.objects.filter(sale__in=sales):
        if sale_item.unit_type == 'bulk':
            cogs += sale_item.quantity_bulk * sale_item.product.cost_price
        else:
            # Retail: cost per piece = cost per box / pieces per box
            cost_per_piece = sale_item.product.cost_price / sale_item.product.conversion_factor if sale_item.product.conversion_factor > 0 else Decimal('0')
            cogs += sale_item.quantity_retail * cost_per_piece
    
    gross_profit = total_sales - cogs
    margin_percentage = (gross_profit / total_sales * 100) if total_sales > 0 else Decimal('0')
    
    # Retail margin
    retail_cogs = Decimal('0')
    for sale_item in SaleItem.objects.filter(sale__in=sales, unit_type='retail'):
        cost_per_piece = sale_item.product.cost_price / sale_item.product.conversion_factor if sale_item.product.conversion_factor > 0 else Decimal('0')
        retail_cogs += sale_item.quantity_retail * cost_per_piece
    
    retail_profit = retail_value - retail_cogs
    retail_margin = (retail_profit / retail_value * 100) if retail_value > 0 else Decimal('0')
    
    # Wholesale margin
    wholesale_cogs = Decimal('0')
    for sale_item in SaleItem.objects.filter(sale__in=sales, unit_type='bulk'):
        wholesale_cogs += sale_item.quantity_bulk * sale_item.product.cost_price
    
    wholesale_profit = wholesale_value - wholesale_cogs
    wholesale_margin = (wholesale_profit / wholesale_value * 100) if wholesale_value > 0 else Decimal('0')
    
    return {
        'date_from': date_from,
        'date_to': date_to,
        'total_sales': total_sales,
        'retail_value': retail_value,
        'wholesale_value': wholesale_value,
        'retail_percentage': retail_percentage,
        'wholesale_percentage': wholesale_percentage,
        'retail_pieces': retail_sales['total_pieces'] or Decimal('0'),
        'wholesale_boxes': wholesale_sales['total_boxes'] or Decimal('0'),
        'top_products': top_products_list,
        'daily_sales': daily_sales,
        'gross_profit': gross_profit,
        'cogs': cogs,
        'margin_percentage': margin_percentage,
        'retail_margin': retail_margin,
        'wholesale_margin': wholesale_margin,
    }


@login_required
def sales_analysis_report(request):
    """Sales Analysis Report - inventory module"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    context = get_sales_analysis_context(request)
    context['profile'] = profile
    return render(request, 'inventory/reports/sales_analysis_report.html', context)
