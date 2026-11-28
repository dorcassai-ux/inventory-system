from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.http import JsonResponse
from django.views.decorators.http import require_http_methods
from django.utils import timezone
from datetime import date
from .models import BreakBulkTransfer, Location, Product
from .forms import BreakBulkTransferForm
from .utils_movements import create_transfer_movement

@login_required
def break_bulk_list(request):
    """List all break-bulk transfers"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    status_filter = request.GET.get('status', '')
    search = request.GET.get('search', '')
    
    transfers = BreakBulkTransfer.objects.all().select_related(
        'product', 'from_location', 'to_location', 'requested_by', 'completed_by'
    ).order_by('-requested_at')
    
    if status_filter:
        transfers = transfers.filter(status=status_filter)
    
    if search:
        transfers = transfers.filter(
            Q(transfer_number__icontains=search) |
            Q(product__name__icontains=search) |
            Q(notes__icontains=search)
        )
    
    paginator = Paginator(transfers, 25)
    page_obj = paginator.get_page(request.GET.get('page', 1))

    context = {
        'transfers': page_obj.object_list,
        'page_obj': page_obj,
        'status_filter': status_filter,
        'search': search,
        'profile': profile,
    }
    return render(request, 'inventory/break_bulk/break_bulk_list.html', context)


@login_required
def break_bulk_create(request):
    """Create a new break-bulk transfer request"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to create break-bulk transfers.")
        return redirect('break_bulk_list')
    
    # Get product_id from query string if provided
    product_id = request.GET.get('product_id')
    initial_data = {}
    if product_id:
        try:
            product = Product.objects.get(id=product_id, is_active=True)
            initial_data['product'] = product
        except Product.DoesNotExist:
            messages.error(request, 'Product not found.')
            return redirect('break_bulk_list')
    
    if request.method == 'POST':
        form = BreakBulkTransferForm(request.POST)
        if form.is_valid():
            transfer = form.save(commit=False)
            transfer.transfer_number = f"BB-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
            transfer.requested_by = request.user
            transfer.status = 'pending'
            transfer.save()
            
            messages.success(request, f'Break-bulk transfer {transfer.transfer_number} created!')
            return redirect('break_bulk_list')
    else:
        form = BreakBulkTransferForm(initial=initial_data)
    
    context = {
        'form': form,
        'profile': profile,
    }
    return render(request, 'inventory/break_bulk/break_bulk_form.html', context)


@login_required
def break_bulk_detail(request, transfer_id):
    """View break-bulk transfer details"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('break_bulk_list')
    
    transfer = get_object_or_404(BreakBulkTransfer, id=transfer_id)
    
    # Movement-based stock at from_location (base and bulk)
    available_retail = transfer.product.get_current_stock(
        location=transfer.from_location, unit_type='retail'
    )
    available_bulk = transfer.product.get_current_stock(
        location=transfer.from_location, unit_type='bulk'
    )

    context = {
        'transfer': transfer,
        'available_retail': available_retail,
        'available_bulk': available_bulk,
        'profile': profile,
        'can_complete': profile.is_stock_keeper or profile.can_manage_inventory,
    }
    return render(request, 'inventory/break_bulk/break_bulk_detail.html', context)


@login_required
@require_http_methods(["POST"])
@transaction.atomic
def break_bulk_complete(request, transfer_id):
    """Complete a break-bulk transfer"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory):
        messages.error(request, "You don't have permission to complete transfers.")
        return redirect('break_bulk_list')
    
    transfer = get_object_or_404(BreakBulkTransfer.objects.select_for_update(), id=transfer_id)
    
    if transfer.status != 'pending':
        messages.error(request, "This transfer is not pending.")
        return redirect('break_bulk_detail', transfer_id=transfer.id)
    
    # Lock product row so stock validation and movement creation happen atomically.
    product = Product.objects.select_for_update().get(pk=transfer.product_id)

    # Validate stock at from_location in the transfer unit
    transfer_unit = getattr(transfer, 'transfer_unit', 'bulk')
    if transfer_unit == 'base':
        available = product.get_current_stock(
            location=transfer.from_location,
            unit_type='retail'
        )
        required = transfer.quantity_retail
        unit_label = transfer.product.retail_unit or 'pieces'
    else:
        available = product.get_current_stock(
            location=transfer.from_location,
            unit_type='bulk'
        )
        required = transfer.quantity_bulk
        unit_label = transfer.product.bulk_unit or 'boxes'

    if available < required:
        messages.error(
            request,
            f"Insufficient stock at {transfer.from_location.name}. Available: {available} {unit_label}, required: {required}"
        )
        return redirect('break_bulk_detail', transfer_id=transfer.id)

    # Single transfer movement in the chosen unit (base → pieces, bulk → boxes)
    if transfer_unit == 'base':
        create_transfer_movement(
            product=product,
            quantity=transfer.quantity_retail,
            unit_type='piece',
            from_location=transfer.from_location,
            to_location=transfer.to_location,
            reference_type='BreakBulk',
            reference_id=transfer.transfer_number,
            created_by=request.user,
            notes=f"Break-bulk transfer {transfer.transfer_number}: {transfer.quantity_retail} {unit_label}"
        )
    else:
        create_transfer_movement(
            product=product,
            quantity=transfer.quantity_bulk,
            unit_type='box',
            from_location=transfer.from_location,
            to_location=transfer.to_location,
            reference_type='BreakBulk',
            reference_id=transfer.transfer_number,
            created_by=request.user,
            notes=f"Break-bulk transfer {transfer.transfer_number}: {transfer.quantity_bulk} {unit_label}"
        )
    
    # Update transfer status
    transfer.status = 'completed'
    transfer.completed_by = request.user
    transfer.completed_at = timezone.now()
    transfer.save()
    
    messages.success(request, f'Break-bulk transfer {transfer.transfer_number} completed successfully!')
    return redirect('break_bulk_detail', transfer_id=transfer.id)


@login_required
@require_http_methods(["POST"])
def break_bulk_cancel(request, transfer_id):
    """Cancel a break-bulk transfer"""
    profile = request.user.userprofile
    if not (profile.is_stock_keeper or profile.can_manage_inventory or profile.is_manager):
        messages.error(request, "You don't have permission to cancel transfers.")
        return redirect('break_bulk_list')
    
    transfer = get_object_or_404(BreakBulkTransfer, id=transfer_id)
    
    if transfer.status == 'completed':
        messages.error(request, "Cannot cancel a completed transfer.")
        return redirect('break_bulk_detail', transfer_id=transfer.id)
    
    transfer.status = 'cancelled'
    transfer.save()
    
    messages.success(request, f'Break-bulk transfer {transfer.transfer_number} cancelled.')
    return redirect('break_bulk_list')


@login_required
def api_product_conversion(request, product_id):
    """Return product conversion data for break-bulk form (base/bulk units)."""
    product = get_object_or_404(Product, id=product_id)
    cf = getattr(product, 'conversion_factor', None)
    return JsonResponse({
        'conversion_factor': float(cf) if cf is not None and cf > 0 else None,
        'retail_unit': getattr(product, 'retail_unit', None) or 'pieces',
        'bulk_unit': getattr(product, 'bulk_unit', None) or 'boxes',
    })
