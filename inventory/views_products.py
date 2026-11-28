"""Product Management Views - CRUD Operations"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Q, F, Sum, Count, TextField
from django.db.models.functions import Cast
from django.core.paginator import Paginator
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from django.db import transaction
from decimal import Decimal

from .models import Product, Category, Supplier, StockAdjustment
from .forms import ProductForm
from core.models import AuditLog
from inventory.services import SKUService
from .attribute_utils import (
    attribute_code_key,
    get_attributes_for_category,
    filter_attribute_choices_for_category,
    parse_custom_attributes_from_post,
    normalize_custom_attributes_json,
    build_and_validate_category_attributes,
)


@login_required
def product_list(request):
    """List all products - View only for stock managers, full access for managers"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Stock managers: view only (for reordering purposes)
    is_view_only = profile.is_stock_keeper and not (profile.can_manage_inventory or profile.is_manager)
    
    products = Product.objects.select_related('category', 'supplier')
    
    # Advanced filtering
    search = request.GET.get('search', '')
    category_id = request.GET.get('category')
    supplier_id = request.GET.get('supplier')
    stock_range = request.GET.get('stock_range')
    price_min = request.GET.get('price_min')
    price_max = request.GET.get('price_max')
    subcategory_id = request.GET.get('subcategory')
    attribute_name = request.GET.get('attribute_name', '').strip()
    attribute_value = request.GET.get('attribute_value', '').strip()
    show_inactive = request.GET.get('show_inactive') == '1'
    show_archived = request.GET.get('show_archived') == '1'  # Where to find archived products

    # Apply filters (use icontains / LIKE %...% for text searches; custom attrs JSON as text)
    if search:
        products = products.annotate(
            _custom_search_blob=Cast('custom_attributes_json', TextField())
        ).filter(
            Q(name__icontains=search) |
            Q(sku__icontains=search) |
            Q(barcode__icontains=search) |
            Q(description__icontains=search) |
            Q(_custom_search_blob__icontains=search)
        )

    if category_id:
        if subcategory_id:
            products = products.filter(category_id=subcategory_id)
        else:
            products = products.filter(
                Q(category_id=category_id) | Q(category__parent_id=category_id)
            )

    if supplier_id:
        products = products.filter(supplier_id=supplier_id)
    
    if stock_range:
        if stock_range == '0':
            products = products.filter(current_stock=0)
        elif stock_range == '1-10':
            products = products.filter(current_stock__gte=1, current_stock__lte=10)
        elif stock_range == '11-50':
            products = products.filter(current_stock__gte=11, current_stock__lte=50)
        elif stock_range == '51+':
            products = products.filter(current_stock__gte=51)
        elif stock_range == 'low':
            products = products.filter(current_stock__lte=F('min_stock_level'))
    
    if price_min:
        products = products.filter(retail_price__gte=price_min)
    
    if price_max:
        products = products.filter(retail_price__lte=price_max)

    # Global attribute filter: attribute_name holds storage code_key (e.g. brand_code)
    if attribute_name and attribute_value:
        filter_category_id = subcategory_id or category_id
        if filter_category_id:
            try:
                fc_id = int(filter_category_id)
            except (TypeError, ValueError):
                fc_id = None
            if fc_id:
                valid_codes = {attribute_code_key(a) for a in get_attributes_for_category(fc_id)}
                if attribute_name in valid_codes:
                    lookup = f'attributes_json__{attribute_name}__icontains'
                    products = products.filter(**{lookup: attribute_value})

    if show_archived:
        products = products.filter(is_active=False)
    elif not show_inactive:
        products = products.filter(is_active=True)
    
    # Ordering
    order_by = request.GET.get('order_by', 'name')
    if order_by in ['name', 'category', 'current_stock', 'retail_price', 'created_at']:
        products = products.order_by(order_by)
    
    categories = Category.objects.filter(is_active=True).order_by('name')
    suppliers = Supplier.objects.filter(is_active=True).order_by('name')
    
    # Paginate products (per-page stock/price computed below)
    paginator = Paginator(products, 25)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    products_list = list(page_obj.object_list)
    product_ids = [p.id for p in products_list]

    # Price list prices per product (for "Price list" column - from markup set at product creation)
    from .models import Location, PriceList, Price
    price_lists = list(PriceList.objects.all().order_by('name')[:15])
    prices_qs = Price.objects.filter(
        product_id__in=product_ids,
        quantity_break__isnull=True
    ).select_related('price_list', 'unit')
    product_prices = {}  # (product_id, price_list_id) -> price
    for pr in prices_qs:
        key = (pr.product_id, pr.price_list_id)
        if key not in product_prices:
            product_prices[key] = pr.price

    # Total stock from all active locations (with fallback to global if no location-specific movements)
    all_locations = list(Location.objects.filter(is_active=True).order_by('name'))
    products_with_stock = []
    for product in products_list:
        total_stock_base = sum(
            product.get_current_stock(location=loc, unit_type='retail') for loc in all_locations
        )
        if total_stock_base == 0:
            global_retail = product.get_current_stock(location=None, unit_type='retail')
            if global_retail != 0:
                total_stock_base = global_retail
        cf = product.conversion_factor or Decimal('1')
        total_stock_bulk = (total_stock_base / cf).quantize(Decimal('0.01')) if cf else Decimal('0')
        price_list_prices = [
            (pl.name, product_prices.get((product.id, pl.id)))
            for pl in price_lists
        ]
        products_with_stock.append({
            'product': product,
            'total_stock_base': total_stock_base,
            'total_stock_bulk': total_stock_bulk,
            'price_list_prices': price_list_prices,
        })

    # Subcategories and attributes filter (attributes based on selected category/subcategory)
    subcategories = []
    if category_id:
        subcategories = list(Category.objects.filter(parent_id=category_id, is_active=True).order_by('name'))

    filter_category_id = subcategory_id or category_id
    filter_attributes = []
    if filter_category_id:
        try:
            filter_attributes = filter_attribute_choices_for_category(int(filter_category_id))
        except (TypeError, ValueError):
            filter_attributes = []

    context = {
        'products_with_stock': products_with_stock,
        'page_obj': page_obj,
        'products_count': paginator.count,
        'categories': categories,
        'subcategories': subcategories,
        'suppliers': suppliers,
        'search': search,
        'selected_category': category_id,
        'selected_subcategory': request.GET.get('subcategory'),
        'selected_supplier': supplier_id,
        'stock_range': stock_range,
        'price_min': price_min,
        'price_max': price_max,
        'attribute_name': attribute_name,
        'attribute_value': attribute_value,
        'filter_attributes': filter_attributes,
        'show_inactive': show_inactive,
        'show_archived': show_archived,
        'order_by': order_by,
        'profile': profile,
        'is_view_only': is_view_only,
        'price_lists': price_lists,
        'product_prices': product_prices,
    }
    return render(request, 'inventory/products/product_list.html', context)


@login_required
def product_create(request):
    """Create a new product. Admin and Inventory Manager only; no stock or movement created."""
    profile = request.user.userprofile
    # Only admin or users with inventory management (or manager) can create/edit products; cashier/sales cannot
    if not (profile.is_admin or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to create products. Only Admin and Inventory Manager can create or modify products.")
        return redirect('product_list')
    
    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            product = form.save(commit=False)
            # Product upload: no stock data — quantity is always 0; stock is added only via Stock Receiving
            product.current_stock = 0
            try:
                product.attributes_json = build_and_validate_category_attributes(product.category_id, request.POST)
            except Exception as exc:
                messages.error(request, f'Category attributes: {exc}')
                from .models import PriceList
                context = {
                    'form': form,
                    'categories': Category.objects.filter(is_active=True).order_by('name'),
                    'root_categories': Category.objects.filter(parent__isnull=True, is_active=True).order_by('name'),
                    'price_lists': PriceList.objects.all().order_by('name'),
                    'tax_rates': [],
                    'profile': profile,
                    'initial_category': request.GET.get('category', '').strip(),
                    'initial_subcategory': request.GET.get('subcategory', '').strip(),
                    'product_custom_attributes': parse_custom_attributes_from_post(request),
                }
                return render(request, 'inventory/products/product_create.html', context)
            product.custom_attributes_json = parse_custom_attributes_from_post(request)
            # Sync track_expiry with has_expiry for display
            if getattr(product, 'has_expiry', False):
                product.track_expiry = True
            product.save()

            # Price list table: update markup % from editable inputs (min quantity column removed from form)
            from .models import PriceList
            for pl in PriceList.objects.all():
                markup_raw = (request.POST.get(f'pl_{pl.id}_markup') or '').strip()
                pl.markup_percent = None
                if markup_raw:
                    try:
                        pl.markup_percent = Decimal(markup_raw)
                    except Exception:
                        pass
                pl.save(update_fields=['markup_percent'])

            # Generate and save SKU at product creation only (not during stock receiving)
            try:
                SKUService.set_product_sku(product)
            except Exception:
                pass  # keep existing or leave blank on error

            # Check for duplicates
            duplicate_products = Product.objects.filter(
                Q(name__iexact=product.name) |
                (Q(barcode__isnull=False) & Q(barcode=product.barcode))
            ).exclude(id=product.id)
            
            if duplicate_products.exists():
                messages.warning(request, f'Warning: Similar products found. Please review: {", ".join([p.name for p in duplicate_products[:3]])}')
            
            # Log action
            AuditLog.objects.create(
                user=request.user,
                action_type='create',
                related_object_type='Product',
                related_object_id=product.id,
                description=f'Created product: {product.name}',
                ip_address=request.META.get('REMOTE_ADDR', ''),
                user_agent=request.META.get('HTTP_USER_AGENT', '')
            )
            
            messages.success(request, f'Product "{product.name}" created successfully!')
            return redirect('product_detail', product_id=product.id)
    else:
        form = ProductForm()
    
    from .models import PriceList
    root_categories = Category.objects.filter(parent__isnull=True, is_active=True).order_by('name')
    price_lists = PriceList.objects.all().order_by('name')
    initial_category = request.GET.get('category', '').strip()
    initial_subcategory = request.GET.get('subcategory', '').strip()
    context = {
        'form': form,
        'categories': Category.objects.filter(is_active=True).order_by('name'),
        'root_categories': root_categories,
        'price_lists': price_lists,
        'tax_rates': [],
        'profile': profile,
        'initial_category': initial_category,
        'initial_subcategory': initial_subcategory,
        'product_custom_attributes': [],
    }
    return render(request, 'inventory/products/product_create.html', context)


@login_required
def product_detail(request, product_id):
    """View product details - View only for stock managers"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to view products.")
        return redirect('dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    
    # Stock managers: view only (for reordering purposes)
    is_view_only = profile.is_stock_keeper and not (profile.can_manage_inventory or profile.is_manager)
    
    # Get recent stock adjustments (only for managers)
    recent_adjustments = []
    if not is_view_only:
        recent_adjustments = StockAdjustment.objects.filter(
            product=product
        ).select_related('adjusted_by', 'approved_by').order_by('-created_at')[:10]
    
    # Calculate margin (pricing optional at creation)
    cost = (product.cost_price or 0)
    retail = (product.retail_price or 0)
    if cost and cost > 0 and retail is not None:
        margin_percentage = ((retail - cost) / cost) * 100
    else:
        margin_percentage = 0
    
    # Total stock from all active locations (with fallback to global)
    from .models import Location
    all_locations = list(Location.objects.filter(is_active=True).order_by('name'))
    total_stock_base = sum(
        product.get_current_stock(location=loc, unit_type='retail') for loc in all_locations
    )
    if total_stock_base == 0:
        global_retail = product.get_current_stock(location=None, unit_type='retail')
        if global_retail != 0:
            total_stock_base = global_retail
    cf = product.conversion_factor or Decimal('1')
    total_stock_bulk = (total_stock_base / cf).quantize(Decimal('0.01')) if cf else Decimal('0')
    
    from .models import PriceList
    price_lists = PriceList.objects.all().order_by('name')
    category_attrs = (
        get_attributes_for_category(product.category_id) if product.category_id else []
    )
    product_attributes_display = [
        (attr.name, (product.attributes_json or {}).get(attribute_code_key(attr), '—'))
        for attr in category_attrs
    ]
    product_custom_attributes_display = normalize_custom_attributes_json(
        product.custom_attributes_json
    )
    context = {
        'product': product,
        'recent_adjustments': recent_adjustments,
        'margin_percentage': margin_percentage,
        'profile': profile,
        'is_view_only': is_view_only,
        'total_stock_base': total_stock_base,
        'total_stock_bulk': total_stock_bulk,
        'price_lists': price_lists,
        'product_attributes_display': product_attributes_display,
        'product_custom_attributes_display': product_custom_attributes_display,
    }
    return render(request, 'inventory/products/product_detail.html', context)


@login_required
def product_edit(request, product_id):
    """Edit an existing product. All controls editable; no disabling."""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to edit products. Only Admin and Inventory Manager can modify products.")
        return redirect('product_detail', product_id=product_id)
    
    product = get_object_or_404(Product, id=product_id)
    
    if request.method == 'POST':
        # Preserve SKU and barcode (readonly in UI, not in POST)
        data = request.POST.copy()
        if 'sku' not in data or not data.get('sku'):
            data['sku'] = product.sku or ''
        if 'barcode' not in data or not data.get('barcode'):
            data['barcode'] = product.barcode or ''
        form = ProductForm(data, instance=product)
        if form.is_valid():
            old_values = {f: getattr(product, f, None) for f in form.cleaned_data}
            form.save()
            try:
                product.attributes_json = build_and_validate_category_attributes(product.category_id, request.POST)
            except Exception as exc:
                messages.error(request, f'Category attributes: {exc}')
                return redirect('product_edit', product_id=product.id)
            product.custom_attributes_json = parse_custom_attributes_from_post(request)
            product.save(update_fields=['attributes_json', 'custom_attributes_json'])
            # Price list table: update markup % from editable inputs (min quantity column removed from form)
            from .models import PriceList
            for pl in PriceList.objects.all():
                markup_raw = (request.POST.get(f'pl_{pl.id}_markup') or '').strip()
                pl.markup_percent = None
                if markup_raw:
                    try:
                        pl.markup_percent = Decimal(markup_raw)
                    except Exception:
                        pass
                pl.save(update_fields=['markup_percent'])
            duplicate_products = Product.objects.filter(
                Q(name__iexact=product.name) |
                (Q(barcode__isnull=False) & Q(barcode=product.barcode))
            ).exclude(id=product.id)
            if duplicate_products.exists():
                messages.warning(request, f'Warning: Similar products found. Please review: {", ".join([p.name for p in duplicate_products[:3]])}')
            changes = []
            for field, old_value in old_values.items():
                new_value = getattr(product, field, None)
                if old_value != new_value:
                    changes.append(f'{field}: {old_value} → {new_value}')
            AuditLog.objects.create(
                user=request.user,
                action_type='update',
                related_object_type='Product',
                related_object_id=product.id,
                description=f'Updated product: {product.name}. Changes: {"; ".join(changes)}',
                ip_address=request.META.get('REMOTE_ADDR', ''),
                user_agent=request.META.get('HTTP_USER_AGENT', '')
            )
            messages.success(request, f'Product "{product.name}" updated successfully!')
            return redirect('product_detail', product_id=product.id)
    else:
        form = ProductForm(instance=product)
    
    # SKU and barcode readonly on edit for data integrity
    form.fields['sku'].disabled = True
    form.fields['barcode'].disabled = True
    from .models import PriceList
    price_lists = PriceList.objects.all().order_by('name')
    root_categories = Category.objects.filter(parent__isnull=True, is_active=True).order_by('name')
    category_attrs = (
        get_attributes_for_category(product.category_id) if product.category_id else []
    )
    category_attrs_with_values = [
        (attr, attribute_code_key(attr), (product.attributes_json or {}).get(attribute_code_key(attr), ''))
        for attr in category_attrs
    ]
    product_custom_attributes = normalize_custom_attributes_json(product.custom_attributes_json)
    # Product has subcategory when its category is a child (has parent)
    has_subcategory = product.category_id and getattr(product.category, 'parent_id', None) is not None
    parent_category = product.category.parent if has_subcategory else None
    # Category dropdown shows only roots; selected = root (parent if subcategory, else category itself)
    selected_root_id = parent_category.id if parent_category else (product.category_id if product.category_id else None)
    # Subcategories for initial load when product is under a subcategory
    subcategories_for_edit = list(
        Category.objects.filter(parent=parent_category, is_active=True).order_by('name').values('id', 'name')
    ) if parent_category else []
    context = {
        'form': form,
        'product': product,
        'product_retail_stock': product.get_current_stock(unit_type='retail'),
        'categories': Category.objects.filter(is_active=True).order_by('name'),
        'root_categories': root_categories,
        'profile': profile,
        'price_lists': price_lists,
        'tax_rates': [],
        'category_attrs_with_values': category_attrs_with_values,
        'product_custom_attributes': product_custom_attributes,
        'has_subcategory': has_subcategory,
        'parent_category': parent_category,
        'selected_root_id': selected_root_id,
        'subcategories_for_edit': subcategories_for_edit,
    }
    return render(request, 'inventory/products/product_edit.html', context)


@login_required
@require_http_methods(["POST"])
def product_delete(request, product_id):
    """Archive (soft delete) a product. Admin and Inventory Manager only."""
    profile = request.user.userprofile
    if not (profile.is_admin or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to delete products.")
        return redirect('dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    product_name = product.name
    
    # Soft delete - set is_active to False
    product.is_active = False
    product.save()
    
    # Log action
    AuditLog.objects.create(
        user=request.user,
        action_type='delete',
        related_object_type='Product',
        related_object_id=product.id,
        description=f'Archived product: {product_name}',
        ip_address=request.META.get('REMOTE_ADDR', ''),
        user_agent=request.META.get('HTTP_USER_AGENT', '')
    )
    
    messages.success(request, f'Product "{product_name}" has been archived.')
    return redirect('product_list')


@login_required
@require_http_methods(["POST"])
def product_restore(request, product_id):
    """Restore an archived product"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to restore products.")
        return redirect('dashboard')
    
    product = get_object_or_404(Product, id=product_id)
    product_name = product.name
    
    product.is_active = True
    product.save()
    
    # Log action
    AuditLog.objects.create(
        user=request.user,
        action_type='update',
        related_object_type='Product',
        related_object_id=product.id,
        description=f'Restored product: {product_name}',
        ip_address=request.META.get('REMOTE_ADDR', ''),
        user_agent=request.META.get('HTTP_USER_AGENT', '')
    )
    
    messages.success(request, f'Product "{product_name}" has been restored.')
    return redirect('product_detail', product_id=product.id)


@login_required
def product_duplicate_check(request):
    """Check for duplicate products via AJAX"""
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        barcode = request.POST.get('barcode', '').strip()
        product_id = request.POST.get('product_id')  # For edit scenarios
        
        duplicates = Product.objects.none()
        
        if name:
            duplicates = Product.objects.filter(name__iexact=name)
        
        if barcode:
            barcode_dups = Product.objects.filter(barcode=barcode)
            duplicates = duplicates | barcode_dups
        
        if product_id:
            duplicates = duplicates.exclude(id=product_id)
        
        if duplicates.exists():
            dup_list = [{'id': p.id, 'name': p.name, 'barcode': p.barcode or ''} for p in duplicates[:5]]
            return JsonResponse({'has_duplicates': True, 'duplicates': dup_list})
        else:
            return JsonResponse({'has_duplicates': False})
    
    return JsonResponse({'error': 'Invalid request'}, status=400)
