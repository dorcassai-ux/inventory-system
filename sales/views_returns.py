"""
Returns Management Views
Complete return processing system with reason codes, authorization, and inventory updates
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.utils import timezone
from django.db.models import Q, Sum
from decimal import Decimal
from .models import (
    Sale, SaleItem, ReturnTransaction, ReturnTransactionItem, 
    Customer, ReasonCode, WasteInventory
)
from .utils import log_sales_audit, auto_detect_return_condition
from inventory.models import Product as InventoryProduct, StockAdjustment

@login_required
def return_start(request):
    """Start return process - search for sale by receipt/invoice/phone"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    sale = None
    search_query = request.GET.get('search', '')
    
    if search_query:
        # Search by invoice number, receipt number, or customer phone
        try:
            # Try invoice number first
            sale = Sale.objects.filter(
                Q(invoice_number__icontains=search_query) |
                Q(customer__phone__icontains=search_query) |
                Q(customer__name__icontains=search_query)
            ).select_related('customer').first()
            
            if not sale:
                messages.error(request, f'No sale found matching "{search_query}"')
        except Exception as e:
            messages.error(request, f'Error searching: {str(e)}')
    
    context = {
        'sale': sale,
        'search_query': search_query,
        'profile': profile,
    }
    return render(request, 'sales/returns/return_start.html', context)

@login_required
def return_select_items(request, sale_id):
    """Select items to return from original sale"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    sale = get_object_or_404(Sale, id=sale_id)
    sale_items = sale.items.all().select_related('product')
    
    # Get reason codes
    reason_codes = ReasonCode.objects.filter(is_active=True)
    
    # Check if return already exists
    existing_return = ReturnTransaction.objects.filter(sale=sale, status__in=['pending', 'approved']).first()
    
    # Calculate already returned quantities for each sale item
    # This helps validate that return quantity doesn't exceed original purchase
    already_returned = {}
    sale_items_with_remaining = []
    
    if sale:
        # Calculate total returned quantity for each sale item
        for sale_item in sale_items:
            returned_qty = ReturnTransactionItem.objects.filter(
                sale_item=sale_item,
                return_transaction__status__in=['processed', 'completed']
            ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
            already_returned[sale_item.id] = returned_qty
            remaining_qty = sale_item.quantity - returned_qty
            sale_items_with_remaining.append({
                'item': sale_item,
                'already_returned': returned_qty,
                'remaining': remaining_qty,
            })
    
    if request.method == 'POST':
        selected_items = request.POST.getlist('items')
        if not selected_items:
            messages.error(request, 'Please select at least one item to return.')
            return redirect('return_select_items', sale_id=sale_id)
        
        # Validate quantities before creating return transaction
        validation_errors = []
        for item_id in selected_items:
            try:
                sale_item = get_object_or_404(SaleItem, id=item_id, sale=sale)
                requested_quantity = Decimal(request.POST.get(f'quantity_{item_id}', '0'))
                
                # Check if quantity is valid
                if requested_quantity <= 0:
                    validation_errors.append(f"Invalid quantity for {sale_item.product.name}. Quantity must be greater than 0.")
                    continue
                
                # Check if quantity exceeds original purchase
                if requested_quantity > sale_item.quantity:
                    validation_errors.append(
                        f"Cannot return {requested_quantity} {sale_item.product.unit} of {sale_item.product.name}. "
                        f"Only {sale_item.quantity} {sale_item.product.unit} were originally purchased."
                    )
                    continue
                
                # Check if quantity exceeds remaining quantity (original - already returned)
                already_returned_qty = already_returned.get(sale_item.id, Decimal('0'))
                remaining_qty = sale_item.quantity - already_returned_qty
                
                if requested_quantity > remaining_qty:
                    validation_errors.append(
                        f"Cannot return {requested_quantity} {sale_item.product.unit} of {sale_item.product.name}. "
                        f"Only {remaining_qty} {sale_item.product.unit} remaining to return "
                        f"(Original: {sale_item.quantity}, Already returned: {already_returned_qty})."
                    )
                    continue
                    
            except (ValueError, TypeError) as e:
                validation_errors.append(f"Invalid quantity format for item {item_id}: {str(e)}")
                continue
        
        # If validation errors, return to form with errors
        if validation_errors:
            for error in validation_errors:
                messages.error(request, error)
            # Recalculate sale_items_with_remaining for display
            sale_items_with_remaining = []
            for sale_item in sale_items:
                returned_qty = already_returned.get(sale_item.id, Decimal('0'))
                remaining_qty = sale_item.quantity - returned_qty
                sale_items_with_remaining.append({
                    'item': sale_item,
                    'already_returned': returned_qty,
                    'remaining': remaining_qty,
                })
            context = {
                'sale': sale,
                'sale_items': sale_items,
                'sale_items_with_remaining': sale_items_with_remaining,
                'reason_codes': reason_codes,
                'existing_return': existing_return,
                'already_returned': already_returned,
                'profile': profile,
            }
            return render(request, 'sales/returns/return_select_items.html', context)
        
        # Create return transaction
        with transaction.atomic():
            return_trans = ReturnTransaction.objects.create(
                sale=sale,
                customer=sale.customer,
                return_type='partial' if len(selected_items) < sale_items.count() else 'full',
                primary_reason=request.POST.get('primary_reason', 'CUSTOMER_ERROR'),
                notes=request.POST.get('notes', ''),
                status='pending',
                processed_by=request.user
            )
            
            # Add reason codes
            reason_code_ids = request.POST.getlist('reason_codes')
            if reason_code_ids:
                return_trans.reason_codes.set(ReasonCode.objects.filter(id__in=reason_code_ids))
            
            # Create return items
            total_refund = Decimal('0')
            for item_id in selected_items:
                sale_item = get_object_or_404(SaleItem, id=item_id, sale=sale)
                quantity = Decimal(request.POST.get(f'quantity_{item_id}', sale_item.quantity))
                reason = request.POST.get(f'reason_{item_id}', 'CUSTOMER_ERROR')
                
                # Validate quantity again (safety check)
                if quantity <= 0:
                    continue
                    
                if quantity > sale_item.quantity:
                    quantity = sale_item.quantity
                
                # Check remaining quantity
                already_returned_qty = already_returned.get(sale_item.id, Decimal('0'))
                remaining_qty = sale_item.quantity - already_returned_qty
                if quantity > remaining_qty:
                    quantity = remaining_qty
                
                # Auto-detect condition if not provided
                condition_input = request.POST.get(f'condition_{item_id}', '')
                if condition_input:
                    condition = condition_input
                else:
                    # Auto-detect based on reason code and product
                    condition = auto_detect_return_condition(reason, sale_item.product)
                
                # Calculate refund amount (proportional to original price)
                # Use proportion of quantity to original quantity
                quantity_proportion = quantity / sale_item.quantity if sale_item.quantity > 0 else Decimal('1')
                refund_amount = (sale_item.unit_price * quantity) - (sale_item.discount * quantity_proportion)
                
                ReturnTransactionItem.objects.create(
                    return_transaction=return_trans,
                    sale_item=sale_item,
                    product=sale_item.product,  # Set product from sale_item
                    quantity=quantity,
                    refund_amount=refund_amount,
                    reason=reason,
                    condition=condition,
                    notes=request.POST.get(f'notes_{item_id}', '')
                )
                total_refund += refund_amount
            
            # Calculate totals
            return_trans.calculate_refund()
            
            # ALL RETURNS NOW REQUIRE MANAGER APPROVAL BEFORE PROCESSING
            # Sales personnel creates return request with status='pending'
            # Manager must approve before refund can be processed
            return_trans.requires_authorization = True
            return_trans.authorization_level = 'manager'
            return_trans.save()
            messages.info(request, f'Return request created. Awaiting manager approval. Amount: GH₵{return_trans.refund_amount}')
            return redirect('returns')
    
    context = {
        'sale': sale,
        'sale_items': sale_items,
        'sale_items_with_remaining': sale_items_with_remaining,
        'reason_codes': reason_codes,
        'existing_return': existing_return,
        'already_returned': already_returned,
        'profile': profile,
    }
    return render(request, 'sales/returns/return_select_items.html', context)

@login_required
def return_authorize(request, return_id):
    """Manager authorization for returns"""
    return_trans = get_object_or_404(ReturnTransaction, id=return_id)
    profile = request.user.userprofile
    
    if not profile.is_manager and not profile.is_admin:
        messages.error(request, "You don't have permission to authorize returns.")
        return redirect('dashboard')
    
    if return_trans.status != 'pending':
        messages.warning(request, 'This return has already been processed.')
        return redirect('return_process', return_id=return_id)
    
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'approve':
            return_trans.status = 'approved'
            return_trans.authorized_by = request.user
            return_trans.save()
            
            log_sales_audit(
                'return_approved',
                request.user,
                sale=return_trans.sale,
                description=f"Return {return_trans.return_number} approved by {request.user.username}. Amount: GH₵{return_trans.refund_amount}",
                request=request
            )
            
            messages.success(request, 'Return approved successfully!')
            return redirect('return_process', return_id=return_id)
        elif action == 'reject':
            return_trans.status = 'rejected'
            return_trans.authorized_by = request.user
            return_trans.notes += f"\n\nRejected by {request.user.username}: {request.POST.get('rejection_reason', '')}"
            return_trans.save()
            
            messages.warning(request, 'Return rejected.')
            return redirect('returns')
    
    context = {
        'return_trans': return_trans,
        'profile': profile,
    }
    return render(request, 'sales/returns/return_authorize.html', context)

@login_required
@transaction.atomic
def return_process(request, return_id):
    """Process return - choose refund method and complete"""
    return_trans = get_object_or_404(ReturnTransaction, id=return_id)
    profile = request.user.userprofile
    
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Check if return has been approved by manager
    if return_trans.status != 'approved':
        if return_trans.status == 'pending':
            messages.warning(request, 'This return request is pending manager approval. Please wait for approval before processing refund.')
            return redirect('returns')
        elif return_trans.status == 'rejected':
            messages.error(request, 'This return request has been rejected by the manager.')
            return redirect('returns')
        elif return_trans.status in ['processed', 'completed']:
            messages.warning(request, 'This return has already been processed.')
            return redirect('return_complete', return_id=return_id)
    
    if request.method == 'POST':
        refund_method = request.POST.get('refund_method', 'cash')
        restocking_fee = Decimal(request.POST.get('restocking_fee', 0) or 0)
        
        # Update return transaction
        return_trans.refund_method = refund_method
        return_trans.restocking_fee = restocking_fee
        return_trans.calculate_refund()
        return_trans.status = 'processed'
        return_trans.processed_by = request.user
        return_trans.processed_at = timezone.now()
        return_trans.save()
        
        # Update inventory based on item condition
        for item in return_trans.items.all():
            product = item.product
            if not product:
                continue
            
            # Refresh item to get updated is_restockable value
            item.refresh_from_db()
            
            if item.is_restockable and item.condition == 'new':
                # RESTOCKABLE: Add back to inventory
                previous_stock = product.current_stock
                product.current_stock += item.quantity
                product.save()
                
                # Create stock adjustment record
                StockAdjustment.objects.create(
                    product=product,
                    adjustment_type='add',
                    quantity=item.quantity,
                    previous_stock=previous_stock,
                    new_stock=product.current_stock,
                    reason=f"Return Restocked: {return_trans.return_number} - {item.reason}",
                    adjusted_by=request.user,
                    is_approved=True
                )
                
                # Update disposition
                item.disposition = 'restocked'
                item.save()
                
            else:
                # NON-RESTOCKABLE: Create waste inventory record
                # Determine waste category from condition
                waste_category_map = {
                    'expired': 'expired',
                    'damaged': 'damaged',
                    'defective': 'damaged',
                    'opened': 'opened_unsellable',
                }
                waste_category = waste_category_map.get(item.condition, 'other')
                
                # Get unit cost from sale item
                unit_cost = item.sale_item.unit_cost if hasattr(item.sale_item, 'unit_cost') else product.cost_price or Decimal('0')
                
                # Create waste inventory record
                waste = WasteInventory.objects.create(
                    return_item=item,
                    return_transaction=return_trans,
                    product=product,
                    quantity=item.quantity,
                    unit_cost=unit_cost,
                    category=waste_category,
                    reason=f"{item.reason} - {item.get_condition_display()}",
                    condition_notes=item.notes,
                    status='pending',
                    created_by=request.user
                )
                
                # Update disposition
                item.disposition = 'waste'
                item.save()
                
                # Create stock adjustment record (for tracking, but stock doesn't increase)
                StockAdjustment.objects.create(
                    product=product,
                    adjustment_type='waste',
                    quantity=item.quantity,
                    previous_stock=product.current_stock,
                    new_stock=product.current_stock,  # Stock remains same
                    reason=f"Return to Waste: {return_trans.return_number} - {item.reason} - {item.condition}",
                    adjusted_by=request.user,
                    is_approved=True
                )
        
        # Record cash refund in drawer if refund method is cash
        if refund_method == 'cash':
            from .views_cash_drawer import get_or_create_active_drawer, record_cash_refund
            drawer = get_or_create_active_drawer(return_trans.processed_by)
            if drawer:
                record_cash_refund(drawer, return_trans, return_trans.refund_amount)
        
        # Update customer account if store credit
        if refund_method == 'store_credit' and return_trans.customer:
            return_trans.customer.outstanding_balance -= return_trans.refund_amount
            if return_trans.customer.outstanding_balance < 0:
                return_trans.customer.outstanding_balance = Decimal('0')
            return_trans.customer.save()
        
        # Mark sale items as returned
        for item in return_trans.items.all():
            sale_item = item.sale_item
            # You might want to add a returned_quantity field to SaleItem
            # For now, we'll track it via ReturnTransactionItem
        
        # Log audit
        log_sales_audit(
            'return_processed',
            request.user,
            sale=return_trans.sale,
            description=f"Return {return_trans.return_number} processed. Refund: GH₵{return_trans.refund_amount} via {refund_method}",
            request=request
        )
        
        messages.success(request, f'Return processed successfully! Refund: GH₵{return_trans.refund_amount}')
        return redirect('return_complete', return_id=return_id)
    
    context = {
        'return_trans': return_trans,
        'profile': profile,
    }
    return render(request, 'sales/returns/return_process.html', context)

@login_required
def return_complete(request, return_id):
    """Return completion - show receipt and print options"""
    return_trans = get_object_or_404(ReturnTransaction, id=return_id)
    profile = request.user.userprofile
    from .permissions import user_can_view_return
    if not (profile.is_sales or profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    if not user_can_view_return(request.user, return_trans):
        messages.error(request, 'You do not have permission to view this return.')
        return redirect('dashboard')
    
    context = {
        'return_trans': return_trans,
        'return_items': return_trans.items.all().select_related('product', 'sale_item'),
        'profile': profile,
    }
    return render(request, 'sales/returns/return_complete.html', context)

@login_required
def returns_list(request):
    """List all returns (sales and manager can access). Manager sees Approve/Reject for pending."""
    profile = request.user.userprofile
    if not (profile.is_sales or profile.is_manager or profile.is_admin):
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    from datetime import datetime, timedelta, date
    
    # Date filtering
    date_filter = request.GET.get('date_filter', 'all')  # all, today, week, month, year, date, custom
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    actual_date = request.GET.get('actual_date', '')
    
    # Get all returns with date filtering
    returns = ReturnTransaction.objects.all().select_related('sale', 'customer', 'processed_by')
    
    # Apply date filter
    if date_filter == 'today':
        today = date.today()
        returns = returns.filter(created_at__date=today)
    elif date_filter == 'week':
        week_start = date.today() - timedelta(days=7)
        returns = returns.filter(created_at__date__gte=week_start)
    elif date_filter == 'month':
        month_start = date.today().replace(day=1)
        returns = returns.filter(created_at__date__gte=month_start)
    elif date_filter == 'year':
        year_start = date.today().replace(month=1, day=1)
        returns = returns.filter(created_at__date__gte=year_start)
    elif date_filter == 'date' and actual_date:
        try:
            actual_date_obj = datetime.strptime(actual_date, '%Y-%m-%d').date()
            returns = returns.filter(created_at__date=actual_date_obj)
        except ValueError:
            pass
    elif date_filter == 'custom' and date_from and date_to:
        try:
            date_from_obj = datetime.strptime(date_from, '%Y-%m-%d').date()
            date_to_obj = datetime.strptime(date_to, '%Y-%m-%d').date()
            returns = returns.filter(created_at__date__gte=date_from_obj, created_at__date__lte=date_to_obj)
        except ValueError:
            pass
    
    status_filter = request.GET.get('status', '')
    if status_filter:
        returns = returns.filter(status=status_filter)
    invoice_search = (request.GET.get('invoice_number', '') or request.GET.get('q', '')).strip()
    if invoice_search:
        returns = returns.filter(sale__invoice_number__icontains=invoice_search)
    returns = returns.order_by('-created_at')
    
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    paginator = Paginator(returns, 25)
    try:
        returns_page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        returns_page = paginator.page(1)
    
    context = {
        'returns': returns_page,
        'date_filter': date_filter,
        'date_from': date_from,
        'date_to': date_to,
        'actual_date': actual_date,
        'status_filter': status_filter,
        'invoice_search': invoice_search,
        'profile': profile,
    }
    if profile.is_manager or profile.is_admin:
        return render(request, 'core/manager/returns_list.html', context)
    return render(request, 'sales/returns/returns_list.html', context)
