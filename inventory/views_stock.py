"""
Stock Management Views - Inventory, Low Stock, Expiry, Receiving, Warehouse
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.conf import settings
from django.db import transaction
from django.db.models import Sum, Q, Count
from django.core.paginator import Paginator
from .models import Category, Supplier, Location
from django.utils import timezone
from datetime import date
from decimal import Decimal

from .models import (
    Product, Category, StockBatch, StockAdjustment, PurchaseOrder, PurchaseOrderItem,
    GoodsReceivingNote, GRNItem, Supplier, Location, StockLocation, StockMovement,
    PendingDirectReceipt, DirectReceiptApproval, CategoryAttributeMapping,
)
from .forms import StockAdjustmentForm, PurchaseOrderForm, PurchaseOrderItemForm, SupplierForm, ProductForm
from .utils_movements import create_purchase_movement
from .attribute_utils import build_and_validate_category_attributes
from .location_utils import (
    get_storage_locations, get_default_warehouse, ensure_default_locations,
    is_single_location_mode, get_default_storage_location, get_default_receiving_location,
)
from core.models import AuditLog
from core.mini_shop import mini_shop_receive_url_name, redirect_po_disabled, redirect_direct_receipts_queue


def _product_attributes_display(product):
    """Build list of (attribute_display_name, value) for Basic Info. Uses category attribute names (e.g. Brand, Litres)."""
    if not product or not getattr(product, 'category_id', None):
        return []
    from django.utils.text import slugify
    attrs_json = getattr(product, 'attributes_json', None) or {}
    # Same code_key as product create/edit: slugify(name).replace('-','_') + '_code'
    def code_key(attr):
        return (slugify(attr.name) or 'attr').replace('-', '_') + '_code'
    result = []
    for mapping in CategoryAttributeMapping.objects.filter(category=product.category).select_related('attribute').order_by('display_order', 'attribute__name'):
        attr = mapping.attribute
        key = code_key(attr)
        val = attrs_json.get(key) or attrs_json.get(key.replace('_code', ''))
        if val is not None and str(val).strip():
            result.append((attr.name, str(val).strip()))
    return result


def _add_stock_limit_warnings(request, products):
    """Add warning/error messages if any product's stock is outside min/max for warehouse or shelf."""
    for product in products:
        product.refresh_from_db()
        bulk = product.bulk_stock
        retail = product.retail_stock
        if product.min_warehouse_boxes is not None and bulk is not None:
            if bulk < product.min_warehouse_boxes:
                messages.warning(
                    request,
                    f'Stock alert: "{product.name}" warehouse stock ({bulk} bulk unit) is below minimum ({product.min_warehouse_boxes}). Update stock levels or receive more.'
                )
            if product.max_warehouse_boxes is not None and bulk > product.max_warehouse_boxes:
                messages.warning(
                    request,
                    f'Stock alert: "{product.name}" warehouse stock ({bulk} bulk unit) exceeds maximum ({product.max_warehouse_boxes}). Update stock levels or move stock.'
                )
        if product.min_shelf_pieces is not None and retail is not None:
            if retail < product.min_shelf_pieces:
                messages.warning(
                    request,
                    f'Stock alert: "{product.name}" shelf stock ({retail} base unit) is below minimum ({product.min_shelf_pieces}). Update stock levels.'
                )
            if product.max_shelf_pieces is not None and retail > product.max_shelf_pieces:
                messages.warning(
                    request,
                    f'Stock alert: "{product.name}" shelf stock ({retail} base unit) exceeds maximum ({product.max_shelf_pieces}). Update stock levels.'
                )


@login_required
def inventory_management(request):
    """Main inventory management dashboard: base/bulk qty, cost, markup, total value, low stock alerts."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    products = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    search = request.GET.get('search', '')
    category_id = request.GET.get('category', '')
    low_stock_only = request.GET.get('low_stock') in ('1', 'on', 'yes')
    
    if search:
        products = products.filter(
            Q(name__icontains=search) |
            Q(barcode__icontains=search) |
            Q(sku__icontains=search)
        )
    if category_id:
        products = products.filter(category_id=category_id)
    categories = Category.objects.all().order_by('name')
    products_list = list(products[:200])
    if low_stock_only:
        products_list = [p for p in products_list if p.is_base_below_min or p.is_bulk_below_min or p.is_low_stock()][:150]
    else:
        products_list = products_list[:150]
    
    total_inventory_value = sum((p.get_total_inventory_value() for p in products_list), Decimal('0'))
    base_below_min_count = sum(1 for p in products_list if p.is_base_below_min)
    bulk_below_min_count = sum(1 for p in products_list if p.is_bulk_below_min)
    
    from .models import PriceList
    price_lists = list(PriceList.objects.all().order_by('name')[:10])
    
    context = {
        'products': products_list,
        'categories': categories,
        'inventory_value': total_inventory_value,
        'price_lists': price_lists,
        'search': search,
        'selected_category': category_id,
        'low_stock_only': low_stock_only,
        'base_below_min_count': base_below_min_count,
        'bulk_below_min_count': bulk_below_min_count,
        'profile': profile,
    }
    return render(request, 'inventory/inventory_management.html', context)

def get_low_stock_count():
    """
    Count of products that are below minimum (same logic as get_low_stock_context).
    Uses total stock from locations (or global) vs min_stock_level/min_shelf_pieces and min_warehouse_boxes.
    Used by manager dashboard so the number matches the Low Stock page (critical + warning).
    """
    products = Product.objects.filter(is_active=True)
    all_locations = list(Location.objects.filter(is_active=True).order_by('name'))
    count = 0
    for product in products:
        total_stock_base = sum(
            product.get_current_stock(location=loc, unit_type='retail') for loc in all_locations
        )
        if total_stock_base == 0:
            global_retail = product.get_current_stock(location=None, unit_type='retail')
            if global_retail != 0:
                total_stock_base = global_retail
        cf = product.conversion_factor or Decimal('1')
        total_stock_bulk = (total_stock_base / cf).quantize(Decimal('0.01')) if cf else Decimal('0')
        min_base = product.min_stock_level or product.min_shelf_pieces
        min_bulk = product.min_warehouse_boxes
        is_base_below_min = min_base is not None and total_stock_base < min_base
        is_bulk_below_min = min_bulk is not None and total_stock_bulk < min_bulk
        if is_base_below_min or is_bulk_below_min:
            count += 1
    return count


def get_low_stock_context(request):
    """Shared context for Low Stock (used by inventory and manager modules). Returns (context_dict, redirect_response_or_None)."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        return None, redirect('dashboard')
    search = request.GET.get('search', '').strip()
    category_id = request.GET.get('category', '')
    subcategory_id = request.GET.get('subcategory', '')
    supplier_id = request.GET.get('supplier', '')
    urgency_filter = request.GET.get('urgency', '')
    products = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    if search:
        products = products.filter(
            Q(name__icontains=search) | Q(sku__icontains=search) | Q(barcode__icontains=search) | Q(description__icontains=search)
        )
    if subcategory_id:
        products = products.filter(category_id=subcategory_id)
    elif category_id:
        products = products.filter(Q(category_id=category_id) | Q(category__parent_id=category_id))
    if supplier_id:
        products = products.filter(supplier_id=supplier_id)
    all_locations = list(Location.objects.filter(is_active=True).order_by('name'))
    low_stock_products = []
    critical_items = []
    warning_items = []
    notice_items = []
    ok_items = []
    for product in products:
        # Total stock from all active locations (generic, no hardcoded warehouse/shelf)
        total_stock_base = sum(
            product.get_current_stock(location=loc, unit_type='retail') for loc in all_locations
        )
        # If movements don't use locations (to_location/from_location null), sum over locations is 0
        if total_stock_base == 0:
            global_retail = product.get_current_stock(location=None, unit_type='retail')
            if global_retail != 0:
                total_stock_base = global_retail
        cf = product.conversion_factor or Decimal('1')
        total_stock_bulk = (total_stock_base / cf).quantize(Decimal('0.01')) if cf else Decimal('0')
        min_base = product.min_stock_level or product.min_shelf_pieces
        min_bulk = product.min_warehouse_boxes
        is_base_below_min = min_base is not None and total_stock_base < min_base
        is_bulk_below_min = min_bulk is not None and total_stock_bulk < min_bulk
        # Stock % = (current / min) × 100, capped at 100%
        if min_base and min_base > 0:
            raw_pct = (total_stock_base / min_base * 100)
            stock_percentage = min(Decimal('100'), max(Decimal('0'), raw_pct))
        else:
            stock_percentage = Decimal('0') if is_base_below_min else Decimal('100')
        if is_base_below_min:
            urgency = 'critical'
        elif is_bulk_below_min:
            urgency = 'warning'
        elif not is_base_below_min and not is_bulk_below_min:
            urgency = 'ok'
        else:
            urgency = 'critical' if stock_percentage <= 25 else ('warning' if stock_percentage <= 50 else 'notice')
        if urgency_filter and urgency != urgency_filter:
            continue
        item_data = {
            'product': product,
            'current_stock': total_stock_base,
            'total_stock_bulk': total_stock_bulk,
            'total_stock_base': total_stock_base,
            'min_stock': product.min_stock_level,
            'min_base': min_base,
            'min_bulk': min_bulk,
            'max_stock': product.max_stock_level,
            'suggested_quantity': max(Decimal('0'), (product.max_stock_level or Decimal('0')) - total_stock_base),
            'stock_percentage': stock_percentage,
            'urgency': urgency,
            'is_base_below_min': is_base_below_min,
            'is_bulk_below_min': is_bulk_below_min,
        }
        low_stock_products.append(item_data)
        if urgency == 'critical':
            critical_items.append(item_data)
        elif urgency == 'warning':
            warning_items.append(item_data)
        elif urgency == 'ok':
            ok_items.append(item_data)
        else:
            notice_items.append(item_data)
    def _urgency_order(item):
        u = item['urgency']
        if u == 'critical':
            return (0, item['stock_percentage'])
        if u == 'warning':
            return (1, item['stock_percentage'])
        if u == 'notice':
            return (2, item['stock_percentage'])
        return (3, Decimal('0'))  # ok last
    low_stock_products.sort(key=_urgency_order)
    paginator = Paginator(low_stock_products, 25)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    categories = Category.objects.filter(is_active=True).order_by('name')
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    subcategories = []
    if category_id and str(category_id).strip():
        try:
            subcategories = list(
                Category.objects.filter(parent_id=int(category_id), is_active=True).order_by('name')
            )
        except (ValueError, TypeError):
            subcategories = []
    context = {
        'low_stock_products': page_obj,
        'page_obj': page_obj,
        'critical_items': critical_items,
        'warning_items': warning_items,
        'notice_items': notice_items,
        'ok_items': ok_items,
        'profile': profile,
        'categories': categories,
        'suppliers': suppliers,
        'search': search,
        'selected_category': category_id,
        'selected_subcategory': subcategory_id,
        'selected_supplier': supplier_id,
        'urgency_filter': urgency_filter,
        'subcategories': subcategories,
        'can_create_po': not getattr(settings, 'MINI_SHOP_MODE', True) and (profile.is_manager or profile.can_manage_inventory),
        'order_po_url_name': (
            mini_shop_receive_url_name(profile)
            if getattr(settings, 'MINI_SHOP_MODE', True)
            else ('manager_create_purchase_order' if profile.is_manager else 'create_purchase_order')
        ),
    }
    return context, None


@login_required
def low_stock_management(request):
    """Low stock alerts (Stock Keeper, Manager) - inventory module."""
    from core.mini_shop import redirect_manager_preserve_query
    resp = redirect_manager_preserve_query(request, 'mm_restock')
    if resp:
        return resp
    context, redirect_resp = get_low_stock_context(request)
    if redirect_resp is not None:
        messages.error(request, "You don't have permission to access this page.")
        return redirect_resp
    return render(request, 'inventory/low_stock_management.html', context)


@login_required
def product_location_stock(request, product_id):
    """View stock by location for a specific product"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('low_stock_management')
    
    product = get_object_or_404(Product, id=product_id, is_active=True)
    locations = list(Location.objects.filter(is_active=True).order_by('name'))
    min_base = product.min_stock_level or product.min_shelf_pieces
    min_bulk = product.min_warehouse_boxes
    total_base = sum(product.get_current_stock(location=loc, unit_type='retail') for loc in locations)
    if total_base == 0:
        global_retail = product.get_current_stock(location=None, unit_type='retail')
        if global_retail != 0:
            total_base = global_retail
    cf = product.conversion_factor or Decimal('1')
    total_bulk = (total_base / cf).quantize(Decimal('0.01')) if cf else Decimal('0')
    is_base_below_min = min_base is not None and total_base < min_base
    is_bulk_below_min = min_bulk is not None and total_bulk < min_bulk

    location_stock = []
    for location in locations:
        stock_retail = product.get_current_stock(location=location, unit_type='retail')
        stock_bulk = product.get_current_stock(location=location, unit_type='bulk')
        has_stock = stock_retail > 0 or stock_bulk > 0
        if has_stock:
            status = 'OK'
        elif is_base_below_min:
            status = 'Critical'
        else:
            status = 'Low'
        location_stock.append({
            'location': location,
            'stock_retail': stock_retail,
            'stock_bulk': stock_bulk,
            'status': status,
        })
    
    context = {
        'product': product,
        'location_stock': location_stock,
        'profile': profile,
        'total_stock_base': total_base,
        'total_stock_bulk': total_bulk,
        'min_base': min_base,
        'min_bulk': min_bulk,
    }
    return render(request, 'inventory/product_location_stock.html', context)


@login_required
def product_stock_details(request, product_id):
    """View total received, sold, and remaining for a product (from StockMovement)."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('inventory_management')

    product = get_object_or_404(Product, id=product_id, is_active=True)
    cf = product.conversion_factor or Decimal('1')
    movements = product.stock_movements.filter(is_reversed=False)

    # Total received (purchase + return) in retail units
    received_movements = movements.filter(movement_type__in=['purchase', 'return'])
    total_received_retail = Decimal('0')
    total_received_bulk = Decimal('0')
    for m in received_movements:
        if m.unit_type == 'box':
            total_received_bulk += m.quantity
            total_received_retail += m.quantity * cf
        else:
            total_received_retail += m.quantity
            total_received_bulk += m.quantity / cf if cf else Decimal('0')

    # Total sold (sales + damage) in retail units
    sold_movements = movements.filter(
        movement_type__in=['sale_wholesale', 'sale_retail_piece', 'sale_retail_box', 'damage']
    )
    total_sold_retail = Decimal('0')
    total_sold_bulk = Decimal('0')
    for m in sold_movements:
        if m.unit_type == 'box':
            total_sold_bulk += m.quantity
            total_sold_retail += m.quantity * cf
        else:
            total_sold_retail += m.quantity
            total_sold_bulk += m.quantity / cf if cf else Decimal('0')

    # Remaining = current stock (from product)
    remaining_retail = product.retail_stock
    remaining_bulk = product.bulk_stock

    # Inventory value of remaining
    try:
        inventory_value = product.get_inventory_value()
    except Exception:
        inventory_value = remaining_bulk * product.cost_price if product.cost_price else Decimal('0')

    # Movements table: filtering and pagination
    movements_qs = product.stock_movements.filter(is_reversed=False).select_related(
        'created_by', 'to_location', 'from_location'
    ).order_by('-created_at')

    movement_type_filter = request.GET.get('type', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    search_ref = request.GET.get('search', '').strip()

    if movement_type_filter:
        movements_qs = movements_qs.filter(movement_type=movement_type_filter)
    if date_from:
        try:
            from datetime import datetime as dt
            movements_qs = movements_qs.filter(created_at__date__gte=dt.strptime(date_from, '%Y-%m-%d').date())
        except ValueError:
            pass
    if date_to:
        try:
            from datetime import datetime as dt
            movements_qs = movements_qs.filter(created_at__date__lte=dt.strptime(date_to, '%Y-%m-%d').date())
        except ValueError:
            pass
    if search_ref:
        movements_qs = movements_qs.filter(
            Q(reference_id__icontains=search_ref) | Q(reference_type__icontains=search_ref) | Q(notes__icontains=search_ref)
        )

    paginator = Paginator(movements_qs, 15)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'product': product,
        'total_received_retail': total_received_retail,
        'total_received_bulk': total_received_bulk,
        'total_sold_retail': total_sold_retail,
        'total_sold_bulk': total_sold_bulk,
        'remaining_retail': remaining_retail,
        'remaining_bulk': remaining_bulk,
        'inventory_value': inventory_value,
        'page_obj': page_obj,
        'movements': page_obj,
        'movement_type_filter': movement_type_filter,
        'date_from': date_from,
        'date_to': date_to,
        'search_ref': search_ref,
        'profile': profile,
    }
    return render(request, 'inventory/product_stock_details.html', context)


@login_required
def inventory_product_history(request, product_id):
    """Inventory transaction history for a product: quantities, cost per unit, total value after each transaction."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('inventory_management')

    product = get_object_or_404(Product, id=product_id, is_active=True)
    cf = product.conversion_factor or Decimal('1')
    movements_asc = list(
        product.stock_movements.filter(is_reversed=False)
        .select_related('created_by', 'to_location', 'from_location')
        .order_by('created_at')
    )

    # Replay movements to compute running stock and value after each transaction
    running_retail = Decimal('0')
    running_bulk = Decimal('0')
    running_value = Decimal('0')
    rows = []
    for m in movements_asc:
        if m.unit_type == 'box':
            qty_retail = m.quantity * cf
            qty_bulk = m.quantity
        else:
            qty_retail = m.quantity
            qty_bulk = m.quantity / cf if cf else Decimal('0')
        running_retail += qty_retail
        running_bulk += qty_bulk
        running_value += (m.total_cost or Decimal('0'))
        rows.append({
            'movement': m,
            'qty_retail': qty_retail,
            'qty_bulk': qty_bulk,
            'value_after': running_value,
            'stock_retail_after': running_retail,
            'stock_bulk_after': running_bulk,
        })
    rows.reverse()

    paginator = Paginator(rows, 20)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)

    context = {
        'product': product,
        'page_obj': page_obj,
        'profile': profile,
    }
    return render(request, 'inventory/inventory_product_history.html', context)


@login_required
def expiry_management(request):
    """Expiry date tracking and alerts (Stock Keeper, Manager)"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get batches expiring soon (within 30 days)
    from datetime import timedelta
    expiry_threshold = date.today() + timedelta(days=30)
    
    expiring_batches = StockBatch.objects.filter(
        expiry_date__lte=expiry_threshold,
        expiry_date__gte=date.today(),
        quantity__gt=0
    ).select_related('product').order_by('expiry_date')
    
    expired_batches = StockBatch.objects.filter(
        expiry_date__lt=date.today(),
        quantity__gt=0
    ).select_related('product').order_by('expiry_date')
    
    context = {
        'expiring_batches': expiring_batches,
        'expired_batches': expired_batches,
        'profile': profile,
    }
    return render(request, 'inventory/expiry_management.html', context)

def _build_product_latest_receipt():
    """Build {product_id: {date_received, time_received}} from GRN, direct movements, and pending direct."""
    product_latest = {}
    for grn_item in GRNItem.objects.select_related(
        'grn', 'purchase_order_item', 'purchase_order_item__product'
    ).order_by('-grn__received_date', '-grn__created_at'):
        pid = grn_item.purchase_order_item.product_id
        t = grn_item.grn.created_at
        if pid not in product_latest or (t and (not product_latest[pid].get('time_received') or t > product_latest[pid].get('time_received'))):
            product_latest[pid] = {'date_received': grn_item.grn.received_date, 'time_received': grn_item.grn.created_at}
    for mov in StockMovement.objects.filter(reference_type='DirectReceiving', is_reversed=False).select_related('product').order_by('-created_at'):
        pid = mov.product_id
        t = mov.created_at
        if pid not in product_latest or (t and (not product_latest[pid].get('time_received') or t > product_latest[pid].get('time_received'))):
            product_latest[pid] = {'date_received': mov.created_at.date() if mov.created_at else None, 'time_received': mov.created_at}
    for rec in PendingDirectReceipt.objects.filter(applied_at__isnull=True).select_related('product').order_by('-created_at'):
        pid = rec.product_id
        t = rec.created_at
        if pid not in product_latest or (t and (not product_latest[pid].get('time_received') or t > product_latest[pid].get('time_received'))):
            product_latest[pid] = {'date_received': rec.created_at.date() if rec.created_at else None, 'time_received': rec.created_at}
    return product_latest


@login_required
def receiving_management(request):
    """Received goods: all receipt line items (PO + direct) with PO number, receipt number. Filter by search, supplier, date. No set price/stock – prices from markup."""
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    receipt_lines = _build_receipt_lines()
    search = request.GET.get('search', '').strip()
    supplier_id = request.GET.get('supplier', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    if search:
        search_lower = search.lower()
        receipt_lines = [
            r for r in receipt_lines
            if (search_lower in (r['product'].name or '').lower()
                or search_lower in (r['product'].sku or '').lower()
                or search_lower in (r['receipt_number'] or '').lower()
                or search_lower in (r['po_number'] or '').lower())
        ]
    if supplier_id:
        try:
            sid = int(supplier_id)
            receipt_lines = [r for r in receipt_lines if r['product'].supplier_id == sid]
        except ValueError:
            pass
    if date_from:
        try:
            from datetime import datetime as dt
            d = dt.strptime(date_from, '%Y-%m-%d').date()
            receipt_lines = [r for r in receipt_lines if r['date_received'] and r['date_received'] >= d]
        except ValueError:
            pass
    if date_to:
        try:
            from datetime import datetime as dt
            d = dt.strptime(date_to, '%Y-%m-%d').date()
            receipt_lines = [r for r in receipt_lines if r['date_received'] and r['date_received'] <= d]
        except ValueError:
            pass
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    paginator = Paginator(receipt_lines, 25)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    seen_ids = set()
    total_inventory_value = Decimal('0')
    for r in receipt_lines:
        pid = r['product'].id
        if pid not in seen_ids:
            seen_ids.add(pid)
            total_inventory_value += (r['product'].bulk_stock or 0) * (r['product'].cost_price or 0)
    context = {
        'receipt_lines': page_obj,
        'page_obj': page_obj,
        'total_inventory_value': total_inventory_value,
        'suppliers': suppliers,
        'profile': profile,
        'search': search,
        'selected_supplier': supplier_id,
        'date_from': date_from,
        'date_to': date_to,
    }
    return render(request, 'inventory/receiving_management.html', context)

def _build_receipt_lines():
    """Build full list of receipt line items (PO + direct) for GRN page."""
    receipt_lines = []
    for grn_item in GRNItem.objects.select_related(
        'grn', 'grn__purchase_order', 'purchase_order_item', 'purchase_order_item__product'
    ).order_by('-grn__received_date', '-grn__created_at'):
        po = grn_item.grn.purchase_order
        poi = grn_item.purchase_order_item
        ordered_bulk = poi.quantity
        received_bulk = poi.product.convert_retail_to_bulk(grn_item.accepted_quantity) if hasattr(poi.product, 'convert_retail_to_bulk') else grn_item.accepted_quantity
        p = poi.product
        cf = getattr(p, 'conversion_factor', None) or Decimal('1')
        receipt_lines.append({
            'product': p,
            'po_number': po.order_number,
            'receipt_number': grn_item.grn.grn_number,
            'date_received': grn_item.grn.received_date,
            'time_received': grn_item.grn.created_at,
            'qty_ordered': ordered_bulk,
            'qty_received': received_bulk,
            'qty_received_base': received_bulk * cf,
            'attributes_display': _product_attributes_display(p),
            'source': 'PO',
            'pending_approval': False,
        })
    for mov in StockMovement.objects.filter(
        reference_type='DirectReceiving', is_reversed=False
    ).select_related('product').order_by('-created_at'):
        p = mov.product
        cf = getattr(p, 'conversion_factor', None) or Decimal('1')
        qty_bulk = mov.quantity if mov.unit_type == 'box' else (mov.quantity / cf if cf else mov.quantity)
        qty_base = mov.quantity if mov.unit_type == 'piece' else (mov.quantity * cf)
        receipt_lines.append({
            'product': p,
            'po_number': 'Direct',
            'receipt_number': mov.reference_id,
            'date_received': mov.created_at.date() if mov.created_at else None,
            'time_received': mov.created_at,
            'qty_ordered': None,
            'qty_received': qty_bulk,
            'qty_received_base': qty_base,
            'attributes_display': _product_attributes_display(p),
            'source': 'Direct',
            'pending_approval': False,
        })
    for rec in PendingDirectReceipt.objects.filter(
        applied_at__isnull=True
    ).select_related('product').order_by('-created_at'):
        p = rec.product
        cf = getattr(p, 'conversion_factor', None) or Decimal('1')
        receipt_lines.append({
            'product': p,
            'po_number': 'Direct',
            'receipt_number': rec.reference_id,
            'date_received': rec.created_at.date() if rec.created_at else None,
            'time_received': rec.created_at,
            'qty_ordered': None,
            'qty_received': rec.quantity,
            'qty_received_base': rec.quantity * cf,
            'attributes_display': _product_attributes_display(p),
            'source': 'Direct',
            'pending_approval': True,
        })
    receipt_lines.sort(key=lambda x: (x['date_received'] or date.min, x['time_received'] or timezone.now()), reverse=True)
    return receipt_lines


@login_required
def grn_list(request):
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    """List all GRNs and all receipt records (PO + direct) with filters and pagination."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # GRNs table: filter and paginate
    grns = GoodsReceivingNote.objects.select_related(
        'purchase_order', 'purchase_order__supplier', 'received_by'
    ).order_by('-received_date')
    search = request.GET.get('search', '')
    status_filter = request.GET.get('status', '')
    if search:
        grns = grns.filter(
            Q(grn_number__icontains=search) |
            Q(purchase_order__order_number__icontains=search) |
            Q(purchase_order__supplier__name__icontains=search)
        )
    if status_filter:
        grns = grns.filter(status=status_filter)
    grn_paginator = Paginator(grns, 20)
    grn_page = request.GET.get('grn_page', 1)
    grn_page_obj = grn_paginator.get_page(grn_page)
    
    # Receipt records: build, filter, paginate
    receipt_lines = _build_receipt_lines()
    receipt_search = request.GET.get('receipt_search', '').strip()
    receipt_source = request.GET.get('receipt_source', '')
    if receipt_search:
        receipt_search_lower = receipt_search.lower()
        receipt_lines = [
            r for r in receipt_lines
            if (receipt_search_lower in (r['product'].name or '').lower()
                or receipt_search_lower in (r['product'].sku or '').lower()
                or receipt_search_lower in (r['receipt_number'] or '').lower()
                or receipt_search_lower in (r['po_number'] or '').lower())
        ]
    if receipt_source == 'PO':
        receipt_lines = [r for r in receipt_lines if r['source'] == 'PO']
    elif receipt_source == 'Direct':
        receipt_lines = [r for r in receipt_lines if r['source'] == 'Direct']
    receipt_paginator = Paginator(receipt_lines, 25)
    receipt_page = request.GET.get('receipt_page', 1)
    receipt_page_obj = receipt_paginator.get_page(receipt_page)
    
    context = {
        'grns': grn_page_obj,
        'grn_page_obj': grn_page_obj,
        'receipt_lines': receipt_page_obj,
        'receipt_page_obj': receipt_page_obj,
        'profile': profile,
        'search': search,
        'status_filter': status_filter,
        'receipt_search': receipt_search,
        'receipt_source': receipt_source,
    }
    return render(request, 'inventory/grn_list.html', context)

@login_required
@transaction.atomic
def direct_stock_receiving(request):
    """Direct stock receiving - add stock to warehouse without PO (Stock Manager)"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    from django.conf import settings
    via_manager_module = getattr(request.resolver_match, 'url_name', None) == 'mm_direct_stock_receiving'
    simple_receive = via_manager_module and getattr(settings, 'MINI_SHOP_MODE', True)
    receive_url = 'mm_direct_stock_receiving' if via_manager_module else 'direct_stock_receiving'
    after_save_url = (
        'mm_direct_stock_receiving' if via_manager_module else 'receiving_management'
    )

    products = Product.objects.filter(is_active=True).select_related('category', 'supplier').order_by('name')
    
    if request.method == 'POST':
        product_id = request.POST.get('product_id')
        quantity_boxes = Decimal(str(request.POST.get('quantity_boxes', 0)))
        cost_price = Decimal(str(request.POST.get('cost_price', 0)))
        conversion_factor = Decimal(str(request.POST.get('conversion_factor', 1)))
        retail_unit = request.POST.get('retail_unit', '').strip()
        bulk_unit = request.POST.get('bulk_unit', '').strip()
        notes = request.POST.get('notes', '').strip()
        
        if not product_id or quantity_boxes <= 0:
            messages.error(request, 'Please select a product and enter quantity.')
            return redirect(receive_url)
        
        if cost_price <= 0:
            messages.error(request, 'Cost price must be greater than 0.')
            return redirect(receive_url)
        
        if conversion_factor <= 0:
            messages.error(request, 'Pieces per box must be greater than 0.')
            return redirect(receive_url)
        
        if not retail_unit:
            messages.error(request, 'Please select a retail unit.')
            return redirect(receive_url)
        
        if not bulk_unit:
            messages.error(request, 'Please select a bulk unit.')
            return redirect(receive_url)
        
        product = get_object_or_404(Product, id=product_id, is_active=True)
        ensure_default_locations()
        receiving_location = get_default_receiving_location()

        supplier_name = (request.POST.get('supplier_name') or '').strip()
        supplier = None
        if supplier_name:
            supplier = Supplier.objects.filter(name__iexact=supplier_name).first()
            if not supplier:
                supplier = Supplier.objects.create(name=supplier_name, is_active=True)
            if product.supplier_id != supplier.id:
                product.supplier = supplier
                product.save(update_fields=['supplier'])
        
        # Receipt number (required): use as reference_id for this direct receipt
        grn_number = f"DIRECT-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
        
        cost_includes_vat = request.POST.get('cost_includes_vat') in ('on', '1', 'yes')
        batch_number = (request.POST.get('batch_number') or '').strip()
        expiry_raw = (request.POST.get('expiry_date') or '').strip()
        expiry_date = None
        if expiry_raw:
            from datetime import datetime as dt
            try:
                expiry_date = dt.strptime(expiry_raw, '%Y-%m-%d').date()
            except ValueError:
                pass
        serial_numbers_raw = (request.POST.get('serial_numbers') or '').strip()

        PendingDirectReceipt.objects.create(
            reference_id=grn_number,
            product=product,
            supplier=supplier,
            quantity=quantity_boxes,
            cost_price=cost_price,
            conversion_factor=conversion_factor,
            cost_includes_vat=cost_includes_vat,
            to_location=receiving_location,
            received_by=request.user,
            notes=notes or f"Direct stock: {quantity_boxes} boxes @ GH₵{cost_price}/box, {conversion_factor} pieces/box",
            batch_number=batch_number,
            expiry_date=expiry_date,
        )
        DirectReceiptApproval.objects.get_or_create(
            reference_id=grn_number,
            defaults={'status': 'pending'}
        )
        if not simple_receive:
            try:
                product.attributes_json = build_and_validate_category_attributes(
                    product.category_id, request.POST
                )
                product.save(update_fields=['attributes_json'])
            except Exception as exc:
                messages.error(request, f'Category attributes: {exc}')
                return redirect(receive_url)
        
        AuditLog.objects.create(
            user=request.user,
            action_type='create',
            description=f'Direct stock receipt: {product.name} - {quantity_boxes} boxes, receipt {grn_number}',
            related_object_type='Product',
            related_object_id=product.id
        )

        if profile.is_manager:
            from inventory.services.receiving_service import approve_and_apply_direct_receipt
            approve_and_apply_direct_receipt(
                grn_number,
                request.user,
                expiry_date=expiry_date,
                batch_number=batch_number or None,
                serial_numbers_raw=serial_numbers_raw,
            )
            messages.success(request, f'Receipt {grn_number} recorded. Stock updated.')
        else:
            messages.success(request, f'Receipt {grn_number} recorded. Awaiting manager approval to update stock.')
        return redirect(after_save_url)
    
    root_categories = Category.objects.filter(parent__isnull=True, is_active=True).order_by('name')
    import json
    products_data = []
    for p in products:
        products_data.append({
            'id': p.id,
            'name': p.name,
            'sku': p.sku or '',
            'category_id': p.category_id,
            'cost_price': str(p.cost_price or 0),
            'conversion_factor': str(p.conversion_factor),
            'bulk_unit': p.bulk_unit or 'box',
            'retail_unit': p.retail_unit or 'piece',
            'base_unit_id': p.base_unit_id,
            'base_unit_name': p.get_base_unit_display(),
            'bulk_stock': str(p.bulk_stock or 0),
            'attributes_json': p.attributes_json or {},
            'supplier_id': p.supplier_id,
            'supplier_name': p.supplier.name if p.supplier else '',
            'barcode': p.barcode or '',
            'track_batch': p.track_batch,
            'track_expiry': p.track_expiry or p.has_expiry,
            'allow_serial': p.allow_serial,
        })
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    preselect_product = request.GET.get('product', '').strip()
    context = {
        'products': products,
        'products_json': json.dumps(products_data),
        'suppliers': suppliers,
        'profile': profile,
        'root_categories': root_categories,
        'simple_receive': simple_receive,
        'via_manager_module': via_manager_module,
        'preselect_product': preselect_product,
        'cancel_url': 'mm_inventory_management' if via_manager_module else 'receiving_management',
    }
    return render(request, 'inventory/direct_stock_receiving.html', context)


@login_required
def direct_received_list(request):
    """List all direct received stock (no purchase order) - pending and approved. Edit is for receipt details (pending only)."""
    from inventory.models import DirectReceiptApproval
    resp = redirect_direct_receipts_queue(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    search = (request.GET.get('search') or '').strip()

    # All not-yet-applied receipts (pending or rejected status) – show all; edit enabled for both
    pending_rows = PendingDirectReceipt.objects.filter(
        applied_at__isnull=True
    ).select_related('product', 'to_location', 'received_by').order_by('-created_at')
    if search:
        pending_rows = pending_rows.filter(
            Q(reference_id__icontains=search) |
            Q(product__name__icontains=search) |
            Q(notes__icontains=search)
        )
    pending_list = list(pending_rows[:500])
    pending_ref_ids = [r.reference_id for r in pending_list]
    pending_approvals = {a.reference_id: a for a in DirectReceiptApproval.objects.filter(reference_id__in=pending_ref_ids)}
    # Each row: (receipt, status) — 'pending' or 'rejected'; edit enabled for both
    pending_rows_with_status = [
        (r, 'rejected' if (pending_approvals.get(r.reference_id) and pending_approvals[r.reference_id].status == 'rejected') else 'pending')
        for r in pending_list
    ]

    # Approved: movements (already applied; edit disabled)
    direct_movements = StockMovement.objects.filter(
        reference_type='DirectReceiving',
        is_reversed=False
    ).select_related('product', 'to_location', 'created_by').order_by('-created_at')
    if search:
        direct_movements = direct_movements.filter(
            Q(reference_id__icontains=search) |
            Q(product__name__icontains=search) |
            Q(notes__icontains=search)
        )
    movements_list = list(direct_movements[:500])
    ref_ids = list({m.reference_id for m in movements_list})
    approvals = {a.reference_id: a for a in DirectReceiptApproval.objects.filter(reference_id__in=ref_ids)}
    movements_with_status = [(m, approvals.get(m.reference_id)) for m in movements_list]

    context = {
        'pending_rows_with_status': pending_rows_with_status,
        'movements_with_status': movements_with_status,
        'profile': profile,
        'search': search,
    }
    return render(request, 'inventory/direct_received_list.html', context)


@login_required
def edit_direct_received(request, receipt_id):
    """Edit a pending direct receipt line (quantity, cost, location, notes) to rectify mistakes. Only when status is pending."""
    from inventory.forms import EditDirectReceivedForm
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to edit receipt.")
        return redirect('direct_received_list')
    rec = get_object_or_404(PendingDirectReceipt, id=receipt_id)
    if rec.applied_at:
        messages.error(request, "This receipt has already been applied to inventory and cannot be edited.")
        return redirect('direct_received_list')
    approval = DirectReceiptApproval.objects.filter(reference_id=rec.reference_id).first()
    if approval and approval.status == 'approved':
        messages.error(request, "This receipt is approved and cannot be edited here.")
        return redirect('direct_received_list')
    if approval and approval.status == 'rejected':
        messages.error(request, "This receipt was rejected and cannot be edited.")
        return redirect('direct_received_list')
    if request.method == 'POST':
        form = EditDirectReceivedForm(request.POST, instance=rec)
        if form.is_valid():
            form.save()
            messages.success(request, f"Receipt line updated. Receipt #{rec.reference_id}.")
            return redirect('direct_received_list')
    else:
        form = EditDirectReceivedForm(instance=rec)
    return render(request, 'inventory/edit_direct_received.html', {
        'form': form,
        'receipt': rec,
        'profile': profile,
    })


@login_required
def create_grn(request, po_id):
    """Create Goods Receiving Note - Stock Manager and Manager (with location support)"""
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    purchase_order = get_object_or_404(PurchaseOrder, id=po_id)
    po_items = purchase_order.items.all().select_related('product')
    
    ensure_default_locations()
    warehouse_locations = get_storage_locations()
    
    if request.method == 'POST':
        # Process GRN creation
        grn_number = f"GRN-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
        receiving_location_id = request.POST.get('receiving_location')
        receiving_location = None
        cost_includes_vat = request.POST.get('cost_includes_vat') in ('on', '1', 'yes')

        if is_single_location_mode():
            receiving_location = get_default_receiving_location()
            if not receiving_location:
                messages.error(request, 'No default receiving location found. Please create a storage location in Inventory → Locations.')
                return redirect('create_grn', po_id=po_id)
        else:
            if not receiving_location_id:
                messages.error(request, 'Storage location is required (multi-location mode). Please select a receiving location.')
                return redirect('create_grn', po_id=po_id)
            receiving_location = get_object_or_404(Location, id=receiving_location_id)

        grn = GoodsReceivingNote.objects.create(
            grn_number=grn_number,
            purchase_order=purchase_order,
            received_date=date.today(),
            status='accepted',  # Mark as accepted when received
            received_by=request.user
        )
        
        # Check if PO is fully received (prevent further editing)
        if purchase_order.status == 'received':
            messages.error(request, 'This Purchase Order is fully received and cannot be edited.')
            return redirect('view_purchase_order', po_id=po_id)
        
        # Collect products that receive stock (for stock-limit warnings after save)
        products_updated = []
        # Process each item
        for item in po_items:
            received_qty_bulk = float(request.POST.get(f'received_qty_bulk_{item.id}', 0))
            accepted_qty_bulk = float(request.POST.get(f'accepted_qty_bulk_{item.id}', received_qty_bulk))
            rejected_qty_bulk = received_qty_bulk - accepted_qty_bulk
            
            # Calculate remaining needed
            ordered_bulk = item.quantity
            current_received_bulk = item.product.convert_retail_to_bulk(item.received_quantity) if hasattr(item.product, 'convert_retail_to_bulk') else item.received_quantity
            total_after_receiving = current_received_bulk + Decimal(str(accepted_qty_bulk))
            
            # Validate: don't allow receiving more than ordered
            if total_after_receiving > ordered_bulk:
                messages.warning(request, f'{item.product.name}: Cannot receive more than ordered ({ordered_bulk} boxes). Adjusting to remaining quantity.')
                accepted_qty_bulk = float(max(Decimal('0'), ordered_bulk - current_received_bulk))
                received_qty_bulk = accepted_qty_bulk
                rejected_qty_bulk = 0
            
            # Cost price override (if different from PO)
            cost_price_override = request.POST.get(f'cost_price_{item.id}', '').strip()
            if cost_price_override:
                cost_price = Decimal(cost_price_override)
            else:
                cost_price = item.unit_price
            
            # Pieces per box override
            pieces_override = request.POST.get(f'pieces_per_bulk_{item.id}', '').strip()
            cf = Decimal(pieces_override) if pieces_override else item.product.conversion_factor
            
            if received_qty_bulk > 0:
                # Convert bulk to retail using product conversion or override
                accepted_qty_retail = Decimal(str(accepted_qty_bulk)) * cf
                received_qty_retail = Decimal(str(received_qty_bulk)) * cf
                rejected_qty_retail = Decimal(str(rejected_qty_bulk)) * cf
                batch_number = (request.POST.get(f'batch_number_{item.id}') or '').strip() or None
                expiry_date = None
                expiry_raw = (request.POST.get(f'expiry_date_{item.id}') or '').strip()
                if expiry_raw:
                    try:
                        expiry_date = date.fromisoformat(expiry_raw)
                    except ValueError:
                        pass
                
                GRNItem.objects.create(
                    grn=grn,
                    purchase_order_item=item,
                    received_quantity=received_qty_retail,
                    accepted_quantity=accepted_qty_retail,
                    rejected_quantity=rejected_qty_retail,
                    quality_grade=request.POST.get(f'quality_{item.id}', ''),
                    pieces_per_bulk_override=Decimal(pieces_override) if pieces_override else None
                )
                
                # Update PO item
                item.received_quantity += accepted_qty_retail
                item.save()
                
                # Create purchase movement record and update product
                if receiving_location and accepted_qty_bulk > 0:
                    product = item.product
                    # Set/update cost price from override or PO unit price (cost per bulk)
                    if cost_price_override:
                        product.cost_price = cost_price
                        product.cost_price_set = True
                    elif not product.cost_price or product.cost_price == 0:
                        product.cost_price = cost_price
                        product.cost_price_set = True
                    # Apply markup from all price lists automatically (retail 50%, wholesale 40%, etc.)
                    from inventory.services.pricing_service import PricingService
                    PricingService.update_prices_from_cost(product)
                    # Use conversion rate: pieces per bulk (override or product default) for consistency
                    if pieces_override and product.conversion_factor != cf:
                        product.conversion_factor = cf
                    # Add to received goods: status "Received (Needs setup)" until stock keeper clicks Mark as Received
                    if product.product_status not in ['priced', 'shelved', 'received']:
                        product.product_status = 'received_setup'
                    product.save()
                    create_purchase_movement(
                        product=product,
                        quantity=Decimal(str(accepted_qty_bulk)),
                        unit_type='box',
                        to_location=receiving_location,
                        reference_type='GRN',
                        reference_id=grn_number,
                        created_by=request.user,
                        notes=f"Received {accepted_qty_bulk} boxes ({accepted_qty_retail} pieces) via GRN {grn_number} @ GH₵{cost_price}/box",
                        cost_price=cost_price,
                        cost_includes_vat=cost_includes_vat,
                        expiry_date=expiry_date,
                        batch_number=batch_number,
                    )
                    if cost_includes_vat:
                        from .utils_movements import compute_input_vat_and_base_cost
                        base_cost, _, _ = compute_input_vat_and_base_cost(product, cost_price, Decimal('1'))
                        product.cost_price = base_cost
                        product.save(update_fields=['cost_price'])
                    # Refresh cached stock so inventory/low-stock color updates instantly
                    product.current_stock = product.get_current_stock(unit_type='retail')
                    product.save(update_fields=['current_stock'])
                    products_updated.append(product)
        
        # Update PO status based on received quantities (in bulk units)
        all_fully_received = True
        any_received = False
        
        for item in po_items:
            # Calculate remaining needed (in bulk units)
            ordered_bulk = item.quantity
            received_bulk = item.product.convert_retail_to_bulk(item.received_quantity) if hasattr(item.product, 'convert_retail_to_bulk') else item.received_quantity
            
            if received_bulk < ordered_bulk:
                all_fully_received = False
            
            if received_bulk > 0:
                any_received = True
        
        # Update PO status
        if all_fully_received and any_received:
            purchase_order.status = 'received'
        elif any_received:
            purchase_order.status = 'partial'
        # If no items received, keep current status (should be 'ordered')
        
        purchase_order.save()

        _add_stock_limit_warnings(request, products_updated)
        messages.success(request, f'Receipt number {grn_number} recorded. PO status: {purchase_order.get_status_display()}. Items are "Received (Needs Pricing)" until pricing is completed.')
        if profile.is_manager:
            return redirect('manager_view_purchase_order', po_id=po_id)
        return redirect('receiving_management')
    
    # Check if PO is fully received (prevent editing)
    is_fully_received = purchase_order.status == 'received'
    
    # Calculate remaining quantities and display info for each item
    po_items_with_info = []
    for item in po_items:
        ordered_bulk = item.quantity
        # Calculate received quantity in bulk units
        received_bulk = item.product.convert_retail_to_bulk(item.received_quantity) if hasattr(item.product, 'convert_retail_to_bulk') else item.received_quantity
        remaining_bulk = max(Decimal('0'), ordered_bulk - received_bulk)
        
        retail_qty = item.product.convert_bulk_to_retail(item.quantity)
        
        # Get cost price information
        product = item.product
        po_cost_price = item.unit_price
        
        # Get current average and latest cost prices
        avg_cost = product.get_average_cost_price(unit_type='bulk')
        latest_cost = product.get_latest_cost_price(unit_type='bulk')
        
        # Calculate variance if product has existing batches
        variance = None
        is_significant = False
        if product.batches.filter(is_available=True).exists():
            variance, is_significant = product.get_cost_price_variance(po_cost_price, unit_type='bulk')
        
        po_items_with_info.append({
            'item': item,
            'retail_quantity': retail_qty,
            'ordered_bulk': ordered_bulk,
            'received_bulk': received_bulk,
            'remaining_bulk': remaining_bulk,
            'is_fully_received_item': remaining_bulk <= Decimal('0.01'),  # Allow small rounding differences
            'current_avg_cost': avg_cost,
            'current_latest_cost': latest_cost,
            'po_cost_price': po_cost_price,
            'variance': variance,
            'is_significant_variance': is_significant,
            'has_existing_batches': product.batches.filter(is_available=True).exists(),
        })
    
    suggested_receipt_number = f"GRN-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
    default_storage_location = get_default_receiving_location() if is_single_location_mode() else None
    context = {
        'purchase_order': purchase_order,
        'po_items': po_items,
        'po_items_with_info': po_items_with_info,
        'warehouse_locations': warehouse_locations,
        'is_single_location_mode': is_single_location_mode(),
        'default_storage_location': default_storage_location,
        'profile': profile,
        'is_fully_received': is_fully_received,
        'suggested_receipt_number': suggested_receipt_number,
    }
    return render(request, 'inventory/create_grn.html', context)

@login_required
def warehouse_management(request):
    """Warehouse Management"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    ensure_default_locations()
    warehouse_locations = get_storage_locations()
    
    # Get products with warehouse stock
    products = Product.objects.filter(is_active=True).select_related('category', 'supplier')
    
    # Calculate warehouse stock for each product (in boxes)
    warehouse_stock_data = []
    total_boxes = Decimal('0')
    total_value = Decimal('0')
    
    for product in products:
        warehouse_stock = product.get_warehouse_stock()
        boxes = warehouse_stock['boxes']
        if boxes > 0:
            value = boxes * product.cost_price if product.cost_price else Decimal('0')
            warehouse_stock_data.append({
                'product': product,
                'boxes': boxes,
                'pieces': warehouse_stock['pieces'],
                'value': value,
            })
            total_boxes += boxes
            total_value += value
    
    # Sort by boxes (descending)
    warehouse_stock_data.sort(key=lambda x: x['boxes'], reverse=True)
    
    context = {
        'warehouse_locations': warehouse_locations,
        'warehouse_stock_data': warehouse_stock_data,
        'total_boxes': total_boxes,
        'total_value': total_value,
        'profile': profile,
    }
    return render(request, 'inventory/warehouse_management.html', context)

def _po_remaining_description(po):
    """Return a short description of remaining to meet fully received."""
    items_remaining = 0
    for item in po.items.select_related('product').all():
        ordered_bulk = item.quantity
        if hasattr(item.product, 'convert_retail_to_bulk') and item.product.conversion_factor:
            received_bulk = item.product.convert_retail_to_bulk(item.received_quantity)
        else:
            received_bulk = item.received_quantity
        if received_bulk < ordered_bulk:
            items_remaining += 1
    if items_remaining == 0:
        return "Fully received"
    return f"{items_remaining} line(s) remaining to receive"


# Purchase Order views (stock keeper only; managers are redirected to manager module)
@login_required
def purchase_order_list(request):
    """List all purchase orders - redirect managers to manager module.
    First table: Pending (status ordered or partial) - ready for receiving; filter + pagination.
    Second table: Received (status partial or received) - with description and remaining; filter + pagination.
    """
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if profile.is_manager:
        return redirect('manager_purchase_order_list')
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')

    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    search = (request.GET.get('search') or '').strip()
    status_pending = request.GET.get('status_pending', '')
    supplier_pending = request.GET.get('supplier_pending', '')
    search_received = (request.GET.get('search_received') or '').strip()
    status_received = request.GET.get('status_received', '')
    supplier_received = request.GET.get('supplier_received', '')
    page_pending = request.GET.get('page_pending', 1)
    page_received = request.GET.get('page_received', 1)
    per_page = 15

    # First table: Orders with status ordered or partial (ready to receive / receive more)
    pending_qs = PurchaseOrder.objects.filter(
        status__in=['ordered', 'partial']
    ).select_related('supplier', 'created_by').order_by('-order_date')
    if search:
        pending_qs = pending_qs.filter(
            Q(order_number__icontains=search) | Q(supplier__name__icontains=search)
        )
    if status_pending:
        pending_qs = pending_qs.filter(status=status_pending)  # only 'ordered' in list
    if supplier_pending:
        pending_qs = pending_qs.filter(supplier_id=supplier_pending)
    pending_paginator = Paginator(pending_qs, per_page)
    pending_page = pending_paginator.get_page(page_pending)
    pending_pos = pending_page.object_list

    # Second table: Only fully received
    received_qs = PurchaseOrder.objects.filter(
        status='received'
    ).select_related('supplier', 'created_by').order_by('-order_date')
    if search_received:
        received_qs = received_qs.filter(
            Q(order_number__icontains=search_received) | Q(supplier__name__icontains=search_received)
        )
    if status_received:
        received_qs = received_qs.filter(status=status_received)
    if supplier_received:
        received_qs = received_qs.filter(supplier_id=supplier_received)
    received_paginator = Paginator(received_qs, per_page)
    received_page = received_paginator.get_page(page_received)
    received_pos = received_page.object_list
    received_with_remaining = [(po, _po_remaining_description(po)) for po in received_pos]

    can_edit = bool(profile.can_manage_inventory)

    return render(request, 'inventory/purchase_order_list.html', {
        'pending_pos': pending_pos,
        'pending_page': pending_page,
        'received_with_remaining': received_with_remaining,
        'received_page': received_page,
        'suppliers': suppliers,
        'profile': profile,
        'read_only': not can_edit,
        'can_edit': can_edit,
        'search': search,
        'status_pending': status_pending,
        'supplier_pending': supplier_pending,
        'search_received': search_received,
        'status_received': status_received,
        'supplier_received': supplier_received,
    })

def _next_po_order_number():
    """Generate next unique PO order number (e.g. PO-202602-0001)."""
    from django.db.models import Max
    from datetime import date
    prefix = f"PO-{date.today().strftime('%Y%m')}-"
    last = PurchaseOrder.objects.filter(order_number__startswith=prefix).aggregate(Max('order_number'))['order_number__max']
    if last:
        try:
            seq = int(last.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = 1
    else:
        seq = 1
    return f"{prefix}{seq:04d}"


def get_create_po_context(request):
    """Shared context for Create PO (used by inventory and manager modules). Returns (context_dict, po_created_or_None)."""
    profile = request.user.userprofile
    if not (profile.can_manage_inventory or profile.is_manager):
        return None, None  # caller should redirect
    if request.method == 'POST':
        form = PurchaseOrderForm(request.POST)
        if form.is_valid():
            po = form.save(commit=False)
            po.order_number = _next_po_order_number()
            po.created_by = request.user
            po.status = 'draft'
            po.save()
            messages.success(request, 'Purchase order created successfully! Add order items and mark as Ordered.')
            return {'form': form, 'profile': profile}, po
        return {'form': form, 'profile': profile}, None
    initial = {}
    supplier_id = request.GET.get('supplier')
    if supplier_id:
        initial['supplier'] = supplier_id
    form = PurchaseOrderForm(initial=initial)
    return {'form': form, 'profile': profile}, None


@login_required
def create_purchase_order(request):
    """Create new purchase order - redirect managers to manager module."""
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if profile.is_manager:
        return redirect('manager_create_purchase_order')
    context, po = get_create_po_context(request)
    if context is None:
        messages.error(request, "You don't have permission to create purchase orders.")
        return redirect('purchase_order_list')
    if po is not None:
        return redirect('view_purchase_order', po_id=po.id)
    return render(request, 'inventory/create_purchase_order.html', context)

@login_required
def view_purchase_order(request, po_id):
    """View purchase order details - redirect managers to manager module."""
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if profile.is_manager:
        return redirect('manager_view_purchase_order', po_id=po_id)
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    purchase_order = get_object_or_404(PurchaseOrder, id=po_id)
    po_items = purchase_order.items.all().select_related('product')
    
    # Check if user can edit
    can_edit = profile.can_manage_inventory or profile.is_manager
    
    return render(request, 'inventory/view_purchase_order.html', {
        'purchase_order': purchase_order,
        'po_items': po_items,
        'profile': profile,
        'can_edit': can_edit,
    })

@login_required
def edit_purchase_order(request, po_id):
    """Edit purchase order - redirect managers to manager module."""
    resp = redirect_po_disabled(request)
    if resp:
        return resp
    profile = request.user.userprofile
    if profile.is_manager:
        return redirect('manager_edit_purchase_order', po_id=po_id)
    if not profile.can_manage_inventory:
        messages.error(request, "You don't have permission to edit purchase orders.")
        return redirect('view_purchase_order', po_id=po_id)
    purchase_order = get_object_or_404(PurchaseOrder, id=po_id)
    
    if request.method == 'POST':
        form = PurchaseOrderForm(request.POST, instance=purchase_order)
        if form.is_valid():
            form.save()
            messages.success(request, 'Purchase order updated successfully!')
            return redirect('view_purchase_order', po_id=po_id)
    else:
        form = PurchaseOrderForm(instance=purchase_order)
    
    po_items = purchase_order.items.all().select_related('product')
    
    return render(request, 'inventory/edit_purchase_order.html', {
        'purchase_order': purchase_order,
        'po_items': po_items,
        'form': form,
        'profile': profile,
    })

@login_required
def received_products_list(request):
    """List all received products with action buttons"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Get products with 'received' or 'received_setup' status
    products = Product.objects.filter(
        product_status__in=['received_setup', 'received'],
        is_active=True
    ).select_related('category', 'supplier').order_by('-updated_at')
    
    # Search and filter
    search = request.GET.get('search', '')
    supplier_id = request.GET.get('supplier')
    
    if search:
        products = products.filter(
            Q(name__icontains=search) |
            Q(barcode__icontains=search) |
            Q(sku__icontains=search)
        )
    
    if supplier_id:
        products = products.filter(supplier_id=supplier_id)
    
    # Get suppliers for filter
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    
    # Calculate inventory value for each product
    products_with_value = []
    total_inventory_value = Decimal('0')
    for product in products:
        inventory_value = product.bulk_stock * product.cost_price
        total_inventory_value += inventory_value
        products_with_value.append({
            'product': product,
            'inventory_value': inventory_value,
            'attributes_display': _product_attributes_display(product),
        })

    paginator = Paginator(products_with_value, 25)
    page_obj = paginator.get_page(request.GET.get('page', 1))
    
    context = {
        'products_with_value': page_obj.object_list,
        'page_obj': page_obj,
        'total_inventory_value': total_inventory_value,
        'suppliers': suppliers,
        'profile': profile,
        'search': search,
        'selected_supplier': supplier_id,
    }
    return render(request, 'inventory/received_products_list.html', context)

@login_required
@transaction.atomic
def update_received_product(request, product_id):
    """Update received product: assign to shelves, set barcode, set expiry, change status"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('received_products_list')
    
    product = get_object_or_404(Product, id=product_id, is_active=True)
    
    # All active locations for "Assign to Location" (real data)
    locations = Location.objects.filter(is_active=True).order_by('name')
    
    if request.method == 'POST':
        approved_ref_ids = set(DirectReceiptApproval.objects.filter(status='approved').values_list('reference_id', flat=True))
        pending_receipts = PendingDirectReceipt.objects.filter(product=product, applied_at__isnull=True)
        direct_pending_not_approved = pending_receipts.exclude(reference_id__in=approved_ref_ids).exists()
        action = request.POST.get('action')
        if direct_pending_not_approved and action != 'mark_received':
            messages.error(request, 'This product has a direct receipt pending manager approval. Mark as received is available only after approval.')
            return redirect('update_received_product', product_id=product_id)
        
        if action == 'assign_to_shelf':
            location_id = request.POST.get('location_id')
            quantity_boxes = Decimal(str(request.POST.get('quantity_boxes', 0)))
            
            if not location_id or quantity_boxes <= 0:
                messages.error(request, 'Please select a location and enter quantity.')
                return redirect('update_received_product', product_id=product_id)
            
            location = get_object_or_404(Location, id=location_id)
            
            # Convert boxes to pieces
            quantity_pieces = quantity_boxes * product.conversion_factor
            
            # Check total stock in system (bulk)
            total_bulk = product.get_current_stock(unit_type='bulk')
            if total_bulk < quantity_boxes:
                messages.error(request, f'Insufficient stock. Available: {total_bulk} {product.bulk_unit}')
                return redirect('update_received_product', product_id=product_id)
            
            # Find a source location that actually has this product's stock (so the transfer has effect)
            from .utils_movements import create_transfer_movement
            source_location = None
            for loc in Location.objects.filter(is_active=True).order_by('name'):
                if loc.id == location.id:
                    continue
                stock_at_loc = product.get_current_stock(location=loc, unit_type='bulk')
                if stock_at_loc >= quantity_boxes:
                    source_location = loc
                    break
            if not source_location:
                messages.error(
                    request,
                    'No location has enough stock to transfer. Stock may be spread across locations; '
                    'move stock to one location first, or reduce the quantity.'
                )
                return redirect('update_received_product', product_id=product_id)
            
            create_transfer_movement(
                product=product,
                quantity=quantity_boxes,
                unit_type='box',
                from_location=source_location,
                to_location=location,
                created_by=request.user,
                notes=f"Assigned {quantity_boxes} {product.bulk_unit} ({quantity_pieces} {product.retail_unit}) to {location.name}"
            )
            
            messages.success(request, f'Successfully assigned {quantity_boxes} {product.bulk_unit} to {location.name}!')
            return redirect('update_received_product', product_id=product_id)
        
        elif action == 'set_expiry':
            expiry_date = request.POST.get('expiry_date')
            if expiry_date:
                from datetime import datetime
                product.has_expiry = True
                # Create or update stock batch with expiry
                batch_number = f"BATCH-{timezone.now().strftime('%Y%m%d')}"
                batch, created = StockBatch.objects.get_or_create(
                    product=product,
                    batch_number=batch_number,
                    defaults={
                        'expiry_date': expiry_date,
                        'quantity': product.retail_stock,
                        'purchase_price': product.cost_price,
                    }
                )
                if not created:
                    batch.expiry_date = expiry_date
                    batch.save()
                product.save()
                messages.success(request, f'Expiry date set to {expiry_date}')
        
        elif action == 'mark_received':
            from datetime import datetime as dt
            expiry_date = None
            expiry_raw = request.POST.get('expiry_date')
            if expiry_raw:
                try:
                    expiry_date = dt.strptime(expiry_raw, '%Y-%m-%d').date()
                except (ValueError, TypeError):
                    pass
            batch_number = (request.POST.get('batch_number') or '').strip() or None
            serial_numbers_raw = (request.POST.get('serial_numbers') or '').strip()
            product = Product.objects.select_for_update().get(pk=product.pk)
            approved_ref_ids = set(DirectReceiptApproval.objects.filter(status='approved').values_list('reference_id', flat=True))
            to_apply_refs = list(
                PendingDirectReceipt.objects.filter(
                    product=product, applied_at__isnull=True, reference_id__in=approved_ref_ids
                ).values_list('reference_id', flat=True).distinct()
            )
            if to_apply_refs:
                from inventory.services.receiving_service import apply_pending_direct_receipt
                for ref_id in to_apply_refs:
                    apply_pending_direct_receipt(
                        ref_id,
                        request.user,
                        expiry_date=expiry_date,
                        batch_number=batch_number,
                        serial_numbers_raw=serial_numbers_raw,
                    )
                _add_stock_limit_warnings(request, [product])
            product.product_status = 'received'
            product.save(update_fields=['product_status'])
            messages.success(request, 'Product status updated to Received.')
        
        return redirect('receiving_management')
    
    # Direct receipt: pending (applied_at null) can be either not approved or approved-not-yet-applied
    approved_ref_ids = set(DirectReceiptApproval.objects.filter(status='approved').values_list('reference_id', flat=True))
    pending_receipts = PendingDirectReceipt.objects.filter(product=product, applied_at__isnull=True).order_by('-created_at')
    direct_pending_not_approved = pending_receipts.exclude(reference_id__in=approved_ref_ids).exists()
    direct_approved = pending_receipts.filter(reference_id__in=approved_ref_ids).exists()
    first_pending_receipt = pending_receipts.first()

    # Price lists and prices from DB (markup % applied at product creation/receiving)
    from .models import PriceList, Price
    price_lists = list(PriceList.objects.all().order_by('name'))
    price_list_prices = []
    for pl in price_lists:
        prices = list(
            Price.objects.filter(product=product, price_list=pl, quantity_break__isnull=True)
            .select_related('unit').values_list('unit__name', 'price')
        )
        price_list_prices.append({'price_list': pl, 'prices': prices})
    expiry_display = None
    batches_list = list(StockBatch.objects.filter(product=product).order_by('-expiry_date')[:10])
    if product.has_expiry:
        if batches_list:
            parts = [f'{b.batch_number}: {b.expiry_date}' for b in batches_list if getattr(b, 'expiry_date', None)]
            expiry_display = '; '.join(parts) if parts else f'Shelf life: {product.shelf_life_days} days'
        else:
            expiry_display = f'Shelf life: {product.shelf_life_days} days' if product.shelf_life_days else 'Expiry enabled'
    batches_display = [{'batch_number': b.batch_number, 'expiry_date': getattr(b, 'expiry_date', None)} for b in batches_list]
    context = {
        'product': product,
        'locations': locations,
        'profile': profile,
        'price_lists': price_lists,
        'price_list_prices': price_list_prices,
        'direct_pending_not_approved': direct_pending_not_approved,
        'direct_approved': direct_approved,
        'product_attributes_display': _product_attributes_display(product),
        'expiry_display': expiry_display,
        'batches_display': batches_display,
        'first_pending_receipt': first_pending_receipt,
    }
    return render(request, 'inventory/update_received_product.html', context)
