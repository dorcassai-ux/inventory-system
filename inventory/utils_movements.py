"""
Utility functions for creating stock movements
All stock changes MUST go through these functions to maintain data integrity
FIFO (First In First Out) principle is enforced for all stock movements
"""
from decimal import Decimal
from django.utils import timezone
from django.db import transaction
from datetime import date, timedelta
from .models import StockMovement, Product, Location, User, StockBatch
from .ids import generate_movement_id


def compute_input_vat_and_base_cost(product, cost_per_unit_including_tax, quantity, business=None):
    """
    When supplier cost includes tax: split using the same inclusive logic as POS checkout.
    Returns (net_cost_per_unit, input_vat_total, tax_lines) where tax_lines are
    CheckoutTaxLine objects for the whole movement quantity (for PurchaseTax snapshots).
    input_vat_total = sum of VAT_LIKE lines only.
    """
    try:
        from sales.tax_service import get_default_business, compute_checkout_tax, VAT_LIKE
    except Exception:
        return cost_per_unit_including_tax, Decimal('0'), []
    biz = business or get_default_business()
    q = Decimal(str(quantity or 0))
    if not biz or not biz.vat_registered or q <= 0:
        return cost_per_unit_including_tax, Decimal('0'), []
    shelf = (cost_per_unit_including_tax * q).quantize(Decimal('0.01'))
    res = compute_checkout_tax(business=biz, cart_subtotal=shelf, discount_amount=Decimal('0'))
    if not res.lines:
        return cost_per_unit_including_tax, Decimal('0'), []
    net_total = res.taxable_base
    net_per_unit = (net_total / q).quantize(Decimal('0.01'))
    input_vat_total = sum(
        (ln.amount for ln in res.lines if getattr(ln, 'category', VAT_LIKE) == VAT_LIKE),
        Decimal('0'),
    ).quantize(Decimal('0.01'))
    return net_per_unit, input_vat_total, res.lines


@transaction.atomic
def create_purchase_movement(product, quantity, unit_type='box', to_location=None, reference_type='GRN', 
                            reference_id='', created_by=None, notes='', cost_price=None, cost_includes_vat=False,
                            expiry_date=None, batch_number=None, business=None):
    """
    Create a purchase/receiving movement.
    If cost_includes_vat=True, base cost and input VAT are computed from the business tax profile;
    PurchaseTax rows store every tax component (VAT_LIKE vs other) for reporting.
    """
    from sales.tax_service import get_default_business

    entered_cost_per_unit = cost_price if cost_price is not None else (getattr(product, 'cost_price', None) or Decimal('0'))
    cost_per_unit = entered_cost_per_unit
    input_vat_amount = Decimal('0')
    purchase_tax_lines = []
    biz = business or get_default_business()
    if cost_includes_vat and cost_per_unit and quantity:
        base_cost_per_unit, input_vat_amount, purchase_tax_lines = compute_input_vat_and_base_cost(
            product, cost_per_unit, quantity, business=biz
        )
        cost_per_unit = base_cost_per_unit
    total_cost = cost_per_unit * quantity if cost_per_unit else Decimal('0')
    
    movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='purchase',
        unit_type=unit_type,
        quantity=quantity,
        from_location=None,
        to_location=to_location,
        cost_per_unit=cost_per_unit,
        total_cost=total_cost,
        input_vat_amount=input_vat_amount,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation if location is specified
    if to_location:
        stock_location, _ = product.stock_locations.get_or_create(
            location=to_location,
            defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
        )
        if unit_type == 'box':
            stock_location.quantity_bulk += quantity
            stock_location.quantity = product.convert_bulk_to_retail(stock_location.quantity_bulk)
        else:
            stock_location.quantity += quantity
            stock_location.quantity_bulk = product.convert_retail_to_bulk(stock_location.quantity)
        stock_location.last_updated_by = created_by
        stock_location.save()
    
    # Create StockBatch for FIFO tracking (always create batches for FIFO)
    # Convert quantity to retail units for batch tracking
    if unit_type == 'box':
        quantity_retail = product.convert_bulk_to_retail(quantity)
        cost_per_retail_unit = cost_per_unit / product.conversion_factor
    else:
        quantity_retail = quantity
        cost_per_retail_unit = cost_per_unit
    
    # Create batch with received date for FIFO ordering (use provided batch_number or generate)
    batch_number_val = batch_number or f"{reference_type}-{timezone.now().strftime('%Y%m%d-%H%M%S')}"
    
    # Expiry date: use provided or compute from product
    if expiry_date is not None:
        expiry_date_val = expiry_date if isinstance(expiry_date, date) else expiry_date
    elif product.has_expiry and product.shelf_life_days:
        expiry_date_val = date.today() + timedelta(days=product.shelf_life_days)
    else:
        expiry_date_val = date.today() + timedelta(days=365)  # Default 1 year if no expiry
    
    batch = StockBatch.objects.create(
        product=product,
        batch_number=batch_number_val,
        quantity=quantity_retail,
        purchase_price=cost_per_retail_unit,
        expiry_date=expiry_date_val,
        is_available=True
    )
    movement.batch = batch
    movement.save(update_fields=['batch'])

    if purchase_tax_lines and biz:
        from accounting.models import PurchaseTax

        PurchaseTax.objects.bulk_create(
            [
                PurchaseTax(
                    movement=movement,
                    business_id=biz.id,
                    tax_name=ln.name,
                    tax_rate=ln.rate,
                    tax_amount=ln.amount,
                    tax_category=getattr(ln, 'category', 'VAT_LIKE'),
                )
                for ln in purchase_tax_lines
            ]
        )

    # Auto-create/update payable from receiving, when supplier can be inferred from source document.
    # This keeps AP visible to accountants without manual duplicate entry.
    try:
        supplier_obj = None
        due_date_val = date.today()
        if reference_type == 'GRN' and reference_id:
            from .models import GoodsReceivingNote
            grn = GoodsReceivingNote.objects.select_related('purchase_order__supplier').filter(grn_number=reference_id).first()
            if grn and grn.purchase_order and grn.purchase_order.supplier:
                supplier_obj = grn.purchase_order.supplier
        elif reference_type == 'DirectReceiving' and reference_id:
            from .models import PendingDirectReceipt
            rec = PendingDirectReceipt.objects.select_related('supplier').filter(reference_id=reference_id).first()
            if rec and rec.supplier_id:
                supplier_obj = rec.supplier
            elif getattr(product, 'supplier_id', None):
                supplier_obj = product.supplier

        if supplier_obj:
            from accounting.models import Payable

            gross_total = (entered_cost_per_unit * quantity).quantize(Decimal('0.01'))
            net_total = (total_cost or Decimal('0')).quantize(Decimal('0.01'))
            payable_amount = gross_total if cost_includes_vat else net_total
            invoice_ref = reference_id or movement.movement_id
            payable, _ = Payable.objects.get_or_create(
                supplier=supplier_obj,
                invoice_number=invoice_ref,
                defaults={
                    'amount': Decimal('0'),
                    'due_date': due_date_val,
                    'paid_amount': Decimal('0'),
                    'balance': Decimal('0'),
                    'status': 'pending',
                }
            )
            payable.amount = (payable.amount or Decimal('0')) + payable_amount
            paid = payable.paid_amount or Decimal('0')
            payable.balance = payable.amount - paid
            payable.update_status()
    except Exception:
        # Do not block stock receiving if AP auto-link fails.
        pass
    
    # Check for cost price variance (if product already has batches)
    if product.batches.filter(is_available=True).count() > 1:
        cost_per_bulk = cost_per_unit if unit_type == 'box' else (cost_per_unit * product.conversion_factor)
        variance, is_significant = product.get_cost_price_variance(cost_per_bulk, unit_type='bulk')
        
        if is_significant:
            # Log significant price change (can be used for alerts)
            import logging
            logger = logging.getLogger(__name__)
            logger.info(
                f'Cost price variance detected for {product.name}: '
                f'New: GH₵{cost_per_bulk:.2f}, Average: GH₵{product.get_average_cost_price():.2f}, '
                f'Variance: {variance:.1f}%'
            )
    
    # Optionally update product cost_price to latest or average
    # Strategy: Update to latest cost price (can be changed to average if preferred)
    # Only update if cost_price_set is True (product already has a cost price)
    if product.cost_price_set:
        # Option 1: Update to latest cost price
        latest_cost = product.get_latest_cost_price(unit_type='bulk')
        if latest_cost != product.cost_price:
            # Update but keep a note that it's the latest price
            product.cost_price = latest_cost
        
        # Option 2: Update to average cost price (uncomment if preferred)
        # avg_cost = product.get_average_cost_price(unit_type='bulk')
        # product.cost_price = avg_cost
    
    # Update cached product.current_stock
    product.current_stock = product.get_current_stock()
    product.save(update_fields=['current_stock'])
    
    return movement


@transaction.atomic
def create_sale_movement(product, quantity, unit_type, sale_type, from_location=None, reference_type='Sale',
                         reference_id='', created_by=None, notes=''):
    """
    Create a sale movement (wholesale or retail)
    
    Args:
        product: Product instance
        quantity: Quantity sold
        unit_type: 'box' or 'piece'
        sale_type: 'wholesale', 'retail_piece', or 'retail_box'
        from_location: Location where stock is sold from
        reference_type: Type of reference (e.g., 'Sale')
        reference_id: ID of related record
        created_by: User who created this movement
        notes: Additional notes
    
    Returns:
        StockMovement instance
    """
    movement_type_map = {
        'wholesale': 'sale_wholesale',
        'retail_piece': 'sale_retail_piece',
        'retail_box': 'sale_retail_box',
    }
    
    # Convert quantity to retail units for FIFO batch consumption
    if unit_type == 'box':
        quantity_retail = product.convert_bulk_to_retail(quantity)
    else:
        quantity_retail = quantity
    
    # FIFO: Consume from oldest batches first (ordered by received_date, then expiry_date)
    remaining_to_consume = quantity_retail
    
    available_batches = StockBatch.objects.filter(
        product=product,
        is_available=True,
        quantity__gt=0
    ).order_by('received_date', 'expiry_date')

    consumed_cost_total = Decimal('0')
    
    for batch in available_batches:
        if remaining_to_consume <= 0:
            break
        
        if batch.quantity >= remaining_to_consume:
            # Batch has enough, consume from it
            consume_qty = remaining_to_consume
            batch.quantity -= remaining_to_consume
            remaining_to_consume = Decimal('0')
        else:
            # Consume entire batch, move to next
            consume_qty = batch.quantity
            remaining_to_consume -= consume_qty
            batch.quantity = Decimal('0')
        consumed_cost_total += (consume_qty * (batch.purchase_price or Decimal('0')))
        
        # Mark batch as unavailable if quantity is 0
        if batch.quantity <= Decimal('0.01'):  # Allow small rounding differences
            batch.is_available = False
            batch.quantity = Decimal('0')
        
        batch.save()
    
    if remaining_to_consume > Decimal('0.01'):
        # This shouldn't happen if stock validation is working, but log it
        import logging
        logger = logging.getLogger(__name__)
        logger.warning(f'FIFO: Insufficient batches for {product.name}. Remaining: {remaining_to_consume}')

    qty_for_cost = Decimal(str(quantity or 0))
    if qty_for_cost > 0:
        cost_per_unit = (consumed_cost_total / qty_for_cost).quantize(Decimal('0.0001'))
    else:
        cost_per_unit = Decimal('0')
    total_cost = consumed_cost_total.quantize(Decimal('0.01'))

    movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type=movement_type_map.get(sale_type, 'sale_retail_piece'),
        unit_type=unit_type,
        quantity=quantity,
        from_location=from_location,
        to_location=None,  # Sales have no to_location
        cost_per_unit=cost_per_unit,
        total_cost=total_cost,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation if location is specified
    if from_location:
        stock_location = product.stock_locations.filter(location=from_location).first()
        if stock_location:
            if unit_type == 'box':
                stock_location.quantity_bulk -= quantity
                stock_location.quantity = product.convert_bulk_to_retail(stock_location.quantity_bulk)
            else:
                stock_location.quantity -= quantity
                stock_location.quantity_bulk = product.convert_retail_to_bulk(stock_location.quantity)
            stock_location.last_updated_by = created_by
            stock_location.save()
    
    # Update cached product.current_stock
    product.current_stock = product.get_current_stock()
    product.save(update_fields=['current_stock'])
    
    return movement


@transaction.atomic
def create_transfer_movement(product, quantity, unit_type, from_location, to_location, reference_type='Transfer',
                            reference_id='', created_by=None, notes=''):
    """
    Create a transfer movement (location to location)
    
    Args:
        product: Product instance
        quantity: Quantity to transfer
        unit_type: 'box' or 'piece'
        from_location: Source location
        to_location: Destination location
        reference_type: Type of reference (e.g., 'BreakBulk')
        reference_id: ID of related record
        created_by: User who created this movement
        notes: Additional notes
    
    Returns:
        StockMovement instance
    """
    movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='transfer',
        unit_type=unit_type,
        quantity=quantity,
        from_location=from_location,
        to_location=to_location,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation for both locations
    # From location
    from_stock, _ = product.stock_locations.get_or_create(
        location=from_location,
        defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
    )
    if unit_type == 'box':
        from_stock.quantity_bulk -= quantity
        from_stock.quantity = product.convert_bulk_to_retail(from_stock.quantity_bulk)
    else:
        from_stock.quantity -= quantity
        from_stock.quantity_bulk = product.convert_retail_to_bulk(from_stock.quantity)
    from_stock.last_updated_by = created_by
    from_stock.save()
    
    # To location
    to_stock, _ = product.stock_locations.get_or_create(
        location=to_location,
        defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
    )
    if unit_type == 'box':
        to_stock.quantity_bulk += quantity
        to_stock.quantity = product.convert_bulk_to_retail(to_stock.quantity_bulk)
    else:
        to_stock.quantity += quantity
        to_stock.quantity_bulk = product.convert_retail_to_bulk(to_stock.quantity)
    to_stock.last_updated_by = created_by
    to_stock.save()
    
    return movement


@transaction.atomic
def create_open_box_movement(product, quantity_boxes, from_location, to_location, reference_type='OpenBox',
                             reference_id='', created_by=None, notes=''):
    """
    Create an open box movement (converts boxes to pieces)
    
    Args:
        product: Product instance
        quantity_boxes: Number of boxes to open
        from_location: Location where boxes are (warehouse)
        to_location: Location where pieces go (shop floor)
        reference_type: Type of reference
        reference_id: ID of related record
        created_by: User who created this movement
        notes: Additional notes
    
    Returns:
        Tuple of (box_out_movement, pieces_in_movement)
    """
    quantity_pieces = product.convert_bulk_to_retail(quantity_boxes)
    
    # Outgoing movement (boxes)
    box_movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='open_box',
        unit_type='box',
        quantity=quantity_boxes,
        from_location=from_location,
        to_location=None,  # Boxes are consumed
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Incoming movement (pieces)
    piece_movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='open_box',
        unit_type='piece',
        quantity=quantity_pieces,
        from_location=None,  # Pieces are created
        to_location=to_location,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation
    # From location (boxes removed)
    from_stock = product.stock_locations.filter(location=from_location).first()
    if from_stock:
        from_stock.quantity_bulk -= quantity_boxes
        from_stock.quantity = product.convert_bulk_to_retail(from_stock.quantity_bulk)
        from_stock.last_updated_by = created_by
        from_stock.save()
    
    # To location (pieces added)
    to_stock, _ = product.stock_locations.get_or_create(
        location=to_location,
        defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
    )
    to_stock.quantity += quantity_pieces
    to_stock.quantity_bulk = product.convert_retail_to_bulk(to_stock.quantity)
    to_stock.last_updated_by = created_by
    to_stock.save()
    
    # Update cached product.current_stock
    product.current_stock = product.get_current_stock()
    product.save(update_fields=['current_stock'])
    
    return box_movement, piece_movement


@transaction.atomic
def create_adjustment_movement(product, quantity, unit_type, adjustment_type, location=None, reference_type='Adjustment',
                              reference_id='', created_by=None, notes=''):
    """
    Create a stock adjustment movement
    
    Args:
        product: Product instance
        quantity: Adjustment quantity (positive to add, negative to remove)
        unit_type: 'box' or 'piece'
        adjustment_type: Type of adjustment ('damage', 'theft', 'correction', etc.)
        location: Location where adjustment occurs (None for total stock)
        reference_type: Type of reference
        reference_id: ID of related record
        created_by: User who created this movement
        notes: Additional notes
    
    Returns:
        StockMovement instance
    """
    qty = abs(Decimal(str(quantity or 0)))
    is_add = Decimal(str(quantity or 0)) >= 0

    movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='adjustment',
        unit_type=unit_type,
        quantity=qty,
        from_location=None if is_add else location,
        to_location=location if is_add else None,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation if location is specified
    if location:
        stock_location, _ = product.stock_locations.get_or_create(
            location=location,
            defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
        )
        signed_qty = qty if is_add else -qty
        if unit_type == 'box':
            stock_location.quantity_bulk += signed_qty
            stock_location.quantity = product.convert_bulk_to_retail(stock_location.quantity_bulk)
        else:
            stock_location.quantity += signed_qty
            stock_location.quantity_bulk = product.convert_retail_to_bulk(stock_location.quantity)
        stock_location.last_updated_by = created_by
        stock_location.save()
    
    # Update cached product.current_stock
    product.current_stock = product.get_current_stock()
    product.save(update_fields=['current_stock'])
    
    return movement


@transaction.atomic
def create_return_movement(product, quantity, unit_type, to_location, reference_type='Return',
                           reference_id='', created_by=None, notes=''):
    """
    Create a return movement (customer returns product)
    
    Args:
        product: Product instance
        quantity: Quantity returned
        unit_type: 'box' or 'piece'
        to_location: Location where returned stock goes
        reference_type: Type of reference (e.g., 'Return')
        reference_id: ID of related record
        created_by: User who created this movement
        notes: Additional notes
    
    Returns:
        StockMovement instance
    """
    movement = StockMovement.objects.create(
        movement_id=generate_movement_id(),
        product=product,
        movement_type='return',
        unit_type=unit_type,
        quantity=quantity,
        from_location=None,  # Returns have no from_location
        to_location=to_location,
        reference_type=reference_type,
        reference_id=reference_id,
        created_by=created_by,
        notes=notes
    )
    
    # Update cached StockLocation
    if to_location:
        stock_location, _ = product.stock_locations.get_or_create(
            location=to_location,
            defaults={'quantity': Decimal('0'), 'quantity_bulk': Decimal('0')}
        )
        if unit_type == 'box':
            stock_location.quantity_bulk += quantity
            stock_location.quantity = product.convert_bulk_to_retail(stock_location.quantity_bulk)
        else:
            stock_location.quantity += quantity
            stock_location.quantity_bulk = product.convert_retail_to_bulk(stock_location.quantity)
        stock_location.last_updated_by = created_by
        stock_location.save()
    
    # Update cached product.current_stock
    product.current_stock = product.get_current_stock()
    product.save(update_fields=['current_stock'])
    
    return movement
