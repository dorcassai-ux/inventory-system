# Smart POS admin and API views (categories, attributes, units, price lists, customer groups, locations, warehouses)
import functools
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Q, Sum
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods

from core.models import UserProfile
from inventory.models import (
    Category, Attribute, AttributeOption, CategoryAttributeMapping,
    Unit, Product, PriceList, Price, Location, StockLocation, Warehouse,
)
from inventory.forms import LocationForm, WarehouseForm
from inventory.services import SKUService, PricingService, BatchAllocationService
from sales.models import CustomerGroup

# ---------- API endpoints (JSON) ----------

@login_required
def api_subcategories_by_parent(request, parent_id):
    """Return subcategories for a parent category (JSON)."""
    Category.objects.filter(parent_id=parent_id)
    subs = list(Category.objects.filter(parent_id=parent_id).order_by('name').values('id', 'name', 'category_code'))
    return JsonResponse({'subcategories': subs})


@login_required
def api_attributes_by_category(request, category_id):
    """Return global attributes for a category (JSON). code_key matches product.attributes_json keys."""
    from inventory.attribute_utils import get_attributes_for_category, attribute_code_key

    attrs = []
    for a in get_attributes_for_category(category_id):
        item = {
            'id': a.id,
            'name': a.name,
            'type': a.type,
            'is_required': a.is_required,
            'code_key': attribute_code_key(a),
            'required': a.is_required,
        }
        if a.type == 'dropdown':
            item['options'] = list(
                AttributeOption.objects.filter(attribute_id=a.id)
                .order_by('value')
                .values('id', 'value', 'short_code')
            )
            for o in item['options']:
                o['code'] = o.get('short_code') or o.get('value') or ''
        attrs.append(item)
    return JsonResponse({'attributes': attrs})


@login_required
def api_attribute_options(request, attribute_id):
    """Return options for an attribute (JSON)."""
    opts = list(AttributeOption.objects.filter(attribute_id=attribute_id).order_by('value').values('id', 'value', 'short_code'))
    return JsonResponse({'options': opts})


@login_required
def api_sku_preview(request):
    """Preview SKU from request params (JSON)."""
    try:
        category_id = request.GET.get('category_id')
        if not category_id:
            return JsonResponse({'error': 'category_id required'}, status=400)
        attrs = {k.replace('attr_', ''): v for k, v in request.GET.items() if k.startswith('attr_')}
        sku = SKUService.preview_sku(int(category_id), attrs)
        return JsonResponse({'sku': sku or ''})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=400)


@login_required
def api_batch_allocation(request):
    """Batch allocation suggestion (JSON)."""
    try:
        product_id = request.GET.get('product_id')
        quantity = request.GET.get('quantity')
        if not product_id or not quantity:
            return JsonResponse({'error': 'product_id and quantity required'}, status=400)
        from inventory.models import Product
        product = get_object_or_404(Product, pk=int(product_id))
        allocations = BatchAllocationService.get_available_batches_fefo(product, float(quantity))
        result = [{'batch_id': b.pk, 'batch_number': b.batch_number, 'quantity': float(q)} for b, q in allocations]
        return JsonResponse({'allocations': result})
    except Exception as e:
        return JsonResponse({'error': str(e)}, status=400)


# ---------- Admin helpers ----------

def _admin_required(view_func):
    @functools.wraps(view_func)
    def wrapped(request, *args, **kwargs):
        profile = getattr(request.user, 'userprofile', None)
        if not profile or not getattr(profile, 'has_shop_backoffice', False):
            messages.error(request, 'Access denied.')
            return redirect('manager_module_home')
        return view_func(request, *args, **kwargs)
    return wrapped


# ---------- Admin: Categories ----------

@login_required
@_admin_required
def admin_category_list(request):
    search = (request.GET.get('search') or '').strip()
    qs = Category.objects.filter(parent__isnull=True).prefetch_related('children').order_by('name')
    if search:
        qs = qs.filter(
            Q(name__icontains=search) | Q(category_code__icontains=search) |
            Q(children__name__icontains=search) | Q(children__category_code__icontains=search)
        ).distinct()
    paginator = Paginator(qs, 50)
    page = request.GET.get('page', 1)
    categories = paginator.get_page(page)
    return render(request, 'inventory/smart_pos/category_list.html', {
        'categories': categories,
        'search': search,
    })


@login_required
@_admin_required
def admin_category_edit(request, category_id=None):
    instance = get_object_or_404(Category, pk=category_id) if category_id else None
    parent_category = None
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/category_form.html', {
                'category': instance,
                'parent_category': parent_category or (get_object_or_404(Category, pk=request.POST.get('parent')) if request.POST.get('parent') else None),
            })
        parent_pk = request.POST.get('parent')
        if parent_pk:
            parent_category = get_object_or_404(Category, pk=parent_pk)
        if instance:
            instance.name = name
            instance.description = request.POST.get('description', '') or ''
            instance.category_code = (request.POST.get('category_code') or '')[:20]
            instance.batch_tracking_enabled = request.POST.get('batch_tracking_enabled') == 'on'
            instance.sku_pattern = request.POST.get('sku_pattern', '') or ''
            instance.is_active = request.POST.get('is_active') == 'on'
            if parent_category:
                instance.parent = parent_category
            instance.save()
        else:
            Category.objects.create(
                name=name,
                description=request.POST.get('description', '') or '',
                parent=parent_category,
                category_code=(request.POST.get('category_code') or '')[:20],
                batch_tracking_enabled=request.POST.get('batch_tracking_enabled') == 'on',
                sku_pattern=request.POST.get('sku_pattern', '') or '',
                is_active=request.POST.get('is_active') == 'on',
            )
        messages.success(request, 'Category saved.')
        return redirect('mm_admin_category_list')
    if instance:
        parent_category = instance.parent
    else:
        parent_pk = request.GET.get('parent')
        if parent_pk:
            parent_category = get_object_or_404(Category, pk=parent_pk)
    return render(request, 'inventory/smart_pos/category_form.html', {
        'category': instance,
        'parent_category': parent_category,
    })


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_category_delete(request, category_id):
    cat = get_object_or_404(Category, pk=category_id)
    name = cat.name
    cat.delete()
    messages.success(request, f'Category "{name}" deleted.')
    return redirect('mm_admin_category_list')


# ---------- Admin: Attributes ----------

@login_required
@_admin_required
def admin_attributes_list(request):
    from inventory.models import Category as Cat
    selected_category_id = request.GET.get('category', '').strip()
    subcategory_id = request.GET.get('subcategory', '').strip()
    search = (request.GET.get('search') or '').strip()
    root_categories = Cat.objects.filter(parent__isnull=True).order_by('name')
    qs = Attribute.objects.select_related('category').order_by('category__name', 'display_order', 'name')
    if selected_category_id:
        qs = qs.filter(category_id=selected_category_id)
    if subcategory_id:
        qs = qs.filter(category_id=subcategory_id)
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(category__name__icontains=search))
    attributes = list(qs[:200])
    return render(request, 'inventory/smart_pos/attributes_list_standalone.html', {
        'attributes': attributes,
        'root_categories': root_categories,
        'selected_category_id': selected_category_id,
        'search': search,
    })


@login_required
@_admin_required
def admin_attribute_add_standalone(request):
    category_id = request.GET.get('category') or request.GET.get('subcategory')
    category = get_object_or_404(Category, pk=category_id) if category_id else None
    if not category:
        messages.error(request, 'Select a category first.')
        return redirect('mm_admin_attributes_list')
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/attribute_add_standalone.html', {'category': category, 'attribute': None})
        Attribute.objects.create(
            name=name,
            category=category,
            type=request.POST.get('type', 'text'),
            value_type=request.POST.get('value_type', 'mixed'),
            display_order=int(request.POST.get('display_order') or 0),
            is_required=request.POST.get('is_required') == 'on',
        )
        messages.success(request, 'Attribute created.')
        return redirect('mm_admin_attributes_list')
    return render(request, 'inventory/smart_pos/attribute_add_standalone.html', {'category': category, 'attribute': None})


@login_required
@_admin_required
def admin_attribute_edit_standalone(request, attribute_id):
    attribute = get_object_or_404(Attribute, pk=attribute_id)
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/attribute_edit_standalone.html', {'attribute': attribute})
        attribute.name = name
        attribute.type = request.POST.get('type', 'text')
        attribute.value_type = request.POST.get('value_type', 'mixed')
        attribute.display_order = int(request.POST.get('display_order') or 0)
        attribute.is_required = request.POST.get('is_required') == 'on'
        attribute.save()
        messages.success(request, 'Attribute saved.')
        return redirect('mm_admin_attributes_list')
    return render(request, 'inventory/smart_pos/attribute_edit_standalone.html', {'attribute': attribute})


@login_required
@_admin_required
def admin_category_attributes(request, category_id):
    category = get_object_or_404(Category, pk=category_id)
    attrs = Attribute.objects.filter(category=category).order_by('display_order', 'name')
    return render(request, 'inventory/smart_pos/attribute_list.html', {
        'category': category,
        'attributes': attrs,
    })


@login_required
@_admin_required
def admin_attribute_edit(request, category_id, attribute_id=None):
    category = get_object_or_404(Category, pk=category_id)
    instance = get_object_or_404(Attribute, pk=attribute_id) if attribute_id else None
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/attribute_form.html', {'category': category, 'attribute': instance})
        if instance:
            instance.name = name
            instance.type = request.POST.get('type', 'text')
            instance.value_type = request.POST.get('value_type', 'mixed')
            instance.display_order = int(request.POST.get('display_order') or 0)
            instance.is_required = request.POST.get('is_required') == 'on'
            instance.save()
        else:
            Attribute.objects.create(
                name=name,
                category=category,
                type=request.POST.get('type', 'text'),
                value_type=request.POST.get('value_type', 'mixed'),
                display_order=int(request.POST.get('display_order') or 0),
                is_required=request.POST.get('is_required') == 'on',
            )
        messages.success(request, 'Attribute saved.')
        return redirect('mm_admin_category_attributes', category_id=category.pk)
    return render(request, 'inventory/smart_pos/attribute_form.html', {'category': category, 'attribute': instance})


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_attribute_delete(request, category_id, attribute_id):
    attribute = get_object_or_404(Attribute, pk=attribute_id, category_id=category_id)
    name = attribute.name
    attribute.delete()
    messages.success(request, f'Attribute "{name}" deleted.')
    return redirect('mm_admin_category_attributes', category_id=category_id)


@login_required
@_admin_required
def admin_attribute_options_list(request, category_id, attribute_id):
    category = get_object_or_404(Category, pk=category_id)
    attribute = get_object_or_404(Attribute, pk=attribute_id, category=category)
    options = AttributeOption.objects.filter(attribute=attribute).order_by('value')
    return render(request, 'inventory/smart_pos/attribute_option_list.html', {
        'category': category,
        'attribute': attribute,
        'options': options,
    })


@login_required
@_admin_required
def admin_attribute_option_edit(request, category_id, attribute_id, option_id=None):
    category = get_object_or_404(Category, pk=category_id)
    attribute = get_object_or_404(Attribute, pk=attribute_id, category=category)
    instance = get_object_or_404(AttributeOption, pk=option_id, attribute=attribute) if option_id else None
    if request.method == 'POST':
        value = (request.POST.get('value') or '').strip()
        if not value:
            messages.error(request, 'Value is required.')
            return render(request, 'inventory/smart_pos/attribute_option_form.html', {
                'category': category, 'attribute': attribute, 'option': instance,
            })
        if instance:
            instance.value = value
            instance.short_code = (request.POST.get('short_code') or '')[:20]
            instance.save()
        else:
            AttributeOption.objects.create(
                attribute=attribute,
                value=value,
                short_code=(request.POST.get('short_code') or '')[:20],
            )
        messages.success(request, 'Option saved.')
        return redirect('mm_admin_attribute_options_list', category_id=category.pk, attribute_id=attribute.pk)
    return render(request, 'inventory/smart_pos/attribute_option_form.html', {
        'category': category,
        'attribute': attribute,
        'option': instance,
    })


# ---------- Admin: Units ----------

@login_required
@_admin_required
def admin_unit_list(request):
    search = (request.GET.get('search') or '').strip()
    qs = Unit.objects.select_related('base_unit').order_by('type', 'name')
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(type__icontains=search))
    paginator = Paginator(qs, 30)
    units = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'inventory/smart_pos/unit_list.html', {'units': units, 'search': search})


@login_required
@_admin_required
def admin_unit_edit(request, unit_id=None):
    instance = get_object_or_404(Unit, pk=unit_id) if unit_id else None
    base_units = Unit.objects.filter(type='base').order_by('name')
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/unit_form.html', {'unit': instance, 'base_units': base_units})
        utype = request.POST.get('type', 'base')
        conv = request.POST.get('conversion_factor')
        base_unit_id = request.POST.get('base_unit') or None
        if instance:
            instance.name = name
            instance.type = utype
            instance.conversion_factor = float(conv) if conv and utype == 'selling' else None
            instance.base_unit_id = int(base_unit_id) if base_unit_id else None
            instance.save()
        else:
            Unit.objects.create(
                name=name,
                type=utype,
                conversion_factor=float(conv) if conv and utype == 'selling' else None,
                base_unit_id=int(base_unit_id) if base_unit_id else None,
            )
        messages.success(request, 'Unit saved.')
        return redirect('mm_admin_unit_list')
    return render(request, 'inventory/smart_pos/unit_form.html', {'unit': instance, 'base_units': base_units})


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_unit_delete(request, unit_id):
    unit = get_object_or_404(Unit, pk=unit_id)
    name = unit.name
    unit.delete()
    messages.success(request, f'Unit "{name}" deleted.')
    return redirect('mm_admin_unit_list')


# ---------- Admin: Price lists ----------

@login_required
@_admin_required
def admin_price_list_list(request):
    search = (request.GET.get('search') or '').strip()
    qs = PriceList.objects.all().order_by('name')
    if search:
        qs = qs.filter(name__icontains=search)
    paginator = Paginator(qs, 30)
    price_lists = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'inventory/smart_pos/price_list_list.html', {'price_lists': price_lists, 'search': search})


@login_required
@_admin_required
def admin_price_list_edit(request, price_list_id=None):
    instance = get_object_or_404(PriceList, pk=price_list_id) if price_list_id else None
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/price_list_form.html', {'price_list': instance})
        markup = request.POST.get('markup_percent')
        min_qty = request.POST.get('min_quantity')
        min_qty = request.POST.get('min_quantity')
        if instance:
            instance.name = name
            instance.markup_percent = float(markup) if markup else None
            instance.min_quantity = int(min_qty) if min_qty else None
            instance.save()
        else:
            PriceList.objects.create(
                name=name,
                markup_percent=float(markup) if markup else None,
                min_quantity=int(min_qty) if min_qty else None,
            )
        messages.success(request, 'Price list saved.')
        return redirect('mm_admin_price_list_list')
    return render(request, 'inventory/smart_pos/price_list_form.html', {'price_list': instance})


@login_required
@_admin_required
def admin_price_list_view(request, price_list_id):
    price_list = get_object_or_404(PriceList, pk=price_list_id)
    return render(request, 'inventory/smart_pos/price_list_view.html', {'price_list': price_list})


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_price_list_delete(request, price_list_id):
    pl = get_object_or_404(PriceList, pk=price_list_id)
    name = pl.name
    pl.delete()
    messages.success(request, f'Price list "{name}" deleted.')
    return redirect('mm_admin_price_list_list')


# ---------- Admin: Customer groups ----------

@login_required
@_admin_required
def admin_customer_group_list(request):
    search = (request.GET.get('search') or '').strip()
    qs = CustomerGroup.objects.select_related('default_price_list').order_by('name')
    if search:
        qs = qs.filter(
            Q(name__icontains=search) |
            Q(default_price_list__name__icontains=search)
        )
    paginator = Paginator(qs, 30)
    groups = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'inventory/smart_pos/customer_group_list.html', {'groups': groups, 'search': search})


@login_required
@_admin_required
def admin_customer_group_edit(request, group_id=None):
    instance = get_object_or_404(CustomerGroup, pk=group_id) if group_id else None
    price_lists = PriceList.objects.order_by('name')
    if request.method == 'POST':
        name = (request.POST.get('name') or '').strip()
        if not name:
            messages.error(request, 'Name is required.')
            return render(request, 'inventory/smart_pos/customer_group_form.html', {'group': instance, 'price_lists': price_lists})
        pl_id = request.POST.get('default_price_list') or None
        if instance:
            instance.name = name
            instance.default_price_list_id = int(pl_id) if pl_id else None
            instance.save()
        else:
            CustomerGroup.objects.create(
                name=name,
                default_price_list_id=int(pl_id) if pl_id else None,
            )
        messages.success(request, 'Customer group saved.')
        return redirect('mm_admin_customer_group_list')
    return render(request, 'inventory/smart_pos/customer_group_form.html', {'group': instance, 'price_lists': price_lists})


@login_required
@_admin_required
def admin_customer_group_view(request, group_id):
    group = get_object_or_404(CustomerGroup, pk=group_id)
    return render(request, 'inventory/smart_pos/customer_group_view.html', {'group': group})


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_customer_group_delete(request, group_id):
    group = get_object_or_404(CustomerGroup, pk=group_id)
    name = group.name
    group.delete()
    messages.success(request, f'Customer group "{name}" deleted.')
    return redirect('mm_admin_customer_group_list')


# ---------- Admin: Locations and Warehouses ----------

@login_required
@_admin_required
def admin_location_list(request):
    warehouses = Warehouse.objects.order_by('name')
    qs = Location.objects.select_related('warehouse', 'parent_location', 'responsible_staff').order_by('name')
    search = (request.GET.get('search') or '').strip()
    location_type = (request.GET.get('type') or '').strip()
    warehouse_id = request.GET.get('warehouse', '').strip()
    if search:
        qs = qs.filter(Q(name__icontains=search) | Q(location_code__icontains=search) | Q(description__icontains=search))
    if location_type:
        qs = qs.filter(location_type=location_type)
    if warehouse_id:
        qs = qs.filter(warehouse_id=warehouse_id)
    paginator = Paginator(qs, 20)
    locations = paginator.get_page(request.GET.get('page', 1))
    return render(request, 'inventory/smart_pos/location_list.html', {
        'warehouses': warehouses,
        'locations': locations,
        'search': search,
        'location_type': location_type,
        'location_types': Location.LOCATION_TYPES,
        'warehouse_id': warehouse_id,
    })


@login_required
@_admin_required
@require_http_methods(['GET', 'POST'])
def admin_location_edit(request, location_id=None):
    instance = get_object_or_404(Location, pk=location_id) if location_id else None
    if request.method == 'POST':
        form = LocationForm(request.POST, instance=instance)
        if form.is_valid():
            loc = form.save()
            messages.success(request, f'Location "{loc.name}" saved.')
            return redirect('mm_admin_location_list')
    else:
        form = LocationForm(instance=instance)
    # Storage location (parent): all active locations from DB; exclude self when editing
    qs = Location.objects.filter(is_active=True).order_by('name')
    if instance:
        qs = qs.exclude(pk=instance.pk)
    form.fields['parent_location'].queryset = qs
    return render(request, 'inventory/smart_pos/location_form.html', {'form': form, 'location': instance})


@login_required
@_admin_required
def admin_location_view(request, location_id):
    location = get_object_or_404(Location, pk=location_id)
    stock_items = StockLocation.objects.filter(location=location).select_related('product', 'product__category')
    total_retail = stock_items.aggregate(t=Sum('quantity'))['t'] or 0
    total_bulk = stock_items.aggregate(t=Sum('quantity_bulk'))['t'] or 0
    return render(request, 'inventory/smart_pos/location_view.html', {
        'location': location,
        'stock_items': stock_items,
        'total_retail': total_retail,
        'total_bulk': total_bulk,
    })


@login_required
@_admin_required
def admin_location_history(request, location_id):
    """
    Movement history for a single location (source of truth: StockMovement).
    Shows all movements IN/OUT for this location, including transfers, sales, purchases, adjustments, etc.
    """
    location = get_object_or_404(Location, pk=location_id)
    search = (request.GET.get('search') or '').strip()
    movement_type = (request.GET.get('movement_type') or '').strip()
    status = (request.GET.get('status') or '').strip()  # active | reversed | all

    qs = StockMovement.objects.filter(
        Q(from_location=location) | Q(to_location=location)
    ).select_related('product', 'created_by', 'from_location', 'to_location', 'batch').order_by('-created_at')

    if search:
        qs = qs.filter(
            Q(product__name__icontains=search) |
            Q(product__sku__icontains=search) |
            Q(movement_id__icontains=search) |
            Q(reference_id__icontains=search)
        )
    if movement_type:
        qs = qs.filter(movement_type=movement_type)
    if status == 'active':
        qs = qs.filter(is_reversed=False)
    elif status == 'reversed':
        qs = qs.filter(is_reversed=True)

    paginator = Paginator(qs, 50)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    return render(request, 'inventory/smart_pos/location_history.html', {
        'location': location,
        'page_obj': page_obj,
        'movements': page_obj,
        'search': search,
        'movement_type': movement_type,
        'status': status,
        'movement_types': StockMovement.MOVEMENT_TYPES,
    })


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_location_delete(request, location_id):
    from inventory.models import StockMovement, BreakBulkTransfer
    location = get_object_or_404(Location, pk=location_id)
    if StockMovement.objects.filter(from_location=location).exists() or StockMovement.objects.filter(to_location=location).exists():
        messages.error(request, f'Cannot delete "{location.name}": it is used in stock movements.')
        return redirect('mm_admin_location_list')
    if BreakBulkTransfer.objects.filter(from_location=location).exists() or BreakBulkTransfer.objects.filter(to_location=location).exists():
        messages.error(request, f'Cannot delete "{location.name}": it is used in break-bulk transfers.')
        return redirect('mm_admin_location_list')
    name = location.name
    location.delete()
    messages.success(request, f'Location "{name}" deleted.')
    return redirect('mm_admin_location_list')


# ---------- Admin: Warehouses ----------

@login_required
@_admin_required
@require_http_methods(['GET', 'POST'])
def admin_warehouse_edit(request, warehouse_id=None):
    instance = get_object_or_404(Warehouse, pk=warehouse_id) if warehouse_id else None
    if request.method == 'POST':
        form = WarehouseForm(request.POST, instance=instance)
        if form.is_valid():
            wh = form.save()
            messages.success(request, f'Warehouse "{wh.name}" saved.')
            return redirect('mm_admin_location_list')
        return render(request, 'inventory/smart_pos/warehouse_form.html', {'form': form, 'warehouse': instance})
    form = WarehouseForm(instance=instance)
    return render(request, 'inventory/smart_pos/warehouse_form.html', {'form': form, 'warehouse': instance})


@login_required
@_admin_required
def admin_warehouse_view(request, warehouse_id):
    warehouse = get_object_or_404(Warehouse, pk=warehouse_id)
    child_locations = Location.objects.filter(warehouse=warehouse).select_related('parent_location').order_by('location_type', 'name')
    return render(request, 'inventory/smart_pos/warehouse_view.html', {
        'warehouse': warehouse,
        'child_locations': child_locations,
    })


@login_required
@_admin_required
@require_http_methods(['POST'])
def admin_warehouse_delete(request, warehouse_id):
    warehouse = get_object_or_404(Warehouse, pk=warehouse_id)
    if Location.objects.filter(warehouse=warehouse).exists():
        messages.error(request, f'Cannot delete "{warehouse.name}": it has shelves/locations. Remove or reassign them first.')
        return redirect('mm_admin_location_list')
    name = warehouse.name
    warehouse.delete()
    messages.success(request, f'Warehouse "{name}" deleted.')
    return redirect('mm_admin_location_list')
