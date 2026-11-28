"""
Ghana POS System Utilities
Currency formatting, tax calculations, and helper functions
"""
from decimal import Decimal, ROUND_HALF_UP
from django.utils import timezone
from django.db import transaction

# Default Ghana Tax Rates (used when TaxRate records not in DB)
DEFAULT_NHIL_RATE = Decimal('0.025')  # 2.5%
DEFAULT_GETFUND_RATE = Decimal('0.025')  # 2.5%
DEFAULT_VAT_RATE = Decimal('0.125')  # 12.5%


def get_ghana_tax_rates():
    """
    Return (nhil_rate, getfund_rate, vat_rate) as decimal multipliers from DB (TaxRate).
    Only active and date-valid taxes. Falls back to defaults if no TaxRate records.
    """
    try:
        from accounting.models import TaxRate
        from datetime import date
        today = date.today()
        qs = TaxRate.objects.filter(is_active=True)
        rates = {}
        for r in qs:
            if getattr(r, 'is_valid_for_date', lambda d: True)(today):
                rates[r.code] = r.rate_decimal
        return (
            rates.get('NHIL', DEFAULT_NHIL_RATE),
            rates.get('GETFUND', DEFAULT_GETFUND_RATE),
            rates.get('VAT', DEFAULT_VAT_RATE),
        )
    except Exception:
        return (DEFAULT_NHIL_RATE, DEFAULT_GETFUND_RATE, DEFAULT_VAT_RATE)


def get_active_tax_rates_for_display():
    """
    Return list of active, date-valid TaxRate for display (name, rate_percent).
    Used for cart and receipts to show taxes from database.
    """
    try:
        from accounting.models import TaxRate
        from datetime import date
        today = date.today()
        return [
            {'code': r.code, 'name': r.name, 'rate_percent': r.rate_percent, 'rate_decimal': r.rate_decimal}
            for r in TaxRate.objects.filter(is_active=True).order_by('code')
            if getattr(r, 'is_valid_for_date', lambda d: True)(today) and r.rate_type == 'percentage'
        ]
    except Exception:
        return []


def calculate_cart_taxes_from_db(cart):
    """
    Cart taxes from accountant-defined per-business Tax rows (read-only at POS).
    Returns (nhil_amount, getfund_amount, vat_amount, total_tax, breakdown_list).
    """
    from .tax_service import compute_checkout_tax, breakdown_for_pos_cart, get_default_business

    biz = getattr(cart, 'business', None) or get_default_business()
    if not biz:
        return Decimal('0'), Decimal('0'), Decimal('0'), Decimal('0'), []
    result = compute_checkout_tax(
        business=biz,
        cart_subtotal=cart.subtotal,
        discount_amount=cart.discount_amount,
    )
    breakdown = [
        {
            'code': b.code,
            'name': b.label,
            'rate_percent': None,
            'amount': b.amount,
        }
        for b in breakdown_for_pos_cart(result)
    ]
    return result.nhil_amount, result.getfund_amount, result.vat_amount, result.tax_amount, breakdown


def format_cedi(amount):
    """
    Format amount as Ghana Cedi (GH₵)
    Example: 1234.50 -> GH₵ 1,234.50
    """
    if amount is None:
        return "GH₵ 0.00"
    
    amount = Decimal(str(amount))
    formatted = f"{amount:,.2f}"
    return f"GH₵ {formatted}"


def format_cedi_safe(amount):
    """
    Format amount as Ghana Cedi using ASCII-only (GHS) for logging/print on Windows.
    Avoids 'charmap' codec errors when GH₵ (U+20B5) is written to console.
    """
    if amount is None:
        return "GHS 0.00"
    amount = Decimal(str(amount))
    return f"GHS {amount:,.2f}"

def calculate_ghana_taxes(subtotal):
    """
    Apply default Business + accountant-configured taxes to a single exclusive subtotal.
    Returns: (nhil, getfund, vat, total_tax) — COVID lumped into vat bucket via tax_service split.
    """
    subtotal = Decimal(str(subtotal))
    try:
        from .tax_service import get_default_business, compute_checkout_tax

        biz = get_default_business()
        if biz is not None:
            res = compute_checkout_tax(
                business=biz,
                cart_subtotal=subtotal,
                discount_amount=Decimal('0'),
            )
            return res.nhil_amount, res.getfund_amount, res.vat_amount, res.tax_amount
    except Exception:
        pass
    nhil_rate, getfund_rate, vat_rate = get_ghana_tax_rates()
    nhil = (subtotal * nhil_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    getfund = (subtotal * getfund_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    vat = (subtotal * vat_rate).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
    total_tax = nhil + getfund + vat
    return nhil, getfund, vat, total_tax

def generate_invoice_number():
    """Generate sequential invoice number"""
    from .models import Sale
    today = timezone.now().date()
    prefix = f"INV-{today.strftime('%Y%m%d')}"
    
    # Get last invoice for today
    last_sale = Sale.objects.filter(
        invoice_number__startswith=prefix
    ).order_by('-invoice_number').first()
    
    if last_sale:
        try:
            last_num = int(last_sale.invoice_number.split('-')[-1])
            new_num = last_num + 1
        except (ValueError, IndexError):
            new_num = 1
    else:
        new_num = 1
    
    return f"{prefix}-{new_num:04d}"

def check_stock_availability(product, quantity, unit_type='retail', location=None):
    """
    Check if product has sufficient stock at location (movement-based).
    When location is set (e.g. POS location): use get_current_stock at that location.
    Base unit: check retail stock >= quantity.
    Bulk unit: convert to base (quantity * conversion_factor), check retail stock >= required base.
    When location is None: fallback to global stock (sum across locations) for backward compatibility.
    """
    quantity = Decimal(str(quantity))
    if location:
        available_retail = product.get_current_stock(location=location, unit_type='retail')
        if unit_type == 'bulk':
            cf = product.conversion_factor or Decimal('1')
            required_base = quantity * cf
            return available_retail >= required_base
        return available_retail >= quantity
    # No location: use product total (backward compat)
    if unit_type == 'bulk':
        return product.bulk_stock >= quantity
    return product.retail_stock >= quantity


def get_available_stock_display(product, unit_type='retail', location=None):
    """
    Available stock for display. When location is set (e.g. POS location), returns stock at that location only.
    Returns (available_qty, unit_display, location_type).
    """
    if location:
        if unit_type == 'bulk':
            qty = product.get_current_stock(location=location, unit_type='bulk')
            return (qty, product.bulk_unit or 'box', 'POS')
        qty = product.get_current_stock(location=location, unit_type='retail')
        return (qty, product.retail_unit or 'piece', 'POS')
    if unit_type == 'bulk':
        return (product.bulk_stock, product.bulk_unit or 'box', 'total')
    return (product.retail_stock, product.retail_unit or 'piece', 'total')


def get_location_with_stock(product, required_retail, prefer_location=None):
    """
    Return a location that has at least required_retail (base units) in stock for this product.
    Only considers locations with is_selling=True (POS deducts stock from selling locations only).
    If prefer_location has enough stock and is selling, return it; otherwise search selling locations.
    Returns None if no selling location has sufficient stock.
    """
    from inventory.models import Location
    if prefer_location and prefer_location.is_active and getattr(prefer_location, 'is_selling', True):
        if product.get_current_stock(location=prefer_location, unit_type='retail') >= required_retail:
            return prefer_location
    # Only deduct from active locations marked is_selling (POS sells from these; single or sub-locations)
    for loc in Location.objects.filter(is_active=True, is_selling=True).order_by('name'):
        if product.get_current_stock(location=loc, unit_type='retail') >= required_retail:
            return loc
    return None


def lock_inventory_for_cart(cart):
    """Lock inventory items in cart"""
    from .models import CartItem
    from inventory.models import Product
    
    with transaction.atomic():
        for item in cart.items.all():
            product = item.product
            if product.current_stock < item.quantity:
                raise ValueError(f"Insufficient stock for {product.name}")
            
            # Reserve stock
            item.stock_reserved = item.quantity
            item.save()
            
            # Lock cart
            cart.inventory_locked = True
            cart.locked_at = timezone.now()
            cart.save()
    
    return True

def release_inventory_locks(cart):
    """Release inventory locks for cart"""
    from .models import CartItem
    
    with transaction.atomic():
        for item in cart.items.all():
            item.stock_reserved = Decimal('0')
            item.save()
        
        cart.inventory_locked = False
        cart.save()
    
    return True

def auto_detect_return_condition(reason_code, product=None):
    """
    Auto-detect return condition based on reason code and product type
    Returns: condition string ('new', 'opened', 'damaged', 'defective', 'expired')
    """
    # Map reason codes to default conditions
    reason_to_condition = {
        'WRONG_ITEM': 'new',  # Wrong item given - usually unopened
        'PRICE_ERROR': 'new',  # Price error - item is fine
        'CUSTOMER_ERROR': 'new',  # Customer bought wrong item - usually unopened
        'STORE_ERROR': 'new',  # Staff mistake - item is fine
        'EXCHANGE': 'new',  # Exchange - item should be sellable
        'QUALITY_ISSUE': 'defective',  # Quality issue - defective
        'WRONG_ITEM': 'new',  # Wrong item - usually unopened
        'RECALL': 'defective',  # Recalled - defective
    }
    
    # Default condition based on reason
    condition = reason_to_condition.get(reason_code, 'opened')
    
    # Special rules for perishables
    if product:
        # Check if product is perishable (has expiry date)
        if hasattr(product, 'expiry_date') and product.expiry_date:
            from django.utils import timezone
            if product.expiry_date < timezone.now().date():
                return 'expired'
        
        # Check if product category suggests perishable
        if hasattr(product, 'category'):
            perishable_categories = ['dairy', 'meat', 'produce', 'bakery', 'frozen']
            if product.category and product.category.name.lower() in perishable_categories:
                # For perishables, if condition is unknown, default to 'opened' for safety
                if condition == 'new' and reason_code not in ['WRONG_ITEM', 'PRICE_ERROR', 'STORE_ERROR']:
                    condition = 'opened'
    
    return condition

def get_authorization_level(user, amount):
    """
    Determine required authorization level based on amount
    Returns: 'sales', 'supervisor', or 'manager'
    """
    from decimal import Decimal
    
    amount = Decimal(str(amount))
    
    # Sales person can process returns < GH₵ 5,000
    if amount < Decimal('5000'):
        return 'sales'
    
    # Supervisor can process returns GH₵ 5,000 - GH₵ 20,000
    elif amount < Decimal('20000'):
        return 'supervisor'
    
    # Manager required for returns >= GH₵ 20,000
    else:
        return 'manager'

def log_sales_audit(action_type, user, sale=None, description="", field_name="", old_value="", new_value="", request=None):
    """Create audit log entry for sales operations"""
    from .models import SalesAuditLog
    
    log = SalesAuditLog.objects.create(
        action_type=action_type,
        sale=sale,
        user=user,
        field_name=field_name,
        old_value=str(old_value),
        new_value=str(new_value),
        description=description,
        ip_address=request.META.get('REMOTE_ADDR') if request else None,
        user_agent=request.META.get('HTTP_USER_AGENT', '') if request else '',
    )
    
    return log

def validate_manager_pin(user, pin):
    """Validate manager PIN (placeholder - implement actual PIN system)"""
    # TODO: Implement actual PIN validation
    # For now, check if user is manager
    if hasattr(user, 'userprofile'):
        return user.userprofile.is_manager
    return False
