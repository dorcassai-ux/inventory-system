"""
Ghana POS System Views
Real-time database integration, draft management, returns, and manager overrides
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from .permissions import pos_operator_required, can_operate_pos, check_credit_limit
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Sum
from django.core.paginator import Paginator
from django.utils import timezone
from datetime import timedelta
from decimal import Decimal
from .models import (
    Cart, CartItem, DraftCart, Sale, SaleItem, SaleTax, ReturnTransaction,
    ReturnTransactionItem, VoidTransaction, MobileMoneyTransaction, SalesAuditLog,
    Customer, generate_cart_id
)
from .forms import (
    AddToCartForm, CompleteSaleForm, SaveDraftForm, ReturnTransactionForm,
    ReturnItemForm, VoidTransactionForm, MobileMoneyForm, ManagerOverrideForm
)
from .utils import (
    format_cedi, format_cedi_safe, generate_invoice_number,
    check_stock_availability, get_available_stock_display, get_location_with_stock,
    lock_inventory_for_cart, release_inventory_locks, get_authorization_level,
    log_sales_audit, validate_manager_pin
)
from inventory.models import Product, Location, StockLocation
from inventory.utils_movements import create_sale_movement

@pos_operator_required
def pos_products_search(request):
    """Lightweight product search for POS: returns JSON for name/sku match (max 50)."""
    from django.db.models import Q
    q = (request.GET.get('q') or '').strip()
    if not q:
        return JsonResponse({'products': []})
    # For scanner input, try exact barcode/SKU first.
    exact_qs = Product.objects.filter(
        is_active=True,
        product_status__in=['priced', 'shelved', 'active']
    ).filter(
        Q(barcode__iexact=q) | Q(sku__iexact=q)
    ).select_related('category').order_by('name')[:10]

    products = Product.objects.filter(
        is_active=True,
        product_status__in=['priced', 'shelved', 'active']
    ).filter(
        Q(name__icontains=q) | Q(sku__icontains=q) | Q(barcode__icontains=q)
    ).select_related('category').order_by('name')[:50]
    # Merge exact matches first, then broad matches, without duplicates.
    merged = []
    seen_ids = set()
    for p in list(exact_qs) + list(products):
        if p.id in seen_ids:
            continue
        merged.append(p)
        seen_ids.add(p.id)
    products = merged[:50]
    out = []
    for p in products:
        out.append({
            'id': p.id,
            'name': p.name,
            'sku': p.sku or '',
            'retail_price': str(p.retail_price or 0),
            'wholesale_price': str(p.wholesale_price or 0),
            'current_stock': str(getattr(p, 'current_stock', 0)),
            'bulk_stock': str(getattr(p, 'bulk_stock', 0)),
            'retail_unit': p.retail_unit or 'piece',
            'bulk_unit': p.bulk_unit or 'box',
            'conversion_factor': float(p.conversion_factor or 1),
            'is_low_stock': getattr(p, 'is_low_stock', False),
            'reorder_point': str(getattr(p, 'reorder_point', 0)),
            'wholesale_min_quantity': int(getattr(p, 'wholesale_min_quantity', 1)),
        })
    return JsonResponse({'products': out})


def _get_default_pos_location():
    """Default storage location for POS (where stock is deducted). Uses location_utils for single/multi mode."""
    from inventory.location_utils import get_default_storage_location
    return get_default_storage_location()

@login_required
def get_or_create_cart(request):
    """Get active cart or create new one. Single location mode: always set default. Multi: require user to select."""
    from inventory.location_utils import is_single_location_mode, get_default_storage_location
    cart = Cart.objects.filter(
        user=request.user,
        status='active'
    ).exclude(
        draft__status='draft'
    ).select_related('pos_location', 'customer_group', 'customer_group__default_price_list').order_by('-updated_at').first()
    
    default_loc = get_default_storage_location()
    if not cart:
        from .tax_service import get_default_business
        dbiz = get_default_business()
        # Single mode: use default. Multi: use default so cart exists; user must set location before add/checkout
        cart = Cart.objects.create(
            user=request.user,
            status='active',
            cart_id=generate_cart_id(),
            customer_type='retail',
            pos_location=default_loc,
            business=dbiz,
        )
    elif not cart.pos_location_id or is_single_location_mode():
        # Single mode: always keep default. Multi: set default only if missing
        cart.pos_location = default_loc or cart.pos_location
        cart.save(update_fields=['pos_location'])
    if not cart.business_id:
        from .tax_service import get_default_business
        dbiz = get_default_business()
        if dbiz:
            cart.business = dbiz
            cart.save(update_fields=['business'])
    
    return cart

@pos_operator_required
def update_cart_customer_type(request):
    """Update cart's customer type (called from POS mode toggle)"""
    if request.method == 'POST':
        customer_type = request.POST.get('customer_type', 'retail')
        if customer_type not in ['retail', 'wholesale']:
            return JsonResponse({'success': False, 'error': 'Invalid customer type'})
        
        cart = get_or_create_cart(request)
        cart.customer_type = customer_type
        cart.save()
        
        return JsonResponse({'success': True, 'customer_type': customer_type})
    return JsonResponse({'success': False, 'error': 'Invalid request method'})

@pos_operator_required
def update_cart_storage_location(request):
    """Set cart's storage location (multi-location mode). Cart references only storage_location for deduction."""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    from inventory.location_utils import is_single_location_mode
    if is_single_location_mode():
        return JsonResponse({'success': True, 'message': 'Single location mode'})
    location_id = request.POST.get('storage_location_id') or request.POST.get('location_id')
    if not location_id:
        return JsonResponse({'success': False, 'error': 'Storage location required'})
    try:
        from inventory.models import Location
        loc = Location.objects.get(id=location_id, is_active=True, is_selling=True)
    except (Location.DoesNotExist, ValueError):
        return JsonResponse({'success': False, 'error': 'Invalid or non-selling location'})
    cart = get_or_create_cart(request)
    cart.pos_location = loc
    cart.save(update_fields=['pos_location'])
    return JsonResponse({'success': True, 'location_name': loc.name})

@pos_operator_required
def add_to_cart(request):
    """Add product to cart with real-time stock checking (retail/wholesale support)"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        form = AddToCartForm(request.POST)
        if not form.is_valid():
            return JsonResponse({'success': False, 'error': 'Invalid form data'})
        
        product_id = form.cleaned_data['product_id']
        quantity = form.cleaned_data['quantity']
        discount = form.cleaned_data.get('discount', 0)
        unit_type = request.POST.get('unit_type', 'retail')  # 'retail' or 'bulk'
        location_id = request.POST.get('location_id', None)
        
        try:
            product = Product.objects.get(id=product_id, is_active=True)
        except Product.DoesNotExist:
            return JsonResponse({'success': False, 'error': 'Product not found or inactive'})
        
        # POS: product is addable if it has stock; no product_status check (status is for inventory workflow)
        cart = get_or_create_cart(request)
        from inventory.location_utils import is_single_location_mode
        if not is_single_location_mode() and not cart.pos_location_id:
            return JsonResponse({
                'success': False,
                'error': 'Please select a storage location first (multi-location mode).'
            })
        
        # Customer group affects price only; cashier can add in Single (base) or Bulk for any group
        customer_type = request.POST.get('customer_type', cart.customer_type or 'retail')
        
        # Update cart customer_type if changed
        if cart.customer_type != customer_type:
            cart.customer_type = customer_type
            cart.save()
        
        # POS: stock is always from cart's pos_location (one location per terminal)
        location = getattr(cart, 'pos_location', None)
        if not location:
            location = _get_default_pos_location()
            if location:
                cart.pos_location = location
                cart.save(update_fields=['pos_location'])
        
        qty = Decimal(str(quantity))
        # Validate stock: allow if POS location has enough, or if total product stock has enough (deduct from any location at checkout)
        if not check_stock_availability(product, quantity, unit_type, location):
            if not check_stock_availability(product, quantity, unit_type, None):
                available, unit_display, _ = get_available_stock_display(product, unit_type, None)
                return JsonResponse({
                    'success': False,
                    'error': f'Insufficient stock. Available: {available} {unit_display}'
                })
            # Total stock sufficient; cart item keeps pos_location for display; checkout will deduct from a location that has stock
        
        # Resolve price using the SAME price list as the POS product list so cart shows the same price as the card
        from inventory.services import PricingService
        from inventory.models import Unit, PriceList
        unit_name = (product.bulk_unit or 'box') if unit_type == 'bulk' else (product.retail_unit or 'piece')
        unit = Unit.objects.filter(name__iexact=unit_name).first() or Unit.objects.filter(name__iexact='piece').first()
        # Same logic as POS view: cart's customer_group default_price_list, else Retail
        if getattr(cart, 'customer_group', None) and getattr(cart.customer_group, 'default_price_list', None):
            current_price_list = cart.customer_group.default_price_list
        else:
            current_price_list = PriceList.objects.filter(name__iexact='retail').first()
        price = None
        if current_price_list and unit:
            price, _ = PricingService.get_price(product, current_price_list, unit, int(quantity) or 1)
        if price is None:
            price = product.wholesale_price if unit_type == 'bulk' else product.retail_price
        unit_price = price if price is not None else Decimal('0')

        # Add or update cart item: one line per (cart, product, unit_type) for transparency (e.g. 3 pieces + 10 boxes = two lines)
        cart_item, created = CartItem.objects.get_or_create(
            cart=cart,
            product=product,
            unit_type=unit_type,
            defaults={
                'quantity': quantity,
                'unit_price': unit_price,
                'discount': discount,
                'line_total': (unit_price * quantity) - discount,
                'location': location,
            }
        )
        
        if not created:
            # Same product and unit type: merge quantities
            new_quantity = cart_item.quantity + quantity
            if not check_stock_availability(product, new_quantity, unit_type, location) and not check_stock_availability(product, new_quantity, unit_type, None):
                available, unit_display, _ = get_available_stock_display(product, unit_type, None)
                return JsonResponse({
                    'success': False,
                    'error': f'Insufficient stock. Available: {available} {unit_display}'
                })
            cart_item.quantity = new_quantity
            cart_item.discount = discount
            cart_item.line_total = (cart_item.unit_price * cart_item.quantity) - cart_item.discount
            if location is not None:
                cart_item.location = location
            cart_item.save()
        
        # Recalculate cart totals
        cart.calculate_totals()
        
        # Log audit
        log_sales_audit(
            'sale_created',
            request.user,
            description=f"Added {product.name} x {quantity} {unit_type} to cart",
            request=request
        )
        
        return JsonResponse({
            'success': True,
            'cart_total': float(cart.total_amount),
            'cart_items_count': cart.items.count(),
            'message': f'{product.name} added to cart ({unit_type})'
        })
    
    except Exception as e:
        import traceback
        return JsonResponse({'success': False, 'error': str(e) + ' | ' + traceback.format_exc()})

@pos_operator_required
def remove_from_cart(request, item_id):
    """Remove item from cart"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        # Get cart item - allow active or draft cart so remove works on current cart (e.g. resumed draft)
        try:
            cart_item = CartItem.objects.get(
                id=item_id,
                cart__user=request.user,
                cart__status__in=['active', 'draft']
            )
        except CartItem.DoesNotExist:
            return JsonResponse({'success': False, 'error': 'Cart item not found or already removed'})
        except CartItem.MultipleObjectsReturned:
            cart_item = CartItem.objects.filter(
                id=item_id,
                cart__user=request.user,
                cart__status__in=['active', 'draft']
            ).order_by('-cart__updated_at').first()
        
        product_name = cart_item.product.name
        cart = cart_item.cart
        
        # Release stock reservation
        cart_item.stock_reserved = Decimal('0')
        cart_item.delete()
        
        # Recalculate cart totals
        cart.calculate_totals()
        
        # Log audit
        log_sales_audit(
            'sale_created',
            request.user,
            description=f"Removed {product_name} from cart",
            request=request
        )
        
        return JsonResponse({
            'success': True,
            'cart_total': float(cart.total_amount),
            'cart_items_count': cart.items.count(),
            'message': f'{product_name} removed from cart'
        })
    except Exception as e:
        # Return JSON error instead of HTML
        error_msg = str(e)
        return JsonResponse({'success': False, 'error': f'Error removing item: {error_msg}'})

@pos_operator_required
@transaction.atomic
def clear_cart(request):
    """Clear all items from cart"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        cart = get_or_create_cart(request)
        
        if cart.items.count() == 0:
            return JsonResponse({'success': True, 'message': 'Cart is already empty'})
        
        # Release all stock reservations and bulk delete
        cart.items.update(stock_reserved=Decimal('0'))
        cart.items.all().delete()
        
        # Reset cart totals
        cart.subtotal = Decimal('0')
        cart.discount_amount = Decimal('0')
        cart.nhil_amount = Decimal('0')
        cart.getfund_amount = Decimal('0')
        cart.covid_levy_amount = Decimal('0')
        cart.vat_amount = Decimal('0')
        cart.total_tax = Decimal('0')
        cart.total_amount = Decimal('0')
        cart.calculate_totals()
        
        # Log audit
        log_sales_audit(
            'sale_created',
            request.user,
            description="Cart cleared",
            request=request
        )
        
        return JsonResponse({
            'success': True,
            'cart_total': 0,
            'cart_items_count': 0,
            'message': 'Cart cleared successfully'
        })
    except Exception as e:
        import traceback
        return JsonResponse({'success': False, 'error': str(e) + ' | ' + traceback.format_exc()})

@pos_operator_required
@transaction.atomic
def complete_sale(request):
    """
    Complete sale with payment workflow (cash/credit).
    Generic POS principles: customer group affects price only; stock deducted from
    cart.pos_location only; quantity/unit from cart line (Single or Bulk); line total
    = quantity × unit_price - discount; only active, date-valid taxes applied; VAT
    tracked separately for reporting.
    """
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        # Check if drawer is open for sales personnel (required before any transaction)
        profile = request.user.userprofile
        if can_operate_pos(profile):
            from .views_cash_drawer import get_or_create_active_drawer
            drawer = get_or_create_active_drawer(request.user)
            if not drawer:
                return JsonResponse({
                    'success': False,
                    'error': 'Please open a cash drawer before making transactions. Go to Cash Drawer → Open Drawer.',
                    'requires_drawer': True,
                    'redirect_url': '/sales/cash-drawer/open/',
                })
        
        cart = get_or_create_cart(request)
        from inventory.location_utils import is_single_location_mode
        if not is_single_location_mode() and not cart.pos_location_id:
            return JsonResponse({'success': False, 'error': 'Please select a storage location before checkout (multi-location mode).'})
        # Prefetch to avoid N+1 when creating sale items and movements
        cart = Cart.objects.prefetch_related('items__product', 'items__location').get(pk=cart.pk)
        
        if cart.items.count() == 0:
            return JsonResponse({'success': False, 'error': 'Cart is empty'})
        
        # Get payment data
        amount_paid = Decimal(str(request.POST.get('amount_paid', 0)))
        change_amount = Decimal(str(request.POST.get('change_amount', 0)))
        payment_method = request.POST.get('payment_method', '').strip().lower()
        
        # Stock is validated when adding to cart; we only deduct stock when sale completes (below)
        
        # Generate invoice number
        invoice_number = generate_invoice_number()
        
        # Calculate totals (Business tax rules at cart level)
        cart.calculate_totals()
        total_amount = cart.total_amount
        from .tax_service import get_default_business, compute_checkout_tax

        biz = cart.business or get_default_business()
        tax_res = (
            compute_checkout_tax(
                business=biz,
                cart_subtotal=cart.subtotal,
                discount_amount=cart.discount_amount,
            )
            if biz
            else None
        )
        if tax_res is None or tax_res.tax_amount == 0:
            tax_type = 'NONE'
        else:
            tax_type = 'VAT'

        taxable_sum = sum((ci.line_total for ci in cart.items.all()), Decimal('0'))
        vat_pool = (tax_res.vat_amount if tax_res else Decimal('0'))

        # Determine payment method based on amount and user selection
        # CRITICAL FIX: Only set to credit if it's a GENUINE partial payment
        # For full or overpayments, ALWAYS respect the user's selected payment method
        # Use small tolerance (0.01) to handle rounding issues
        tolerance = Decimal('0.01')
        
        # Check if payment is essentially full (within tolerance)
        is_full_payment = amount_paid >= (total_amount - tolerance)
        
        if not is_full_payment:
            # Genuine partial payment - must be credit sale
            payment_method = 'credit'
        elif not payment_method or payment_method == '' or payment_method == 'undefined':
            # No payment method selected - default to cash for full payments
            payment_method = 'cash'
        # If is_full_payment AND payment_method is explicitly set (cash, mobile_money, etc.), 
        # keep the selected payment method - DO NOT override to credit
        
        # Handle customer (existing or new)
        customer = None
        customer_name = ''
        payment_terms_days = 30
        
        if payment_method == 'credit':
            credit_amount = (total_amount - amount_paid).quantize(Decimal('0.01'))
            # Check if creating new customer
            new_customer_name = request.POST.get('new_customer_name', '').strip()
            if new_customer_name:
                limit_err = check_credit_limit(
                    None,
                    Decimal(request.POST.get('new_customer_credit_limit', 0) or 0),
                    credit_amount,
                )
                if limit_err:
                    return JsonResponse({'success': False, 'error': limit_err})
                # Create new customer
                # Customer is already imported at the top of the file, no need to import again
                customer = Customer.objects.create(
                    name=new_customer_name,
                    phone=request.POST.get('new_customer_phone', ''),
                    email=request.POST.get('new_customer_email', ''),
                    address=request.POST.get('new_customer_address', ''),
                    credit_limit=Decimal(request.POST.get('new_customer_credit_limit', 0) or 0),
                    outstanding_balance=credit_amount
                )
                customer_name = new_customer_name
            else:
                # Use existing customer
                customer_id = request.POST.get('customer', '')
                if customer_id:
                    customer = Customer.objects.get(id=customer_id)
                    limit_err = check_credit_limit(customer, customer.credit_limit, credit_amount)
                    if limit_err:
                        return JsonResponse({'success': False, 'error': limit_err})
                    customer.outstanding_balance += credit_amount
                    customer.save()
                    customer_name = customer.name
                elif credit_amount > 0:
                    return JsonResponse({
                        'success': False,
                        'error': 'Select a customer for credit sales, or enter new customer details.',
                    })
            try:
                payment_terms_days = int(request.POST.get('payment_terms', 30))
            except (TypeError, ValueError):
                payment_terms_days = 30
        else:
            # Cash sale - walk-in customer
            customer_name = request.POST.get('customer_name', 'Walk-in Customer')
        
        # Create sale
        sale = Sale.objects.create(
            invoice_number=invoice_number,
            business=biz,
            tax_type=tax_type,
            tax_amount=(tax_res.tax_amount if tax_res else Decimal('0')),
            covid_levy_amount=(tax_res.covid_levy_amount if tax_res else Decimal('0')),
            customer=customer,
            customer_name=customer_name,
            created_by=request.user,
            subtotal=cart.subtotal,
            discount_amount=cart.discount_amount,
            nhil_amount=(tax_res.nhil_amount if tax_res else Decimal('0')),
            getfund_amount=(tax_res.getfund_amount if tax_res else Decimal('0')),
            vat_amount=(tax_res.vat_amount if tax_res else Decimal('0')),
            total_tax=(tax_res.tax_amount if tax_res else Decimal('0')),
            total_amount=total_amount,
            payment_method=payment_method,
            status='completed',
            notes=request.POST.get('notes', '')
        )

        # Auto-create/update receivable for credit sales (outstanding balance only).
        if payment_method == 'credit' and sale.customer:
            from accounting.models import Receivable
            outstanding = (total_amount - amount_paid).quantize(Decimal('0.01'))
            if outstanding > 0:
                due_date_val = sale.sale_date.date() + timedelta(days=payment_terms_days)
                rec, _ = Receivable.objects.get_or_create(
                    customer=sale.customer,
                    invoice=sale,
                    defaults={
                        'amount': total_amount,
                        'due_date': due_date_val,
                        'paid_amount': amount_paid,
                        'balance': outstanding,
                        'status': 'pending',
                    }
                )
                rec.amount = total_amount
                rec.due_date = due_date_val
                rec.paid_amount = amount_paid
                rec.balance = outstanding
                rec.update_status()

        if tax_res and tax_res.lines:
            SaleTax.objects.bulk_create([
                SaleTax(
                    sale=sale,
                    tax_name=ln.name,
                    tax_rate=ln.rate,
                    tax_amount=ln.amount,
                    tax_category=getattr(ln, 'category', 'VAT_LIKE'),
                )
                for ln in tax_res.lines
            ])
        
        # Create sale items and update stock (capture frozen COGS snapshot from movement)
        for cart_item in cart.items.all():
            if taxable_sum > 0:
                line_vat_amount = (cart_item.line_total / taxable_sum * vat_pool).quantize(Decimal('0.01'))
            else:
                line_vat_amount = Decimal('0')
            
            # Stock deduction: cart references only storage_location (pos_location). Deduct from that location or from total if split.
            # Movement API expects unit_type 'box' or 'piece' (not 'bulk'/'retail').
            product = cart_item.product
            required_retail = cart_item.quantity_retail
            preferred = cart.pos_location or _get_default_pos_location()
            location = get_location_with_stock(product, required_retail, prefer_location=preferred)
            if not location:
                # No single location has enough; allow sale if total product stock is sufficient (e.g. unlocated or split across locations)
                total_retail = getattr(product, 'retail_stock', 0) or Decimal('0')
                if total_retail < required_retail:
                    return JsonResponse({
                        'success': False,
                        'error': f'Insufficient stock for {product.name}. No location has enough stock to complete this sale.'
                    })
                location = None  # Deduct from total (create_sale_movement accepts from_location=None)
            if cart_item.unit_type == 'bulk':
                sale_type = 'wholesale'
                quantity = cart_item.quantity_bulk
                movement_unit = 'box'
            else:
                sale_type = 'retail_piece'
                quantity = cart_item.quantity_retail
                movement_unit = 'piece'
            movement = create_sale_movement(
                product=product,
                quantity=quantity,
                unit_type=movement_unit,
                sale_type=sale_type,
                from_location=location,
                reference_type='Sale',
                reference_id=invoice_number,
                created_by=request.user,
                notes=f"Sale {invoice_number}: {quantity} {movement_unit}"
            )

            qty_for_cost = Decimal(str(quantity or 0))
            unit_cost_snapshot = Decimal('0')
            if qty_for_cost > 0:
                unit_cost_snapshot = (movement.total_cost / qty_for_cost).quantize(Decimal('0.0001'))
            cogs_amount = (movement.total_cost or Decimal('0')).quantize(Decimal('0.01'))
            sale_item = SaleItem.objects.create(
                sale=sale,
                product=cart_item.product,
                quantity=cart_item.quantity,
                unit_type=cart_item.unit_type,
                quantity_retail=cart_item.quantity_retail,
                quantity_bulk=cart_item.quantity_bulk,
                location=location,
                unit_price=cart_item.unit_price,
                discount=cart_item.discount,
                vat_rate=Decimal('0'),
                vat_amount=line_vat_amount,
                line_total=cart_item.line_total,
                unit_cost_snapshot=unit_cost_snapshot,
                cogs_amount=cogs_amount,
                cost_method_snapshot='MOVEMENT',
            )

        # Mark cart as completed
        cart.status = 'completed'
        cart.completed_at = timezone.now()
        cart.save()
        
        # Automatically generate receipt with payment details
        receipt = None
        try:
            from .models import Receipt
            from core.models import SystemSetting
            
            store_name = SystemSetting.objects.filter(key='store_name').first()
            store_name = store_name.value if store_name else ""
            
            store_address = SystemSetting.objects.filter(key='store_address').first()
            store_address = store_address.value if store_address else ""
            
            # Create receipt with payment details
            receipt = Receipt.objects.create(
                receipt_type='sale',
                sale=sale,
                customer=sale.customer,
                customer_name=sale.customer_name,
                subtotal=sale.subtotal,
                nhil_amount=sale.nhil_amount,
                getfund_amount=sale.getfund_amount,
                vat_amount=sale.vat_amount,
                total_tax=sale.total_tax,
                discount_amount=sale.discount_amount,
                total_amount=sale.total_amount,
                payment_method=payment_method,
                amount_paid=amount_paid,
                change_amount=change_amount,
                store_name=store_name,
                store_address=store_address,
                issued_by=request.user
            )
            
            # Generate invoice if credit sale
            if payment_method == 'credit' and sale.customer:
                from .models import Invoice
                
                Invoice.objects.create(
                    invoice_number=invoice_number,
                    invoice_type='tax',
                    sale=sale,
                    customer=sale.customer,
                    billing_address=sale.customer.address or '',
                    shipping_address=sale.customer.address or '',
                    subtotal=sale.subtotal,
                    nhil_amount=sale.nhil_amount,
                    getfund_amount=sale.getfund_amount,
                    vat_amount=sale.vat_amount,
                    total_tax=sale.total_tax,
                    discount_amount=sale.discount_amount,
                    total_amount=sale.total_amount,
                    payment_terms=f"Net {payment_terms_days} days",
                    due_date=sale.sale_date.date() + timedelta(days=payment_terms_days),
                    store_name=store_name,
                    store_address=store_address,
                    status='pending',
                    issued_by=request.user
                )
        except Exception as e:
            # Avoid printing unicode (e.g. GH\u20b5) to prevent charmap errors on Windows
            try:
                err_msg = str(e).replace('\u20b5', 'GHS').replace('GH\u20b5', 'GHS ')
                print(f"Error generating receipt: {err_msg}")
            except Exception:
                print("Error generating receipt (see logs)")
        
        # Record cash sale in drawer if payment is cash
        # Note: We record the actual amount_paid, not total_amount, because that's what goes into the drawer
        if payment_method == 'cash' and amount_paid > 0:
            from .views_cash_drawer import get_or_create_active_drawer, record_cash_sale
            try:
                drawer = get_or_create_active_drawer(request.user)
                if drawer:
                    success = record_cash_sale(drawer, sale, amount_paid)
                    if not success:
                        print(f"Warning: Failed to record cash sale {sale.invoice_number} ({format_cedi_safe(amount_paid)}) in drawer {drawer.drawer_id}")
                else:
                    print(f"Warning: No open drawer found for user {request.user.username} - cash sale {sale.invoice_number} ({format_cedi_safe(amount_paid)}) not recorded in drawer. User needs to open a drawer first.")
            except Exception as e:
                try:
                    err_msg = str(e).replace('\u20b5', 'GHS').replace('GH\u20b5', 'GHS ')
                    print(f"Error recording cash sale in drawer: {err_msg}")
                except Exception:
                    print("Error recording cash sale in drawer")
            # TODO: Open physical drawer hardware
            # open_physical_drawer()
        elif payment_method == 'cash' and amount_paid == 0:
            print(f"Warning: Cash sale {sale.invoice_number} has amount_paid = 0, skipping drawer update")
        
        # Log audit (use format_cedi_safe to avoid charmap encode errors on Windows console)
        log_sales_audit(
            'sale_completed',
            request.user,
            sale=sale,
            description=f"Sale completed: {invoice_number} - {format_cedi_safe(sale.total_amount)} ({payment_method})",
            request=request
        )
        
        return JsonResponse({
            'success': True,
            'sale_id': sale.id,
            'invoice_id': sale.id,
            'invoice_number': invoice_number,
            'receipt_id': receipt.id if receipt else None,
            'total': float(sale.total_amount),
            'amount_paid': float(amount_paid),
            'change_amount': float(change_amount),
            'payment_method': payment_method,
            'message': 'Sale completed successfully'
        })
    
    except Exception as e:
        # Sanitize error so GH\u20b5 does not cause charmap errors when sending response
        try:
            err = str(e).replace('\u20b5', 'GHS').replace('GH\u20b5', 'GHS ')
        except Exception:
            err = 'An error occurred. Sale may have been recorded; check invoices.'
        return JsonResponse({'success': False, 'error': err})

@pos_operator_required
@transaction.atomic
def save_draft(request):
    """Save cart as draft - preserves cart items"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        cart = get_or_create_cart(request)
        
        if cart.items.count() == 0:
            return JsonResponse({'success': False, 'error': 'Cart is empty'})
        
        form = SaveDraftForm(request.POST)
        if not form.is_valid():
            return JsonResponse({'success': False, 'error': 'Invalid form data'})
        
        # Release inventory locks if any (but keep items in cart)
        if cart.inventory_locked:
            release_inventory_locks(cart)
        
        # Check if this cart already has a draft
        existing_draft = DraftCart.objects.filter(cart=cart, status='draft').first()
        
        if existing_draft:
            # Update existing draft
            existing_draft.customer = form.cleaned_data.get('customer')
            existing_draft.customer_name = form.cleaned_data.get('customer_name', '')
            existing_draft.notes = form.cleaned_data.get('notes', '')
            existing_draft.total_amount = cart.total_amount
            existing_draft.item_count = cart.items.count()
            existing_draft.save()
            draft = existing_draft
        else:
            # Create new draft - mark cart as draft to prevent it from being reused
            cart.status = 'draft'
            cart.save()
            
            draft = DraftCart.objects.create(
                cart=cart,
                user=request.user,
                customer=form.cleaned_data.get('customer'),
                customer_name=form.cleaned_data.get('customer_name', ''),
                notes=form.cleaned_data.get('notes', ''),
                total_amount=cart.total_amount,
                item_count=cart.items.count()
            )
        
        return JsonResponse({
            'success': True,
            'draft_id': draft.draft_id,
            'message': 'Draft saved successfully'
        })
    
    except Exception as e:
        import traceback
        return JsonResponse({'success': False, 'error': str(e)})

@pos_operator_required
def list_drafts(request):
    """List all drafts for current user"""
    drafts_qs = DraftCart.objects.filter(
        user=request.user,
        status='draft'
    ).order_by('-updated_at')
    page_obj = Paginator(drafts_qs, 25).get_page(request.GET.get('page', 1))
    
    return render(request, 'sales/draft_list.html', {
        'drafts': page_obj.object_list,
        'page_obj': page_obj,
    })

@pos_operator_required
@transaction.atomic
def resume_draft(request, draft_id):
    """Resume a saved draft - reactivate the draft cart so remove/complete sale work on same cart."""
    draft = get_object_or_404(DraftCart, draft_id=draft_id, user=request.user, status='draft')
    original_cart = draft.cart

    if original_cart.items.count() == 0:
        if draft.item_count > 0:
            messages.error(request, f'Draft {draft.draft_id} had {draft.item_count} item(s) but the cart was cleared. This draft cannot be restored.')
        else:
            messages.error(request, f'Draft {draft.draft_id} has no items.')
        return redirect('pos')

    # Reactivate this cart so get_or_create_cart returns it (exclude only draft__status='draft')
    original_cart.status = 'active'
    original_cart.customer = draft.customer
    original_cart.customer_name = draft.customer_name or ''
    if not original_cart.pos_location_id:
        original_cart.pos_location = _get_default_pos_location()
    original_cart.calculate_totals()
    original_cart.save()

    draft.status = 'resumed'
    draft.save(update_fields=['status'])

    messages.success(request, f'Draft {draft.draft_id} resumed with {original_cart.items.count()} item(s)')
    return redirect('pos')

@pos_operator_required
def delete_draft(request, draft_id):
    """Delete a saved draft"""
    if request.method != 'POST':
        return JsonResponse({'success': False, 'error': 'Invalid request method'})
    
    try:
        draft = get_object_or_404(DraftCart, draft_id=draft_id, user=request.user, status='draft')
        
        # Release inventory locks if any
        if draft.cart.inventory_locked:
            release_inventory_locks(draft.cart)
        
        # Delete draft and associated cart
        draft.status = 'deleted'
        draft.save()
        draft.cart.delete()
        
        # Log audit
        log_sales_audit(
            'sale_cancelled',
            request.user,
            description=f"Draft {draft_id} deleted",
            request=request
        )
        
        return JsonResponse({
            'success': True,
            'message': f'Draft {draft_id} deleted successfully'
        })
    except Exception as e:
        return JsonResponse({'success': False, 'error': str(e)})


@pos_operator_required
def pos_checkout_preview(request):
    """
    POS checkout preview: JSON breakdown from accountant-configured taxes (read-only).
    Optional: business_id to preview another assigned business (still no tax editing).
    """
    from .models import Business
    from .tax_service import compute_checkout_tax, get_default_business

    if request.method not in ('GET', 'POST'):
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    cart = get_or_create_cart(request)
    cart.calculate_totals()

    params = request.GET if request.method == 'GET' else request.POST
    biz = cart.business or get_default_business()
    bid = params.get('business_id')
    if bid:
        try:
            biz = Business.objects.filter(pk=int(bid)).first() or biz
        except (ValueError, TypeError):
            pass

    if biz is None:
        return JsonResponse({
            'error': 'No Business configured. Add a Business record in Django admin.',
            'subtotal': str(cart.subtotal),
            'total_amount': str(cart.total_amount),
        }, status=400)

    result = compute_checkout_tax(
        business=biz,
        cart_subtotal=cart.subtotal,
        discount_amount=cart.discount_amount,
    )
    tax_type = 'NONE' if result.tax_amount == 0 else 'VAT'

    return JsonResponse({
        'tax_type': tax_type,
        'vat_registered': biz.vat_registered,
        'price_tax_inclusive': result.price_tax_inclusive,
        'subtotal': str(result.subtotal),
        'discount_amount': str(result.discount_amount),
        'taxable_base': str(result.taxable_base),
        'nhil_amount': str(result.nhil_amount),
        'getfund_amount': str(result.getfund_amount),
        'covid_levy_amount': str(result.covid_levy_amount),
        'vat_amount': str(result.vat_amount),
        'tax_amount': str(result.tax_amount),
        'total_amount': str(result.total_amount),
        'breakdown': [
            {'tax_id': ln.tax_id, 'name': ln.name, 'rate': str(ln.rate), 'amount': str(ln.amount)}
            for ln in result.lines
        ],
    })


# Continue with return and void views in next part...
