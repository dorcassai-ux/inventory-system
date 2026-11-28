from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db.models import Sum, Count, F, Q
from django.http import JsonResponse
from django.utils import timezone
from datetime import date
from .models import Location, StockLocation, Product, StockMovement
from .forms import LocationForm

@login_required
def location_list(request):
    """List all locations with pagination and filters"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    location_type = request.GET.get('type', '')
    search = request.GET.get('search', '')
    
    locations = Location.objects.all().order_by('location_type', 'name')
    
    if location_type:
        locations = locations.filter(location_type=location_type)
    
    if search:
        locations = locations.filter(
            Q(name__icontains=search) |
            Q(location_code__icontains=search) |
            Q(description__icontains=search)
        )
    
    paginator = Paginator(locations, 15)
    page_number = request.GET.get('page', 1)
    page_obj = paginator.get_page(page_number)
    
    context = {
        'locations': page_obj,
        'page_obj': page_obj,
        'location_type': location_type,
        'search': search,
        'profile': profile,
        'can_edit': profile.is_manager or profile.is_admin,
    }
    return render(request, 'inventory/locations/location_list.html', context)


@login_required
def location_create(request):
    """Create a new location"""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "Only managers can create locations.")
        return redirect('location_list')
    
    if request.method == 'POST':
        form = LocationForm(request.POST)
        if form.is_valid():
            location = form.save()
            messages.success(request, f'Location "{location.name}" created successfully!')
            return redirect('location_list')
    else:
        form = LocationForm()
    form.fields['parent_location'].queryset = Location.objects.filter(is_active=True).order_by('name')
    form.fields['parent_location'].label = 'Storage location (optional)'
    form.fields['parent_location'].required = False
    context = {
        'form': form,
        'profile': profile,
    }
    return render(request, 'inventory/locations/location_form.html', context)


@login_required
def location_edit(request, location_id):
    """Edit a location"""
    profile = request.user.userprofile
    if not (profile.is_manager or profile.is_admin):
        messages.error(request, "Only managers can edit locations.")
        return redirect('location_list')
    
    location = get_object_or_404(Location, id=location_id)
    
    if request.method == 'POST':
        form = LocationForm(request.POST, instance=location)
        if form.is_valid():
            location = form.save()
            messages.success(request, f'Location "{location.name}" updated successfully!')
            return redirect('location_list')
    else:
        form = LocationForm(instance=location)
    form.fields['parent_location'].queryset = Location.objects.filter(is_active=True).exclude(pk=location.pk).order_by('name')
    form.fields['parent_location'].label = 'Storage location (optional)'
    form.fields['parent_location'].required = False
    # Get stock at this location
    stock_items = StockLocation.objects.filter(location=location).select_related('product')
    
    context = {
        'form': form,
        'location': location,
        'stock_items': stock_items,
        'profile': profile,
    }
    return render(request, 'inventory/locations/location_form.html', context)


@login_required
def location_detail(request, location_id):
    """View location details with stock"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    location = get_object_or_404(Location, id=location_id)
    
    # Get stock at this location
    stock_items_qs = StockLocation.objects.filter(location=location).select_related('product', 'product__category')
    stock_items = list(stock_items_qs)
    for item in stock_items:
        cf = item.product.conversion_factor or 0
        if cf and cf > 0:
            item.location_value = (item.quantity * item.product.cost_price) / cf
        else:
            item.location_value = 0
    
    # Calculate totals
    total_items = len(stock_items)
    total_quantity_retail = stock_items_qs.aggregate(total=Sum('quantity'))['total'] or 0
    total_quantity_bulk = stock_items_qs.aggregate(total=Sum('quantity_bulk'))['total'] or 0
    total_value = sum(item.location_value for item in stock_items)
    
    context = {
        'location': location,
        'stock_items': stock_items,
        'total_items': total_items,
        'total_quantity_retail': total_quantity_retail,
        'total_quantity_bulk': total_quantity_bulk,
        'total_value': total_value,
        'profile': profile,
        'can_edit': profile.is_manager or profile.is_admin,
    }
    return render(request, 'inventory/locations/location_detail.html', context)


@login_required
def location_history(request, location_id):
    """Movement history for a single location (StockMovement is source of truth)."""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    location = get_object_or_404(Location, id=location_id)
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

    # Per-product stock snapshot at this location (source of truth: movements via get_current_stock)
    # We iterate only products that have ever moved IN or OUT of this location.
    product_ids = list(
        StockMovement.objects.filter(Q(from_location=location) | Q(to_location=location))
        .values_list('product_id', flat=True)
        .distinct()
    )
    snapshot_products = Product.objects.filter(id__in=product_ids, is_active=True).select_related('category').order_by('name')[:500]
    stock_snapshot = []
    for p in snapshot_products:
        base_qty = p.get_current_stock(location=location, unit_type='retail')
        bulk_qty = p.get_current_stock(location=location, unit_type='bulk')
        # Status: OUT if both are 0; LOW if below min thresholds; else OK
        min_base = p.min_stock_level if p.min_stock_level is not None else p.min_shelf_pieces
        min_bulk = p.min_warehouse_boxes
        is_out = (base_qty <= 0 and bulk_qty <= 0)
        is_low = False
        if not is_out:
            base_low = (min_base is not None and base_qty < min_base)
            bulk_low = (min_bulk is not None and bulk_qty < min_bulk)
            is_low = base_low or bulk_low
        status_label = 'out' if is_out else ('low' if is_low else 'ok')
        stock_snapshot.append({
            'product': p,
            'base_qty': base_qty,
            'bulk_qty': bulk_qty,
            'min_base': min_base,
            'min_bulk': min_bulk,
            'status': status_label,
        })
    # Show OUT first, then LOW, then OK
    order_rank = {'out': 0, 'low': 1, 'ok': 2}
    stock_snapshot.sort(key=lambda x: (order_rank.get(x['status'], 9), x['product'].name.lower()))
    
    context = {
        'location': location,
        'page_obj': page_obj,
        'movements': page_obj,
        'stock_snapshot': stock_snapshot,
        'search': search,
        'movement_type': movement_type,
        'status': status,
        'movement_types': StockMovement.MOVEMENT_TYPES,
        'profile': profile,
        'can_edit': profile.is_manager or profile.is_admin,
    }
    return render(request, 'inventory/locations/location_history.html', context)
