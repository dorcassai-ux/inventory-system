"""Stock Manager Tracking Views - Track all items stocked and sold"""
from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum, Count, F, Q, DecimalField
from django.db.models.functions import Coalesce
from django.utils import timezone
from datetime import date, timedelta
from decimal import Decimal

from .models import Product, StockLocation, GoodsReceivingNote, GRNItem
from sales.models import Sale, SaleItem


@login_required
def stock_tracking(request):
    """Comprehensive stock tracking - shows all items stocked and sold (retail + wholesale)"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get filter parameters
    category_id = request.GET.get('category')
    search = request.GET.get('search')
    date_from = request.GET.get('date_from')
    date_to = request.GET.get('date_to')
    unit_type_filter = request.GET.get('unit_type')  # 'retail', 'bulk', or 'all'
    
    # Date range defaults to last 30 days
    if not date_from:
        date_from = (date.today() - timedelta(days=30)).strftime('%Y-%m-%d')
    if not date_to:
        date_to = date.today().strftime('%Y-%m-%d')
    
    # Get all active products
    products = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    
    # Apply filters
    if search:
        products = products.filter(
            Q(name__icontains=search) |
            Q(sku__icontains=search) |
            Q(barcode__icontains=search)
        )
    
    if category_id:
        products = products.filter(category_id=category_id)
    
    # Get stock received (from GRNs) in date range
    date_from_obj = timezone.datetime.strptime(date_from, '%Y-%m-%d').date()
    date_to_obj = timezone.datetime.strptime(date_to, '%Y-%m-%d').date()
    
    grns = GoodsReceivingNote.objects.filter(
        received_date__gte=date_from_obj,
        received_date__lte=date_to_obj,
        status='completed'
    )
    
    # Get sales in date range
    sales = Sale.objects.filter(
        sale_date__gte=date_from_obj,
        sale_date__lte=date_to_obj,
        status='completed'
    )
    
    # Build product tracking data
    product_tracking = []
    
    for product in products:
        # Stock received (from GRNs)
        grn_items = GRNItem.objects.filter(
            grn__in=grns,
            purchase_order_item__product=product
        )
        total_received_pieces = grn_items.aggregate(
            total=Sum('accepted_quantity')
        )['total'] or Decimal('0')
        total_received_boxes = product.convert_retail_to_bulk(total_received_pieces)
        
        # Sales - Retail
        retail_sales = SaleItem.objects.filter(
            sale__in=sales,
            product=product,
            unit_type='retail'
        )
        total_sold_retail_pieces = retail_sales.aggregate(
            total=Sum('quantity_retail')
        )['total'] or Decimal('0')
        total_sold_retail_value = retail_sales.aggregate(
            total=Sum('line_total')
        )['total'] or Decimal('0')
        
        # Sales - Wholesale (Bulk)
        bulk_sales = SaleItem.objects.filter(
            sale__in=sales,
            product=product,
            unit_type='bulk'
        )
        total_sold_bulk_boxes = bulk_sales.aggregate(
            total=Sum('quantity_bulk')
        )['total'] or Decimal('0')
        total_sold_bulk_pieces = product.convert_bulk_to_retail(total_sold_bulk_boxes)
        total_sold_bulk_value = bulk_sales.aggregate(
            total=Sum('line_total')
        )['total'] or Decimal('0')
        
        # Total sold
        total_sold_pieces = total_sold_retail_pieces + total_sold_bulk_pieces
        total_sold_boxes = product.convert_retail_to_bulk(total_sold_pieces)
        total_sold_value = total_sold_retail_value + total_sold_bulk_value
        
        # Current stock
        current_stock_pieces = product.current_stock
        current_stock_boxes = product.bulk_stock
        
        # Apply unit type filter
        if unit_type_filter == 'retail' and total_sold_retail_pieces == 0 and total_received_pieces == 0:
            continue
        if unit_type_filter == 'bulk' and total_sold_bulk_boxes == 0 and total_received_boxes == 0:
            continue
        
        product_tracking.append({
            'product': product,
            'received_pieces': total_received_pieces,
            'received_boxes': total_received_boxes,
            'sold_retail_pieces': total_sold_retail_pieces,
            'sold_retail_value': total_sold_retail_value,
            'sold_bulk_boxes': total_sold_bulk_boxes,
            'sold_bulk_pieces': total_sold_bulk_pieces,
            'sold_bulk_value': total_sold_bulk_value,
            'total_sold_pieces': total_sold_pieces,
            'total_sold_boxes': total_sold_boxes,
            'total_sold_value': total_sold_value,
            'current_stock_pieces': current_stock_pieces,
            'current_stock_boxes': current_stock_boxes,
        })
    
    # Sort by total sold value (descending)
    product_tracking.sort(key=lambda x: x['total_sold_value'], reverse=True)
    
    # Summary statistics
    total_received_pieces = sum(item['received_pieces'] for item in product_tracking)
    total_received_boxes = sum(item['received_boxes'] for item in product_tracking)
    total_sold_retail_pieces = sum(item['sold_retail_pieces'] for item in product_tracking)
    total_sold_bulk_boxes = sum(item['sold_bulk_boxes'] for item in product_tracking)
    total_sold_bulk_pieces = sum(item['sold_bulk_pieces'] for item in product_tracking)  # Pieces from bulk sales
    total_sold_pieces = total_sold_retail_pieces + total_sold_bulk_pieces  # Total pieces sold (retail + bulk)
    total_sold_value = sum(item['total_sold_value'] for item in product_tracking)
    total_current_stock_pieces = sum(item['current_stock_pieces'] for item in product_tracking)
    total_current_stock_boxes = sum(item['current_stock_boxes'] for item in product_tracking)
    
    # Get categories for filter
    categories = Product.objects.filter(is_active=True).values_list('category', 'category__name').distinct()
    categories = [(cat_id, cat_name) for cat_id, cat_name in categories if cat_id]
    
    context = {
        'product_tracking': product_tracking,
        'date_from': date_from,
        'date_to': date_to,
        'categories': categories,
        'category_id': category_id,
        'search': search,
        'unit_type_filter': unit_type_filter or 'all',
        'summary': {
            'total_received_pieces': total_received_pieces,
            'total_received_boxes': total_received_boxes,
            'total_sold_retail_pieces': total_sold_retail_pieces,
            'total_sold_bulk_boxes': total_sold_bulk_boxes,
            'total_sold_bulk_pieces': total_sold_bulk_pieces,
            'total_sold_pieces': total_sold_pieces,
            'total_sold_value': total_sold_value,
            'total_current_stock_pieces': total_current_stock_pieces,
            'total_current_stock_boxes': total_current_stock_boxes,
        },
        'profile': profile,
    }
    
    return render(request, 'inventory/stock_tracking.html', context)
