from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from datetime import datetime, timedelta, date
from decimal import Decimal
from inventory.models import Product
from .models import Sale, Customer, LoyaltyProgram

@login_required
def index(request):
    """Sales management home page"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    return render(request, 'sales/index.html', {
        'title': 'Sales Management'
    })

@login_required
def pos(request):
    """Point of Sale interface with real-time cart system"""
    from .permissions import can_operate_pos
    profile = request.user.userprofile
    if not can_operate_pos(profile):
        messages.error(request, "You don't have permission to access POS.")
        return redirect('dashboard')
    if profile.is_manager and not profile.is_sales:
        messages.info(request, 'Manager POS mode — transactions are recorded under your account.')
    
    # Handle customer type / group update via POST (customer group affects pricing only)
    if request.method == 'POST' and request.POST.get('action') == 'update_customer_type':
        from .views_pos import get_or_create_cart
        from django.http import JsonResponse
        from inventory.services import PricingService
        from inventory.models import Unit
        cart = get_or_create_cart(request)
        customer_type = request.POST.get('customer_type', 'retail')
        customer_group_id = request.POST.get('customer_group_id', '').strip() or None
        if customer_group_id:
            try:
                cart.customer_group_id = int(customer_group_id)
                cart.customer_type = 'wholesale'
            except (ValueError, TypeError):
                cart.customer_group_id = None
                cart.customer_type = customer_type or 'retail'
        else:
            cart.customer_group_id = None
            cart.customer_type = customer_type if customer_type in ('retail', 'wholesale') else 'retail'
        cart.save()
        # Recalculate all line item prices for new customer group (price list)
        customer = getattr(cart, 'customer', None) if getattr(cart, 'customer_id', None) else None
        if not customer and cart.customer_group_id:
            customer = type('PricingCustomer', (), {'group': getattr(cart, 'customer_group', None), 'customer_type': 'wholesale'})()
        for item in cart.items.select_related('product').all():
            product = item.product
            unit_name = (product.bulk_unit or 'box') if item.unit_type == 'bulk' else (product.retail_unit or 'piece')
            unit = Unit.objects.filter(name__iexact=unit_name).first() or Unit.objects.filter(name__iexact='piece').first()
            price, _ = PricingService.get_price_for_customer(product, customer, unit, int(item.quantity) or 1)
            item.unit_price = price if price is not None else (product.wholesale_price if item.unit_type == 'bulk' else product.retail_price)
            item.line_total = (item.unit_price * item.quantity) - (item.discount or 0)
            item.save(update_fields=['unit_price', 'line_total'])
        cart.calculate_totals()
        return JsonResponse({
            'success': True,
            'customer_type': cart.customer_type,
            'customer_group_id': cart.customer_group_id,
        })
    
    # Get active cart or create new one
    from .views_pos import get_or_create_cart
    from .models import CustomerGroup, DraftCart
    from inventory.models import Location, StockLocation, Unit, PriceList
    from inventory.services import PricingService
    from decimal import Decimal
    
    cart = get_or_create_cart(request)
    
    # Backfill missing/zero prices on cart items using same price list as product cards
    from .models import CartItem
    from inventory.models import Unit, PriceList
    from inventory.services import PricingService
    if getattr(cart, 'customer_group', None) and getattr(cart.customer_group, 'default_price_list', None):
        backfill_price_list = cart.customer_group.default_price_list
    else:
        backfill_price_list = PriceList.objects.filter(name__iexact='retail').first()
    for item in cart.items.select_related('product').all():
        if item.unit_price is None or (item.unit_price == 0):
            p = item.product
            unit_name = (p.bulk_unit or 'box') if item.unit_type == 'bulk' else (p.retail_unit or 'piece')
            unit = Unit.objects.filter(name__iexact=unit_name).first() or Unit.objects.filter(name__iexact='piece').first()
            try:
                price = None
                if backfill_price_list and unit:
                    price, _ = PricingService.get_price(p, backfill_price_list, unit, int(item.quantity) or 1)
                if price is None:
                    price = p.wholesale_price if item.unit_type == 'bulk' else p.retail_price
                unit_price = price if price is not None else Decimal('0')
                item.unit_price = unit_price
                item.save()  # full save so line_total is recalculated
            except Exception:
                pass  # keep 0 to avoid breaking the page
    
    # Limit products to avoid long load and freeze (use search for more). 400 keeps page responsive.
    POS_PRODUCT_LIMIT = 400
    products = Product.objects.filter(is_active=True).select_related('category').order_by('name')[:POS_PRODUCT_LIMIT]
    
    # Customer groups for price list (Retail + Wholesale Tier 1, 2, etc.)
    customer_groups = CustomerGroup.objects.select_related('default_price_list').order_by('name')
    
    # Cache units by name to avoid repeated queries
    unit_cache = {}
    def get_unit(name):
        key = (name or 'piece').strip().lower()
        if key not in unit_cache:
            unit_cache[key] = Unit.objects.filter(name__iexact=key).first()
        return unit_cache[key] or unit_cache.get('piece')
    if 'piece' not in unit_cache:
        unit_cache['piece'] = Unit.objects.filter(name__iexact='piece').first()
    if 'box' not in unit_cache:
        unit_cache['box'] = Unit.objects.filter(name__iexact='box').first()

    # Price list from customer group (needed before batch price load)
    if cart.customer_group and getattr(cart.customer_group, 'default_price_list', None):
        current_price_list = cart.customer_group.default_price_list
        default_display_unit = 'bulk'
    else:
        current_price_list = PriceList.objects.filter(name__iexact='retail').first()
        default_display_unit = 'retail'

    # Batch-load prices for this price list and products (avoids N get_price queries)
    from inventory.models import Price
    price_map = {}  # (product_id, unit_id) -> price for quantity=1
    price_list_id = getattr(current_price_list, 'id', None) if current_price_list else None
    if price_list_id and products:
        product_ids = [p.id for p in products]
        unit_names = set()
        for p in products:
            unit_names.add((p.retail_unit or 'piece').strip().lower())
            unit_names.add((p.bulk_unit or 'box').strip().lower())
        unit_q = Q()
        for un in unit_names:
            unit_q |= Q(name__iexact=un)
        unit_objs = list(Unit.objects.filter(unit_q))
        unit_by_name = {(u.name or '').strip().lower(): u for u in unit_objs}
        if unit_cache.get('piece') and 'piece' not in unit_by_name:
            unit_objs.append(unit_cache['piece'])
            unit_by_name['piece'] = unit_cache['piece']
        if unit_cache.get('box') and 'box' not in unit_by_name:
            unit_objs.append(unit_cache['box'])
            unit_by_name['box'] = unit_cache['box']
        unit_ids = list({u.id for u in unit_objs if u})
        if unit_ids:
            price_rows = Price.objects.filter(
                price_list_id=price_list_id,
                product_id__in=product_ids,
                unit_id__in=unit_ids
            ).order_by('product_id', 'unit_id', '-quantity_break')
            for pr in price_rows:
                key = (pr.product_id, pr.unit_id)
                if pr.quantity_break is None:
                    price_map[key] = pr.price
                elif pr.quantity_break <= 1 and key not in price_map:
                    price_map[key] = pr.price
    # Bulk toggle (Single/Bulk): controls which unit to show and use when adding; does not affect stock source
    pos_display_unit = request.GET.get('pos_display_unit') or request.session.get('pos_display_unit') or default_display_unit
    if pos_display_unit not in ('retail', 'bulk'):
        pos_display_unit = default_display_unit
    request.session['pos_display_unit'] = pos_display_unit
    use_retail_unit = (pos_display_unit == 'retail')

    # POS storage location: used for low-stock at location; use default in single mode
    from inventory.location_utils import get_default_storage_location
    pos_location = getattr(cart, 'pos_location', None)
    if not pos_location:
        pos_location = get_default_storage_location()

    # Current selling price per product; stock display and status use total (all locations) so "Stock: X" matches reality.
    # Low stock = total stock below product minimum (not location stock), so status matches what we display.
    products_with_prices = []
    for p in products:
        retail_unit = get_unit(p.retail_unit) or unit_cache.get('piece')
        bulk_unit = get_unit(p.bulk_unit) or unit_cache.get('box')
        total_retail = getattr(p, 'retail_stock', 0) or Decimal('0')
        total_bulk = getattr(p, 'bulk_stock', 0) or Decimal('0')
        min_base = p.min_stock_level if getattr(p, 'min_stock_level', None) is not None else getattr(p, 'min_shelf_pieces', None)
        min_bulk_boxes = getattr(p, 'min_warehouse_boxes', None)
        if current_price_list:
            if use_retail_unit:
                ru = retail_unit
                price = price_map.get((p.id, ru.id)) if ru else None
                unit_display = p.retail_unit or 'piece'
                unit_type = 'retail'
                stock_val = total_retail
                stock_low = min_base is not None and total_retail < min_base
            else:
                bu = bulk_unit
                price = price_map.get((p.id, bu.id)) if bu else None
                unit_display = p.bulk_unit or 'box'
                unit_type = 'bulk'
                stock_val = total_bulk
                stock_low = min_bulk_boxes is not None and total_bulk < min_bulk_boxes
            if price is None:
                price = p.wholesale_price if unit_type == 'bulk' else p.retail_price
            price = price or Decimal('0')
        else:
            price = p.retail_price or Decimal('0')
            unit_display = p.retail_unit or 'piece'
            unit_type = 'retail'
            stock_val = total_retail
            stock_low = min_base is not None and total_retail < min_base
        has_stock_anywhere = (unit_type == 'retail' and total_retail > 0) or (unit_type == 'bulk' and total_bulk > 0)
        if not has_stock_anywhere:
            stock_status = 'out_of_stock'
        elif stock_low:
            stock_status = 'low_stock'
        else:
            stock_status = 'available'
        price_info = {
            'price': price,
            'unit_display': unit_display,
            'unit_type': unit_type,
            'stock': stock_val,
            'stock_low': stock_low,
            'stock_status': stock_status,
        }
        products_with_prices.append({'product': p, 'price_info': price_info})
    
    # Get customers for dropdown
    customers = Customer.objects.filter(is_active=True).order_by('name')[:100]
    
    # All categories for POS filter (from inventory)
    from inventory.models import Category
    categories = Category.objects.all().order_by('name')
    
    drafts = DraftCart.objects.filter(user=request.user, status='draft').order_by('-updated_at')[:10]
    
    # Generic warehouse + shelf: shelf = sales/POS, storage = warehouse
    from inventory.location_utils import (
        get_shelf_locations, get_storage_locations, ensure_default_locations,
        is_single_location_mode,
    )
    ensure_default_locations()
    # Selling locations = where POS deducts stock at checkout (shop_floor, shelf, etc. with is_selling=True)
    selling_locations = get_shelf_locations(selling_only=True)
    # Warehouse/storage locations = where stock is received (for reference; POS uses selling_locations)
    warehouse_locations = get_storage_locations()
    # POS cart location list: only selling locations (same as selling_locations)
    storage_locations = selling_locations
    # Tax breakdown from Business (only when VAT-registered; no lines for non-VAT receipts)
    from .utils import calculate_cart_taxes_from_db
    from .tax_service import get_default_business
    _biz = cart.business or get_default_business()
    if _biz and _biz.vat_registered:
        _, _, _, _, cart_tax_breakdown = calculate_cart_taxes_from_db(cart)
    else:
        cart_tax_breakdown = []

    context = {
        'products_with_prices': products_with_prices,
        'customer_groups': customer_groups,
        'cart': cart,
        'cart_items': cart.items.all().select_related('product', 'location'),
        'customers': customers,
        'categories': categories,
        'drafts': drafts,
        'profile': profile,
        'shop_floor_locations': selling_locations,
        'warehouse_locations': warehouse_locations,
        'storage_locations': storage_locations,
        'selling_locations': selling_locations,
        'is_single_location_mode': is_single_location_mode(),
        'current_customer_type': cart.customer_type or 'retail',
        'current_customer_group_id': cart.customer_group_id,
        'pos_display_unit': pos_display_unit,
        'cart_tax_breakdown': cart_tax_breakdown,
        'pos_business': _biz,
    }
    return render(request, 'sales/pos.html', context)

@login_required
def customers(request):
    """Customer management with payment processing"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    # Date filtering and name search
    date_filter = request.GET.get('date_filter', 'all')  # all, today, week, month, year, custom
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    name_search = (request.GET.get('name', '') or request.GET.get('q', '')).strip()
    
    customers_list = Customer.objects.filter(is_active=True)
    
    if name_search:
        customers_list = customers_list.filter(name__icontains=name_search)
    
    # Apply date filter if specified (filter by last purchase date)
    if date_filter == 'today':
        today = date.today()
        customers_list = customers_list.filter(sale__sale_date__date=today).distinct()
    elif date_filter == 'week':
        week_start = date.today() - timedelta(days=7)
        customers_list = customers_list.filter(sale__sale_date__date__gte=week_start).distinct()
    elif date_filter == 'month':
        month_start = date.today().replace(day=1)
        customers_list = customers_list.filter(sale__sale_date__date__gte=month_start).distinct()
    elif date_filter == 'year':
        year_start = date.today().replace(month=1, day=1)
        customers_list = customers_list.filter(sale__sale_date__date__gte=year_start).distinct()
    elif date_filter == 'custom' and date_from and date_to:
        try:
            date_from_obj = datetime.strptime(date_from, '%Y-%m-%d').date()
            date_to_obj = datetime.strptime(date_to, '%Y-%m-%d').date()
            customers_list = customers_list.filter(sale__sale_date__date__gte=date_from_obj, sale__sale_date__date__lte=date_to_obj).distinct()
        except ValueError:
            pass
    
    customers_list = customers_list.order_by('name')
    
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    paginator = Paginator(customers_list, 25)
    try:
        customers_page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        customers_page = paginator.page(1)
    
    # Get payment history for current page's customers with outstanding balance
    from .models import PaymentReceipt, Invoice
    payment_history = {}
    pending_invoices = {}
    for customer in customers_page.object_list:
        if customer.outstanding_balance > 0:
            payment_history[customer.id] = PaymentReceipt.objects.filter(
                customer=customer
            ).order_by('-issued_at')[:10]
            pending_invoices[customer.id] = Invoice.objects.filter(
                customer=customer,
                status='pending'
            ).order_by('-due_date')
    
    context = {
        'customers': customers_page.object_list,
        'customers_page': customers_page,
        'payment_history': payment_history,
        'pending_invoices': pending_invoices,
        'date_filter': date_filter,
        'date_from': date_from,
        'date_to': date_to,
        'name_search': name_search,
        'profile': profile,
    }
    return render(request, 'sales/customers.html', context)

@login_required
def process_payment(request, customer_id):
    """Process customer payment"""
    from .forms import PaymentForm
    from .models import Customer, PaymentReceipt, Invoice
    from django.db import transaction
    from decimal import Decimal
    
    customer = get_object_or_404(Customer, id=customer_id)
    profile = request.user.userprofile
    
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    if request.method == 'POST':
        # Check if customer has outstanding balance
        if customer.outstanding_balance <= 0:
            messages.warning(request, 'Customer has no outstanding balance. Payment cannot be processed.')
            return redirect('process_payment', customer_id=customer.id)
        
        form = PaymentForm(request.POST, customer=customer)
        if form.is_valid():
            with transaction.atomic():
                amount_paid = form.cleaned_data['amount_paid']
                payment_method = form.cleaned_data['payment_method']
                payment_reference = form.cleaned_data.get('payment_reference', '')
                invoice = form.cleaned_data.get('invoice')
                notes = form.cleaned_data.get('notes', '')
                
                # Validate payment amount
                if amount_paid <= 0:
                    messages.error(request, 'Payment amount must be greater than zero.')
                    return redirect('process_payment', customer_id=customer.id)
                
                if amount_paid > customer.outstanding_balance:
                    messages.warning(request, f'Payment amount exceeds outstanding balance. Balance: GH₵{customer.outstanding_balance}')
                    return redirect('process_payment', customer_id=customer.id)
                
                # Ensure payment method is not credit
                if payment_method == 'credit':
                    messages.error(request, 'Credit cannot be used as a payment method for customer payments.')
                    return redirect('process_payment', customer_id=customer.id)
                
                # Get previous balance
                previous_balance = customer.outstanding_balance
                
                # Update customer balance
                customer.outstanding_balance -= amount_paid
                if customer.outstanding_balance < 0:
                    customer.outstanding_balance = Decimal('0')
                customer.save()
                
                new_balance = customer.outstanding_balance
                
                # Get store info
                from core.models import SystemSetting
                store_name = SystemSetting.objects.filter(key='store_name').first()
                store_name = store_name.value if store_name else ""
                
                # If no invoice selected, find the most appropriate unpaid invoice
                if not invoice and customer:
                    # Find all unpaid invoices for this customer, ordered by oldest first (FIFO)
                    unpaid_invoices = Invoice.objects.filter(
                        customer=customer,
                        status='pending'
                    ).order_by('due_date', 'issued_at')
                    
                    if unpaid_invoices.exists():
                        # Use the oldest unpaid invoice
                        invoice = unpaid_invoices.first()
                    else:
                        # If no unpaid invoices, try to find invoice from recent credit sales
                        from .models import Sale
                        recent_credit_sale = Sale.objects.filter(
                            customer=customer,
                            payment_method='credit',
                            status='completed'
                        ).order_by('-sale_date').first()
                        
                        if recent_credit_sale:
                            try:
                                invoice = recent_credit_sale.invoice
                            except:
                                pass
                
                # Update invoice status if fully paid
                if invoice:
                    invoice_paid = PaymentReceipt.objects.filter(invoice=invoice).aggregate(
                        total=models.Sum('amount_paid')
                    )['total'] or Decimal('0')
                    
                    if invoice_paid + amount_paid >= invoice.total_amount:
                        invoice.status = 'completed'
                        invoice.paid_at = timezone.now()
                        invoice.save()
                
                # Ensure payment_reference includes the invoice_number for proper tracking
                if invoice:
                    # Include invoice number in payment_reference if not already present
                    if payment_reference and invoice.invoice_number not in payment_reference:
                        payment_reference = f"{payment_reference} ({invoice.invoice_number})"
                    elif not payment_reference:
                        payment_reference = invoice.invoice_number
                elif not payment_reference and customer:
                    # If no invoice but customer has recent sales, use the most recent sale's invoice_number
                    from .models import Sale
                    recent_sale = Sale.objects.filter(
                        customer=customer,
                        payment_method='credit',
                        status='completed'
                    ).order_by('-sale_date').first()
                    if recent_sale:
                        payment_reference = recent_sale.invoice_number
                
                # Create payment receipt
                payment_receipt = PaymentReceipt.objects.create(
                    customer=customer,
                    invoice=invoice,
                    amount_paid=amount_paid,
                    payment_method=payment_method,
                    payment_reference=payment_reference or '',
                    previous_balance=previous_balance,
                    new_balance=new_balance,
                    store_name=store_name,
                    issued_by=request.user
                )
                
                # Log audit
                from .utils import log_sales_audit
                log_sales_audit(
                    'sale_completed',
                    request.user,
                    description=f"Payment received: GH₵{amount_paid} from {customer.name}. Balance: GH₵{previous_balance} → GH₵{new_balance}",
                    request=request
                )
                
                messages.success(request, f'Payment of GH₵{amount_paid} recorded successfully!')
                return redirect('view_payment_receipt', receipt_id=payment_receipt.id)
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        form = PaymentForm(customer=customer)
    
    # Get payment history - filter by invoice if invoice_id is in GET params
    invoice_id = request.GET.get('invoice_id')
    if invoice_id:
        try:
            invoice = Invoice.objects.get(id=invoice_id, customer=customer)
            payment_history = PaymentReceipt.objects.filter(customer=customer, invoice=invoice).order_by('-issued_at')
        except Invoice.DoesNotExist:
            payment_history = PaymentReceipt.objects.filter(customer=customer).order_by('-issued_at')[:20]
    else:
        payment_history = PaymentReceipt.objects.filter(customer=customer).order_by('-issued_at')[:20]
    
    # Get pending invoices
    pending_invoices = Invoice.objects.filter(customer=customer, status='pending').order_by('-due_date')
    
    context = {
        'customer': customer,
        'form': form,
        'payment_history': payment_history,
        'pending_invoices': pending_invoices,
        'profile': profile,
    }
    return render(request, 'sales/process_payment.html', context)

@login_required
def view_payment_receipt(request, receipt_id):
    """View payment receipt"""
    from .models import PaymentReceipt
    from .views_receipts import generate_payment_receipt
    
    payment_receipt = get_object_or_404(PaymentReceipt, id=receipt_id)
    
    return render(request, 'sales/receipts/payment_receipt.html', {
        'payment_receipt': payment_receipt,
        'customer': payment_receipt.customer
    })

@login_required
def view_customer(request, customer_id):
    """View customer details"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    customer = get_object_or_404(Customer, id=customer_id)
    
    # Get customer sales history
    from .models import Sale, PaymentReceipt, Invoice, Receipt
    from django.db.models import Sum, Count
    from decimal import Decimal
    
    # Get all sales for this customer
    sales = Sale.objects.filter(customer=customer).order_by('-sale_date')[:50]
    
    # Calculate total sales amount
    total_sales = sales.aggregate(total=Sum('total_amount'))['total'] or Decimal('0')
    
    # Get payment history (all payments including initial payments)
    payment_history = []
    
    # Get all PaymentReceipt objects
    payment_receipts = PaymentReceipt.objects.filter(customer=customer).order_by('-issued_at')
    payment_history.extend(list(payment_receipts))
    
    # Get initial payments from Receipts (first payment at sale time)
    for sale in sales:
        initial_receipt = Receipt.objects.filter(sale=sale).first()
        if initial_receipt and initial_receipt.amount_paid > 0:
            # Create entry for initial payment
            class InitialPaymentEntry:
                def __init__(self, receipt, sale_obj):
                    self.issued_at = receipt.issued_at
                    self.amount_paid = receipt.amount_paid
                    self.payment_method = receipt.payment_method or sale_obj.payment_method
                    self.payment_reference = receipt.receipt_number
                    self.new_balance = sale_obj.total_amount - receipt.amount_paid if sale_obj.payment_method == 'credit' else Decimal('0')
                    self.is_initial = True
                    self.sale_id = sale_obj.id
            
            payment_history.append(InitialPaymentEntry(initial_receipt, sale))
    
    # Sort by date (oldest first)
    payment_history.sort(key=lambda x: x.issued_at, reverse=False)
    
    # Get pending invoices
    pending_invoices = Invoice.objects.filter(customer=customer, status='pending').order_by('-due_date')
    
    # Get total amount paid
    total_paid = PaymentReceipt.objects.filter(customer=customer).aggregate(total=Sum('amount_paid'))['total'] or Decimal('0')
    # Add initial payments
    for sale in sales:
        initial_receipt = Receipt.objects.filter(sale=sale).first()
        if initial_receipt:
            total_paid += initial_receipt.amount_paid or Decimal('0')
    
    context = {
        'customer': customer,
        'sales': sales,
        'total_sales': total_sales,
        'total_paid': total_paid,
        'payment_history': payment_history,
        'pending_invoices': pending_invoices,
        'profile': profile,
    }
    return render(request, 'sales/view_customer.html', context)

@login_required
def edit_customer(request, customer_id):
    """Edit customer details"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    customer = get_object_or_404(Customer, id=customer_id)
    
    if request.method == 'POST':
        from .forms import CustomerForm
        form = CustomerForm(request.POST, instance=customer)
        if form.is_valid():
            customer = form.save()
            messages.success(request, f'Customer {customer.name} updated successfully!')
            return redirect('view_customer', customer_id=customer.id)
        else:
            messages.error(request, 'Please correct the errors below.')
    else:
        from .forms import CustomerForm
        form = CustomerForm(instance=customer)
    
    context = {
        'customer': customer,
        'form': form,
        'profile': profile,
    }
    return render(request, 'sales/edit_customer.html', context)

@login_required
def create_customer(request):
    """Create a new customer"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    if request.method == 'POST':
        from .forms import CustomerForm
        form = CustomerForm(request.POST)
        if form.is_valid():
            customer = form.save()
            messages.success(request, f'Customer {customer.name} created successfully!')
            return redirect('customers')
        else:
            messages.error(request, 'Please correct the errors below.')
            # Return to customers page with form errors
            return redirect('customers')
    else:
        return redirect('customers')

@login_required
def invoices(request):
    """Invoice list and management"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    from django.db.models import Sum
    from .models import PaymentReceipt, Invoice
    
    # Date filtering and invoice number search
    date_filter = request.GET.get('date_filter', 'all')  # all, today, week, month, year, date, custom
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')
    actual_date = request.GET.get('actual_date', '')
    invoice_search = (request.GET.get('invoice_number', '') or request.GET.get('q', '')).strip()
    
    # Get all sales/invoices with date filtering
    sales = Sale.objects.filter(created_by=request.user).select_related('customer')
    
    # Invoice number search (partial match)
    if invoice_search:
        sales = sales.filter(invoice_number__icontains=invoice_search)
    
    # Apply date filter
    if date_filter == 'today':
        today = date.today()
        sales = sales.filter(sale_date__date=today)
    elif date_filter == 'week':
        week_start = date.today() - timedelta(days=7)
        sales = sales.filter(sale_date__date__gte=week_start)
    elif date_filter == 'month':
        month_start = date.today().replace(day=1)
        sales = sales.filter(sale_date__date__gte=month_start)
    elif date_filter == 'year':
        year_start = date.today().replace(month=1, day=1)
        sales = sales.filter(sale_date__date__gte=year_start)
    elif date_filter == 'date' and actual_date:
        try:
            actual_date_obj = datetime.strptime(actual_date, '%Y-%m-%d').date()
            sales = sales.filter(sale_date__date=actual_date_obj)
        except ValueError:
            pass
    elif date_filter == 'custom' and date_from and date_to:
        try:
            date_from_obj = datetime.strptime(date_from, '%Y-%m-%d').date()
            date_to_obj = datetime.strptime(date_to, '%Y-%m-%d').date()
            sales = sales.filter(sale_date__date__gte=date_from_obj, sale_date__date__lte=date_to_obj)
        except ValueError:
            pass
    
    sales = sales.order_by('-sale_date')
    
    from django.core.paginator import Paginator, PageNotAnInteger, EmptyPage
    paginator = Paginator(sales, 25)
    try:
        sales_page = paginator.page(int(request.GET.get('page', 1)))
    except (PageNotAnInteger, ValueError, EmptyPage):
        sales_page = paginator.page(1)
    
    # Calculate amount paid for each sale on current page
    sales_with_payments = []
    for sale in sales_page.object_list:
        # Get invoice if exists
        invoice = None
        try:
            invoice = sale.invoice
        except:
            pass
        
        # Calculate total payments for this invoice/sale
        # This includes: initial payment at time of sale + subsequent payments
        amount_paid = Decimal('0')
        
        # Method 1: Get initial payment from Receipt (the payment made at the time of sale)
        # This is the actual money paid by customer to sales personnel at the time of sale
        from .models import Receipt
        initial_receipt = Receipt.objects.filter(sale=sale).first()
        if initial_receipt:
            amount_paid += initial_receipt.amount_paid or Decimal('0')
        
        # Method 2: Payments directly linked to invoice (subsequent payments after sale)
        if invoice:
            payments = PaymentReceipt.objects.filter(invoice=invoice).aggregate(
                total=Sum('amount_paid')
            )
            amount_paid += payments['total'] or Decimal('0')
        
        # Method 3: If no invoice or amount from PaymentReceipts is 0, check payments by customer and invoice_number
        # This handles cases where payments were made before invoice was created or invoice link is missing
        if sale.customer:
            # Find payments where payment_reference contains the sale's invoice_number
            payments_by_invoice_number = PaymentReceipt.objects.filter(
                customer=sale.customer,
                payment_reference__icontains=sale.invoice_number
            )
            
            # If we found payments via invoice link, exclude them to avoid double counting
            if invoice:
                payments_by_invoice_number = payments_by_invoice_number.exclude(invoice=invoice)
            
            additional_payments = payments_by_invoice_number.aggregate(
                total=Sum('amount_paid')
            )
            amount_paid += additional_payments['total'] or Decimal('0')
        
        # Calculate payment status
        payment_status = 'unpaid'
        if amount_paid >= sale.total_amount:
            payment_status = 'complete'
        elif amount_paid > 0:
            payment_status = 'partial'
        
        sales_with_payments.append({
            'sale': sale,
            'invoice': invoice,
            'amount_paid': amount_paid,
            'remaining_balance': sale.total_amount - amount_paid if (invoice or sale.payment_method == 'credit') else Decimal('0'),
            'payment_status': payment_status
        })
    
    context = {
        'sales_with_payments': sales_with_payments,
        'sales_page': sales_page,
        'date_filter': date_filter,
        'date_from': date_from,
        'date_to': date_to,
        'actual_date': actual_date,
        'invoice_search': invoice_search,
        'profile': profile,
    }
    return render(request, 'sales/invoices.html', context)

@login_required
def view_invoice(request, invoice_id):
    """View a specific invoice with payment details"""
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    from django.db.models import Sum
    from decimal import Decimal
    from .models import PaymentReceipt, Invoice
    
    sale = get_object_or_404(Sale, id=invoice_id)
    sale_items = sale.items.all().select_related('product')
    
    # Get invoice if exists
    invoice = None
    try:
        invoice = sale.invoice
    except:
        pass
    
    # Calculate total amount paid for this invoice
    amount_paid = Decimal('0')
    payment_history = []
    
    # Method 1: Get initial payment from Receipt (the payment made at the time of sale)
    # This is the actual money paid by customer to sales personnel at the time of sale
    from .models import Receipt
    initial_receipt = Receipt.objects.filter(sale=sale).first()
    if initial_receipt and initial_receipt.amount_paid > 0:
        # For credit sales, the initial payment is what was paid at the time of sale
        # For cash sales, amount_paid equals total_amount (but we still want to show it)
        initial_payment = initial_receipt.amount_paid
        amount_paid += initial_payment
        
        # Create a payment history entry for the initial receipt
        # We'll create a dict-like object to represent it
        class InitialPaymentEntry:
            def __init__(self, receipt):
                self.issued_at = receipt.issued_at
                self.amount_paid = receipt.amount_paid
                self.payment_method = receipt.payment_method or sale.payment_method
                self.payment_reference = receipt.receipt_number
                self.new_balance = sale.total_amount - receipt.amount_paid if sale.payment_method == 'credit' else Decimal('0')
                self.is_initial = True
                self.receipt_id = receipt.id
        
        if initial_receipt:
            payment_history.append(InitialPaymentEntry(initial_receipt))
    
    # Method 2: Get payments directly linked to invoice (subsequent payments after sale)
    if invoice:
        payments = PaymentReceipt.objects.filter(invoice=invoice).order_by('-issued_at')
        payment_history.extend(list(payments))
        total_payments = payments.aggregate(total=Sum('amount_paid'))
        amount_paid += total_payments['total'] or Decimal('0')
    
    # Method 3: Also check payments by customer and invoice_number (in case invoice link is missing)
    if sale.customer:
        payments_by_invoice_number = PaymentReceipt.objects.filter(
            customer=sale.customer,
            payment_reference__icontains=sale.invoice_number
        )
        
        # Exclude payments already counted above
        if invoice:
            payments_by_invoice_number = payments_by_invoice_number.exclude(invoice=invoice)
        
        payments_by_invoice_number = payments_by_invoice_number.order_by('-issued_at')
        additional_payments = list(payments_by_invoice_number)
        
        # Add to payment history if not already in list (check by ID or issued_at)
        existing_payment_ids = {getattr(p, 'id', None) for p in payment_history if hasattr(p, 'id')}
        existing_payment_refs = {getattr(p, 'payment_reference', None) for p in payment_history}
        
        for payment in additional_payments:
            if payment.id not in existing_payment_ids and payment.payment_reference not in existing_payment_refs:
                payment_history.append(payment)
        
        # Add to amount_paid
        total_additional = payments_by_invoice_number.aggregate(total=Sum('amount_paid'))
        amount_paid += total_additional['total'] or Decimal('0')
    
    # Sort payment history by date (oldest first, showing initial payment first)
    payment_history.sort(key=lambda x: x.issued_at, reverse=False)
    
    remaining_balance = sale.total_amount - amount_paid if (invoice or sale.payment_method == 'credit') else Decimal('0')
    
    context = {
        'sale': sale,
        'sale_items': sale_items,
        'invoice': invoice,
        'amount_paid': amount_paid,
        'remaining_balance': remaining_balance,
        'payment_history': payment_history,
        'initial_receipt': initial_receipt if initial_receipt and initial_receipt.amount_paid > 0 else None,
        'profile': profile,
    }
    return render(request, 'sales/view_invoice.html', context)

@login_required
def cash_drawer(request):
    """Cash drawer management - redirect to drawer status"""
    from .views_cash_drawer import drawer_status
    return drawer_status(request)

@login_required
def loyalty(request):
    """Loyalty program management"""
    from django.conf import settings
    if getattr(settings, 'MINI_SHOP_MODE', True):
        messages.info(request, 'Loyalty is not used in mini shop mode.')
        return redirect('dashboard')
    profile = request.user.userprofile
    if not profile.is_sales:
        messages.error(request, "You don't have permission to access this page.")
        return redirect('dashboard')
    
    loyalty_customers = LoyaltyProgram.objects.all().select_related('customer').order_by('-points')[:50]
    
    context = {
        'loyalty_customers': loyalty_customers,
        'profile': profile,
    }
    return render(request, 'sales/loyalty.html', context)

@login_required
def process_sale(request):
    """Process a new sale via AJAX"""
    profile = request.user.userprofile
    if not profile.is_sales:
        return JsonResponse({'success': False, 'error': 'POS is for sales staff only.'}, status=403)
    if request.method == 'POST':
        # This would process the sale
        # For now, return success
        return JsonResponse({'success': True, 'invoice_id': 1})
    return JsonResponse({'success': False, 'error': 'Invalid request'})
