from typing import TYPE_CHECKING

from django.db import models
from django.core.validators import MinValueValidator
from decimal import Decimal
from django.contrib.auth.models import User

if TYPE_CHECKING:
    from django.db.models.manager import RelatedManager
    from accounting.models import PurchaseTax
    from typing import Union

class Unit(models.Model):
    """Base and selling units. Selling units have conversion_factor to their base_unit."""
    UNIT_TYPES = [
        ('base', 'Base'),
        ('selling', 'Selling'),
    ]
    name = models.CharField(max_length=50, unique=True)
    type = models.CharField(max_length=20, choices=UNIT_TYPES, default='base')
    conversion_factor = models.DecimalField(
        max_digits=12, decimal_places=4, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0.0001'))],
        help_text='For selling: how many base units = 1 of this unit (e.g. 10 = 1 carton = 10 kg)'
    )
    base_unit = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True, related_name='selling_units'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Category(models.Model):
    """Admin-configured category tree; parent_id nullable for root; unlimited subcategories."""
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    parent = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True, related_name='children',
        help_text='Null for main categories; set for subcategories'
    )
    category_code = models.CharField(max_length=20, blank=True, help_text='Short code for SKU (e.g. CHK, BEV)')
    batch_tracking_enabled = models.BooleanField(default=False, help_text='Require batch/lot and expiry for this category')
    sku_pattern = models.CharField(max_length=200, blank=True,
                                   help_text='e.g. {category_code}-{cut_code}-{weight_code}')
    base_unit = models.ForeignKey(
        Unit, on_delete=models.SET_NULL, null=True, blank=True, related_name='categories_using_as_base'
    )
    is_active = models.BooleanField(default=True, help_text='Inactive categories are hidden from product selection')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        verbose_name_plural = "Categories"
        ordering = ['name']
    
    def __str__(self):
        return self.name
    
    @property
    def code(self):
        """Alias for category_code (spec uses 'code')."""
        return self.category_code or ''

class Supplier(models.Model):
    supplier_number = models.CharField(max_length=50, unique=True, blank=True, null=True, help_text='Unique supplier code/number')
    name = models.CharField(max_length=200)
    contact_person = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    alternate_phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    payment_terms = models.CharField(max_length=100, blank=True)
    rating = models.DecimalField(max_digits=3, decimal_places=2, default=0)  # 0-5
    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name

    if TYPE_CHECKING:
        purchaseorder_set: RelatedManager['PurchaseOrder']
        on_time_rate: Union[Decimal, float, int]
        total_orders: int
        total_spent: Decimal


class Attribute(models.Model):
    """Attribute per category: name, control type, value type, required, display order."""
    ATTR_TYPES = [
        ('text', 'Textbox'),
        ('dropdown', 'Dropdown'),
        ('radio', 'Radio'),
        ('date', 'Date'),
        ('year', 'Year'),
        ('checkbox', 'Checkbox'),
        ('number', 'Number'),
        ('boolean', 'Yes/No'),
    ]
    VALUE_TYPES = [
        ('mixed', 'Mixed (letters, digits, symbols)'),
        ('digits_only', 'Digits only'),
        ('numbers_only', 'Numbers only (including decimals)'),
        ('letters_only', 'Letters only'),
        ('alphanumeric', 'Letters and digits only'),
    ]
    name = models.CharField(max_length=100)
    type = models.CharField(max_length=20, choices=ATTR_TYPES, default='text')
    value_type = models.CharField(
        max_length=20, choices=VALUE_TYPES, default='mixed',
        help_text='What values this attribute accepts'
    )
    category = models.ForeignKey(
        Category, on_delete=models.CASCADE, null=True, blank=True, related_name='attributes'
    )
    display_order = models.PositiveIntegerField(default=0)
    is_required = models.BooleanField(default=False)
    parent_attribute = models.ForeignKey(
        'self', on_delete=models.CASCADE, null=True, blank=True, related_name='child_attributes'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['category', 'display_order', 'name']
    
    def __str__(self):
        return self.name
    
    @property
    def required(self):
        return self.is_required


class AttributeOption(models.Model):
    """Dropdown options: value, code (for SKU); parent_option for dependency (child options filtered by parent)."""
    attribute = models.ForeignKey(Attribute, on_delete=models.CASCADE, related_name='options')
    value = models.CharField(max_length=200)
    short_code = models.CharField(max_length=20, blank=True, help_text='Code for SKU (e.g. BRS=Breast, THI=Thigh)')
    parent_option = models.ForeignKey('self', on_delete=models.CASCADE, null=True, blank=True, related_name='children')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['attribute', 'value']
        unique_together = [['attribute', 'value']]
    
    def __str__(self):
        return f"{self.attribute.name}: {self.value}"
    
    @property
    def code(self):
        return self.short_code or ''


class CategoryAttributeMapping(models.Model):
    """Maps attributes to categories with display order."""
    category = models.ForeignKey(Category, on_delete=models.CASCADE, related_name='attribute_mappings')
    attribute = models.ForeignKey(Attribute, on_delete=models.CASCADE, related_name='category_mappings')
    display_order = models.PositiveIntegerField(default=0)
    
    class Meta:
        ordering = ['category', 'display_order', 'attribute']
        unique_together = [['category', 'attribute']]
    
    def __str__(self):
        return f"{self.category.name} - {self.attribute.name}"


class Product(models.Model):
    # Retail/Base Unit Choices (smallest sellable unit)
    RETAIL_UNIT_CHOICES = [
        ('piece', 'Piece'),
        ('packet', 'Packet'),
        ('pack', 'Pack'),
        ('bottle', 'Bottle'),
        ('can', 'Can'),
        ('g', 'Gram'),
        ('kg', 'Kilogram'),
        ('ml', 'Milliliter'),
        ('liter', 'Liter'),
        ('box_small', 'Small Box'),
        ('sachet', 'Sachet'),
    ]
    
    # Bulk Unit Choices (packaging unit from supplier)
    BULK_UNIT_CHOICES = [
        ('box', 'Box'),
        ('carton', 'Carton'),
        ('case', 'Case'),
        ('crate', 'Crate'),
        ('sack', 'Sack'),
        ('pallet', 'Pallet'),
        ('drum', 'Drum'),
        ('bag', 'Bag'),
    ]
    
    name = models.CharField(max_length=200)
    sku = models.CharField(max_length=100, unique=True, blank=True, null=True, help_text="Stock Keeping Unit")
    barcode = models.CharField(max_length=50, unique=True, blank=True, null=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT)
    base_unit = models.ForeignKey(Unit, on_delete=models.PROTECT, null=True, blank=True,
                                  related_name='products_as_base', help_text='Base unit for inventory; null = use legacy retail_unit')
    attributes_json = models.JSONField(default=dict, blank=True,
                                       help_text='Category attribute values e.g. {"brand_code":"COC","model_code":"500"}')
    custom_attributes_json = models.JSONField(
        default=list,
        blank=True,
        help_text='Per-product custom attributes: [{"name":"...","value":"..."}, ...] (not from global catalog)',
    )
    subcategory = models.CharField(max_length=100, blank=True, help_text="Subcategory (e.g., Noodles, Rice, Snacks)")
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True)
    brand = models.CharField(max_length=100, blank=True, help_text="Brand/Manufacturer")
    description = models.TextField(blank=True)
    
    # Dual Unit Configuration
    retail_unit = models.CharField(max_length=20, choices=RETAIL_UNIT_CHOICES, default='piece', 
                                   help_text="Smallest sellable unit (packet, piece, etc.)")
    bulk_unit = models.CharField(max_length=20, choices=BULK_UNIT_CHOICES, default='box',
                                 help_text="Packaging unit from supplier (box, carton, etc.)")
    conversion_factor = models.DecimalField(max_digits=10, decimal_places=3, default=1,
                                            validators=[MinValueValidator(Decimal('0.001'))],
                                            help_text="How many retail units in 1 bulk unit (e.g., 20 = 1 box = 20 packets)")
    
    # Triple Pricing Structure (optional at upload; can be set later)
    cost_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, default=0,
                                     help_text="Price per bulk unit from supplier (optional at creation)")
    wholesale_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, default=0,
                                          help_text="Selling price per bulk unit to wholesale customers")
    retail_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True, default=0,
                                       help_text="Selling price per retail/base unit to retail customers")
    wholesale_min_quantity = models.PositiveIntegerField(default=1,
                                                          help_text="Minimum bulk units required for wholesale pricing")
    
    # Stock tracking (in retail units - DEPRECATED: Use get_current_stock() which calculates from movements)
    # Kept for backward compatibility and as a cache - should be updated via signals or periodic tasks
    current_stock = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                        help_text="Total stock in retail units (cached - use get_current_stock() for accurate value)")
    min_stock_level = models.DecimalField(max_digits=10, decimal_places=3, default=10,
                                          help_text="Minimum stock level in retail units")
    max_stock_level = models.DecimalField(max_digits=10, decimal_places=3, default=100,
                                          help_text="Maximum stock capacity in retail units")
    reorder_point = models.DecimalField(max_digits=10, decimal_places=3, default=20,
                                        help_text="Reorder point in bulk units")
    retail_stock_target = models.DecimalField(max_digits=10, decimal_places=3, default=0, null=True, blank=True,
                                               help_text="Target number of boxes to keep on retail shelves (in bulk units)")
    
    # Warehouse stock levels (in bulk units)
    min_warehouse_boxes = models.DecimalField(max_digits=10, decimal_places=3, default=10,
                                               help_text="Minimum boxes to keep in warehouse (when to reorder)")
    max_warehouse_boxes = models.DecimalField(max_digits=10, decimal_places=3, default=100,
                                               help_text="Maximum boxes warehouse can hold (capacity limit)")
    
    # Shelf stock levels (in retail units/pieces)
    min_shelf_pieces = models.DecimalField(max_digits=10, decimal_places=3, default=50,
                                           help_text="Minimum pieces to keep on shelf (when shelf needs restocking)")
    max_shelf_pieces = models.DecimalField(max_digits=10, decimal_places=3, default=200,
                                           help_text="Maximum pieces shelf can hold (shelf capacity)")
    
    # Inventory tracking settings (product-level; influence stock receiving)
    track_batch = models.BooleanField(default=False, help_text='Require batch/lot number when receiving stock')
    track_expiry = models.BooleanField(default=False, help_text='Require expiry date when receiving stock')
    allow_serial = models.BooleanField(default=False, help_text='Allow serial number tracking')
    reorder_level = models.PositiveIntegerField(null=True, blank=True, help_text='Reorder when stock falls below this (in base unit)')
    allow_negative_stock = models.BooleanField(default=False, help_text='Allow stock to go negative')
    # Legacy expiry flag (kept for compatibility; prefer track_expiry)
    has_expiry = models.BooleanField(default=False, help_text="Does this product have expiry date?")
    shelf_life_days = models.PositiveIntegerField(null=True, blank=True,
                                                   help_text="Shelf life in days (if applicable)")
    requires_refrigeration = models.BooleanField(default=False, help_text="Requires refrigeration")
    
    # Product Status Workflow: received (needs pricing) → priced (received and priced) → shelved
    PRODUCT_STATUS_CHOICES = [
        ('received_setup', 'Received (Needs setup)'),
        ('received', 'Received (Needs Pricing)'),
        ('priced', 'Received and Priced'),
        ('shelved', 'Shelved (Available for Sale)'),
        ('active', 'Active (In Stock)'),  # Legacy status - maps to 'shelved'
    ]
    product_status = models.CharField(
        max_length=20,
        choices=PRODUCT_STATUS_CHOICES,
        default='received',
        help_text="Product workflow status: received_setup → received → priced → shelved"
    )
    cost_price_set = models.BooleanField(default=False, help_text="Cost price has been set")
    selling_price_set = models.BooleanField(default=False, help_text="Selling prices (wholesale/retail) have been set")
    
    is_active = models.BooleanField(default=True)
    is_sellable = models.BooleanField(default=True, help_text='Available for sale at POS')
    is_discontinued = models.BooleanField(default=False, help_text='Product discontinued')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['sku']),
            models.Index(fields=['barcode']),
            models.Index(fields=['category', 'is_active']),
        ]
    
    def __str__(self):
        return f"{self.name} ({self.retail_unit})"
    
    @property
    def unit(self):
        """Backward compatibility - returns retail_unit"""
        return self.retail_unit

    def get_base_unit_display(self):
        """Display name for base unit: user-selected Unit name if set, else legacy retail_unit label."""
        if self.base_unit_id and self.base_unit:
            return self.base_unit.name
        return self.get_retail_unit_display()
    
    @property
    def bulk_stock(self):
        """Current stock in bulk units (calculated from movements)"""
        return self.get_current_stock(unit_type='bulk')
    
    @property
    def retail_stock(self):
        """Current stock in retail units (calculated from movements)"""
        return self.get_current_stock(unit_type='retail')
    
    @property
    def cost_per_base_unit(self):
        """Cost per base/retail unit. Cost is stored per bulk; base = cost_bulk / conversion_factor."""
        cost_bulk = self.cost_price or Decimal('0')
        if self.conversion_factor and self.conversion_factor > 0:
            return (cost_bulk / self.conversion_factor).quantize(Decimal('0.01'))
        return cost_bulk
    
    @property
    def cost_per_bulk_unit(self):
        """Cost per bulk unit (as stored on product)."""
        return self.cost_price or Decimal('0')
    
    def get_total_inventory_value(self, location=None):
        """
        Total inventory value = Base Qty × Cost per Base (equivalent to Bulk Qty × Cost per Bulk).
        """
        base_qty = self.get_current_stock(location=location, unit_type='retail')
        return (base_qty * self.cost_per_base_unit).quantize(Decimal('0.01'))
    
    def get_current_stock(self, location=None, unit_type='retail'):
        """
        Calculate current stock from movements (source of truth).
        All quantities are normalized to base (retail) units before summing, since
        movements may be stored in 'box' or 'piece' (conversion_factor = pieces per box).
        
        Args:
            location: Location instance or None for total stock
            unit_type: 'retail' (pieces) or 'bulk' (boxes)
        
        Returns:
            Decimal: Current stock in specified unit
        """
        from django.db.models import Sum, Q
        
        movements = self.stock_movements.filter(is_reversed=False)
        cf = self.conversion_factor or Decimal('1')
        if cf <= 0:
            cf = Decimal('1')

        def _to_retail(qty_piece, qty_box):
            return (qty_piece or Decimal('0')) + (qty_box or Decimal('0')) * cf

        if location:
            # Stock at specific location: normalize box and piece movements to retail
            in_piece = movements.filter(to_location=location, unit_type='piece').aggregate(
                total=Sum('quantity'))['total'] or Decimal('0')
            in_box = movements.filter(to_location=location, unit_type='box').aggregate(
                total=Sum('quantity'))['total'] or Decimal('0')
            out_piece = movements.filter(from_location=location, unit_type='piece').aggregate(
                total=Sum('quantity'))['total'] or Decimal('0')
            out_box = movements.filter(from_location=location, unit_type='box').aggregate(
                total=Sum('quantity'))['total'] or Decimal('0')
            stock = _to_retail(in_piece, in_box) - _to_retail(out_piece, out_box)
        else:
            # Total stock: same normalization by unit_type for each movement type set
            def _agg_piece_box(queryset):
                p = queryset.filter(unit_type='piece').aggregate(total=Sum('quantity'))['total'] or Decimal('0')
                b = queryset.filter(unit_type='box').aggregate(total=Sum('quantity'))['total'] or Decimal('0')
                return _to_retail(p, b)
            incoming = _agg_piece_box(movements.filter(movement_type__in=['purchase', 'return']))
            outgoing = _agg_piece_box(movements.filter(
                movement_type__in=['sale_wholesale', 'sale_retail_piece', 'sale_retail_box', 'damage']))
            adjustments = _agg_piece_box(movements.filter(movement_type='adjustment'))
            # Transfers: for total stock we don't sum transfers (they move between locations)
            stock = incoming - outgoing + adjustments
        
        if unit_type == 'bulk' and cf > 0:
            return stock / cf
        return stock
    
    def get_average_cost_price(self, unit_type='bulk'):
        """
        Calculate weighted average cost price from all available batches
        Average Cost = Sum(quantity × price) / Sum(quantity)
        """
        from django.db.models import Sum
        
        available_batches = self.batches.filter(is_available=True, quantity__gt=0)
        
        if not available_batches.exists():
            return self.cost_price or Decimal('0')  # Return product's cost_price if no batches
        
        total_value = Decimal('0')
        total_quantity = Decimal('0')
        
        for batch in available_batches:
            if unit_type == 'bulk':
                # Convert batch quantity (retail) to bulk units
                batch_quantity_bulk = batch.quantity / self.conversion_factor if self.conversion_factor > 0 else Decimal('0')
                batch_price_bulk = batch.purchase_price * self.conversion_factor
                total_value += batch_quantity_bulk * batch_price_bulk
                total_quantity += batch_quantity_bulk
            else:
                # Retail units
                total_value += batch.quantity * batch.purchase_price
                total_quantity += batch.quantity
        
        if total_quantity > 0:
            return total_value / total_quantity
        return self.cost_price or Decimal('0')
    
    def get_latest_cost_price(self, unit_type='bulk'):
        """
        Get the most recent cost price from the latest batch
        """
        latest_batch = self.batches.filter(is_available=True).order_by('-received_date').first()
        
        if latest_batch:
            if unit_type == 'bulk':
                return latest_batch.purchase_price * self.conversion_factor
            else:
                return latest_batch.purchase_price
        
        return self.cost_price or Decimal('0')
    
    def get_cost_price_variance(self, new_cost_price, unit_type='bulk'):
        """
        Calculate percentage variance between new cost price and current average
        Returns: (variance_percentage, is_significant)
        """
        current_avg = self.get_average_cost_price(unit_type=unit_type)
        
        if current_avg == 0:
            return (Decimal('100'), True)  # 100% change if no previous cost
        
        variance = ((new_cost_price - current_avg) / current_avg) * 100
        is_significant = abs(variance) >= 10  # 10% threshold
        
        return (variance, is_significant)
    
    def get_inventory_value(self, location=None):
        """
        Calculate inventory value at cost price (ALWAYS at cost - never selling price)
        Inventory Value = (boxes × cost_per_box) + (pieces × cost_per_piece)
        Uses FIFO costing: value based on actual batch costs
        """
        from django.db.models import Sum, Q
        
        # Calculate value from available batches (FIFO-based)
        available_batches = self.batches.filter(is_available=True, quantity__gt=0)
        total_value = Decimal('0')
        
        for batch in available_batches:
            # Value = quantity × purchase_price (already in retail units)
            total_value += batch.quantity * batch.purchase_price
        
        return total_value
    
    def get_inventory_value_legacy(self, location=None):
        """
        Legacy method: Calculate inventory value from movements
        Kept for backward compatibility
        """
        from django.db.models import Sum, Q
        
        movements = self.stock_movements.filter(is_reversed=False)
        
        if location:
            # Value at specific location
            incoming_value = movements.filter(
                to_location=location
            ).aggregate(total=Sum('total_cost'))['total'] or Decimal('0')
            
            outgoing_value = movements.filter(
                from_location=location
            ).aggregate(total=Sum('total_cost'))['total'] or Decimal('0')
            
            return incoming_value - outgoing_value
        else:
            # Total inventory value
            incoming_value = movements.filter(
                movement_type__in=['purchase', 'return']
            ).aggregate(total=Sum('total_cost'))['total'] or Decimal('0')
            
            outgoing_value = movements.filter(
                movement_type__in=['sale_wholesale', 'sale_retail_piece', 'sale_retail_box', 'damage']
            ).aggregate(total=Sum('total_cost'))['total'] or Decimal('0')
            
            # Adjustments affect value
            adjustment_value = movements.filter(
                movement_type='adjustment'
            ).aggregate(total=Sum('total_cost'))['total'] or Decimal('0')
            
            return incoming_value - outgoing_value + adjustment_value
    
    def get_warehouse_stock(self):
        """Get total stock in warehouse locations (calculated from movements)"""
        from django.db.models import Sum, Q
        warehouse_locations = Location.objects.filter(location_type__in=['warehouse', 'cold_storage', 'frozen', 'dry_storage'])
        
        total_boxes = Decimal('0')
        total_pieces = Decimal('0')
        
        for location in warehouse_locations:
            # Get stock at this location from movements
            movements = self.stock_movements.filter(is_reversed=False)
            
            incoming_boxes = movements.filter(
                to_location=location,
                unit_type='box'
            ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
            
            outgoing_boxes = movements.filter(
                from_location=location,
                unit_type='box'
            ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
            
            incoming_pieces = movements.filter(
                to_location=location,
                unit_type='piece'
            ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
            
            outgoing_pieces = movements.filter(
                from_location=location,
                unit_type='piece'
            ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
            
            total_boxes += (incoming_boxes - outgoing_boxes)
            total_pieces += (incoming_pieces - outgoing_pieces)
        
        # Convert pieces to boxes equivalent
        if self.conversion_factor > 0:
            total_boxes += total_pieces / self.conversion_factor
        
        return {
            'boxes': total_boxes,
            'pieces': total_pieces,
            'boxes_equivalent': total_boxes
        }
    
    def get_shelf_stock(self):
        """Get total stock on shop floor/shelves (calculated from movements)"""
        shelf_locations = Location.objects.filter(location_type='shop_floor')
        
        total_pieces = Decimal('0')
        
        for location in shelf_locations:
            total_pieces += self.get_current_stock(location=location, unit_type='retail')
        
        total_boxes_equivalent = total_pieces / self.conversion_factor if self.conversion_factor > 0 else Decimal('0')
        return {
            'pieces': total_pieces,
            'boxes_equivalent': total_boxes_equivalent
        }
    
    def is_warehouse_low_stock(self):
        """Check if warehouse stock is below minimum (from movements). Returns False if no min set."""
        if self.min_warehouse_boxes is None:
            return False
        warehouse_stock = self.get_warehouse_stock()
        return warehouse_stock['boxes'] < self.min_warehouse_boxes
    
    def is_shelf_low_stock(self):
        """Check if shelf stock is below minimum (from movements). Returns False if no min set."""
        if self.min_shelf_pieces is None:
            return False
        shelf_stock = self.get_shelf_stock()
        return shelf_stock['pieces'] < self.min_shelf_pieces
    
    @property
    def wholesale_margin_percentage(self):
        """Wholesale margin percentage (pricing optional at creation)"""
        cost = self.cost_price or Decimal('0')
        wholesale = self.wholesale_price or Decimal('0')
        if cost and cost > 0:
            return ((wholesale - cost) / cost) * 100
        return Decimal('0')
    
    @property
    def retail_margin_percentage(self):
        """Retail margin percentage per bulk unit equivalent"""
        cost = self.cost_price or Decimal('0')
        retail = self.retail_price or Decimal('0')
        if cost and cost > 0 and self.conversion_factor and self.conversion_factor > 0:
            retail_per_bulk = retail * self.conversion_factor
            return ((retail_per_bulk - cost) / cost) * 100
        return Decimal('0')
    
    @property
    def retail_price_per_bulk_equivalent(self):
        """Retail price equivalent for 1 bulk unit"""
        return (self.retail_price or Decimal('0')) * (self.conversion_factor or 1)
    
    def convert_bulk_to_retail(self, bulk_quantity):
        """Convert bulk units to retail units"""
        return bulk_quantity * self.conversion_factor
    
    def convert_retail_to_bulk(self, retail_quantity):
        """Convert retail units to bulk units"""
        if self.conversion_factor > 0:
            return retail_quantity / self.conversion_factor
        return Decimal('0')
    
    def is_low_stock(self):
        """Check if stock is below minimum level (checks both warehouse and shelf)"""
        return self.is_warehouse_low_stock() or self.is_shelf_low_stock()
    
    @property
    def is_base_below_min(self):
        """True if base unit (retail) stock is below minimum. Used for red highlight."""
        if self.min_shelf_pieces is None:
            return False
        return self.retail_stock < self.min_shelf_pieces
    
    @property
    def is_bulk_below_min(self):
        """True if bulk unit stock is below minimum. Used for orange highlight."""
        if self.min_warehouse_boxes is None:
            return False
        return self.bulk_stock < self.min_warehouse_boxes

    def is_low_stock_at_location(self, location):
        """
        Per-location low stock check for POS and stock management.
        Uses product-level minimums (min_stock_level/min_shelf_pieces for base, min_warehouse_boxes for bulk).
        Returns dict: base_qty, bulk_qty, base_low, bulk_low, is_low.
        """
        if location is None:
            return {
                'base_qty': Decimal('0'), 'bulk_qty': Decimal('0'),
                'base_low': False, 'bulk_low': False, 'is_low': False,
            }
        base_qty = self.get_current_stock(location=location, unit_type='retail')
        bulk_qty = self.get_current_stock(location=location, unit_type='bulk')
        min_base = self.min_stock_level if self.min_stock_level is not None else self.min_shelf_pieces
        min_bulk = self.min_warehouse_boxes
        base_low = (min_base is not None and base_qty < min_base)
        bulk_low = (min_bulk is not None and bulk_qty < min_bulk)
        return {
            'base_qty': base_qty,
            'bulk_qty': bulk_qty,
            'base_low': base_low,
            'bulk_low': bulk_low,
            'is_low': base_low or bulk_low,
        }

    @property
    def stock_status(self):
        """Computed status: out_of_stock (0), low_stock (at or below min), in_stock."""
        retail = self.retail_stock
        if retail is None or retail <= 0:
            return 'out_of_stock'
        min_level = self.min_stock_level or self.min_shelf_pieces
        if min_level is not None and retail <= min_level:
            return 'low_stock'
        return 'in_stock'
    
    def needs_reorder(self):
        """Check if needs reordering based on bulk units"""
        return self.bulk_stock <= self.reorder_point
    
    def clean(self):
        """Validate pricing and stock levels"""
        from django.core.exceptions import ValidationError
        errors = {}
        
        # Wholesale price validation
        if self.wholesale_price and self.cost_price:
            if self.wholesale_price <= self.cost_price:
                errors['wholesale_price'] = "Wholesale price must be higher than cost price."
        
        # Retail price validation
        if self.retail_price and self.conversion_factor:
            retail_per_bulk = self.retail_price * self.conversion_factor
            
            # Retail per bulk should be > wholesale price (warning if not, but allow)
            if self.wholesale_price and retail_per_bulk <= self.wholesale_price:
                # This is a warning, not an error - allow but warn
                pass
            
            # Retail price should be > cost per piece
            if self.cost_price:
                min_retail_price = self.cost_price / self.conversion_factor
                if self.retail_price < min_retail_price:
                    errors['retail_price'] = (
                        f"Retail price (GH₵ {self.retail_price:.2f}) should be at least GH₵ {min_retail_price:.2f} "
                        f"(Cost per piece: GH₵ {self.cost_price:.2f} ÷ {self.conversion_factor} pieces)"
                    )
        
        # Stock level validation
        if self.min_warehouse_boxes and self.max_warehouse_boxes:
            if self.min_warehouse_boxes >= self.max_warehouse_boxes:
                errors['min_warehouse_boxes'] = "Minimum warehouse boxes must be less than maximum."
        
        if self.min_shelf_pieces and self.max_shelf_pieces:
            if self.min_shelf_pieces >= self.max_shelf_pieces:
                errors['min_shelf_pieces'] = "Minimum shelf pieces must be less than maximum."
        
        if errors:
            raise ValidationError(errors)
        
        return super().clean()


class ProductUnit(models.Model):
    """Selling units for a product with conversion to base unit. One row is base (conversion_factor=1)."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='product_units')
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name='product_units')
    conversion_factor_to_base = models.DecimalField(
        max_digits=12, decimal_places=4, default=1,
        validators=[MinValueValidator(Decimal('0.0001'))],
        help_text='How many base units in 1 of this unit (e.g. 10 = 1 carton = 10 kg)'
    )
    is_base = models.BooleanField(default=False, help_text='True for the single base unit row')
    
    class Meta:
        unique_together = [['product', 'unit']]
        ordering = ['product', '-is_base', 'conversion_factor_to_base']
    
    def __str__(self):
        return f"{self.product.name} / {self.unit.name}"


class PriceList(models.Model):
    """Named price list (Retail, Wholesale, etc.) with optional markup % on cost; min_quantity for tier."""
    name = models.CharField(max_length=100)
    markup_percent = models.DecimalField(
        max_digits=6, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Selling price = cost × (1 + markup%%/100). Leave blank for manual prices.'
    )
    min_quantity = models.PositiveIntegerField(
        null=True, blank=True,
        help_text='Minimum quantity (in base unit) for this price list at POS; e.g. wholesale tier.'
    )
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Price(models.Model):
    """Price per product per price list, optionally with quantity break (tiered)."""
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='prices')
    price_list = models.ForeignKey(PriceList, on_delete=models.CASCADE, related_name='prices')
    unit = models.ForeignKey(Unit, on_delete=models.PROTECT, related_name='prices')
    quantity_break = models.PositiveIntegerField(null=True, blank=True,
                                                 help_text='Min quantity for this tier (null = default price)')
    price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    
    class Meta:
        ordering = ['product', 'price_list', 'quantity_break']
        unique_together = [['product', 'price_list', 'unit', 'quantity_break']]
    
    def __str__(self):
        return f"{self.product.name} @ {self.price_list.name} = {self.price}"


class StockBatch(models.Model):
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='batches')
    batch_number = models.CharField(max_length=100)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    purchase_price = models.DecimalField(max_digits=10, decimal_places=2)
    expiry_date = models.DateField()
    received_date = models.DateField(auto_now_add=True)
    is_available = models.BooleanField(default=True)
    
    class Meta:
        ordering = ['expiry_date']
        indexes = [
            models.Index(fields=['expiry_date']),
            models.Index(fields=['product', 'expiry_date']),
        ]
    
    def __str__(self):
        return f"{self.product.name} - Batch: {self.batch_number}"
    
    def days_to_expiry(self):
        from datetime import date
        return (self.expiry_date - date.today()).days

class StockAdjustment(models.Model):
    ADJUSTMENT_TYPES = [
        ('add', 'Add Stock'),
        ('remove', 'Remove Stock'),
        ('set', 'Set Stock Level'),
        ('damage', 'Damage'),
        ('theft', 'Theft'),
        ('expiry', 'Expiry Write-off'),
        ('correction', 'Correction'),
    ]
    
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    adjustment_type = models.CharField(max_length=20, choices=ADJUSTMENT_TYPES)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    previous_stock = models.DecimalField(max_digits=10, decimal_places=3)
    new_stock = models.DecimalField(max_digits=10, decimal_places=3)
    reason = models.TextField()
    adjusted_by = models.ForeignKey(User, on_delete=models.PROTECT)
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_adjustments')
    is_approved = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.product.name} - {self.get_adjustment_type_display()} - {self.quantity}"

class PurchaseOrder(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('ordered', 'Ordered'),
        ('partial', 'Partially Received'),
        ('received', 'Fully Received'),
        ('cancelled', 'Cancelled'),
    ]
    
    order_number = models.CharField(max_length=50, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT)
    order_date = models.DateField()
    expected_delivery_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    notes = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-order_date']
    
    def __str__(self):
        return f"PO {self.order_number} - {self.supplier.name}"

    if TYPE_CHECKING:
        items: RelatedManager['PurchaseOrderItem']
        grn_count: int
        total_received: Decimal
        total_damaged_rejected: Decimal

class PurchaseOrderItem(models.Model):
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    received_quantity = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    
    def __str__(self):
        return f"{self.product.name} x {self.quantity}"

class GoodsReceivingNote(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('accepted', 'Accepted'),
        ('rejected', 'Rejected'),
        ('partial', 'Partially Accepted'),
    ]
    
    grn_number = models.CharField(max_length=50, unique=True)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, related_name='grns')
    received_date = models.DateField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    quality_notes = models.TextField(blank=True)
    damage_shortage = models.TextField(blank=True)
    received_by = models.ForeignKey(User, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-received_date']
    
    def __str__(self):
        return f"GRN {self.grn_number} - {self.get_status_display()}"

class GRNItem(models.Model):
    grn = models.ForeignKey(GoodsReceivingNote, on_delete=models.CASCADE, related_name='items')
    purchase_order_item = models.ForeignKey(PurchaseOrderItem, on_delete=models.PROTECT)
    received_quantity = models.DecimalField(max_digits=10, decimal_places=3)
    accepted_quantity = models.DecimalField(max_digits=10, decimal_places=3)
    rejected_quantity = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    quality_grade = models.CharField(max_length=20, blank=True)  # A, B, C, etc.
    pieces_per_bulk_override = models.DecimalField(
        max_digits=10, decimal_places=3, null=True, blank=True,
        help_text="Override: pieces in 1 bulk unit for this delivery; leave blank to use product's conversion."
    )
    
    def __str__(self):
        return f"{self.purchase_order_item.product.name} - {self.accepted_quantity}"


class Warehouse(models.Model):
    """Warehouse (parent). Shelves, refrigerators, etc. are Location with warehouse FK."""
    code = models.CharField(max_length=50, unique=True, blank=True, help_text="Auto-generated from name")
    name = models.CharField(max_length=200, help_text="Warehouse name")
    description = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name

    def _generate_code(self):
        from django.utils.text import slugify
        base = (slugify(self.name) or 'wh')[:30].replace('-', '')
        code = f"WH-{base}" if base else "WH-1"
        n = 0
        while Warehouse.objects.filter(code=code).exclude(pk=self.pk).exists():
            n += 1
            code = f"WH-{base}-{n}"[:50]
        return code[:50]

    def save(self, *args, **kwargs):
        if not self.code or not self.code.strip():
            self.code = self._generate_code()
        super().save(*args, **kwargs)


class Location(models.Model):
    """Shelf, refrigerator, shop floor, etc. — always under a parent Warehouse."""
    LOCATION_TYPES = [
        ('shelf', 'Shelf'),
        ('refrigerator', 'Refrigerator'),
        ('shop_floor', 'Shop Floor/Shelves'),
        ('cold_storage', 'Cold Storage'),
        ('frozen', 'Frozen Storage'),
        ('dry_storage', 'Dry Storage'),
        ('other', 'Other'),
        ('warehouse', 'Warehouse (legacy)'),  # backward compat; new records use Warehouse model
    ]
    warehouse = models.ForeignKey(
        Warehouse, on_delete=models.CASCADE, null=True, blank=True,
        related_name='locations',
        help_text="Parent warehouse for this shelf/storage location"
    )
    location_code = models.CharField(max_length=50, unique=True, help_text="Unique location identifier (auto)")
    name = models.CharField(max_length=200, help_text="Location name (e.g., 'Aisle 1', 'Refrigerator 2')")
    location_type = models.CharField(max_length=20, choices=LOCATION_TYPES, default='shelf')
    parent_location = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                        related_name='sub_locations',
                                        help_text="Optional sub-location (e.g. bin under a shelf)")
    description = models.TextField(blank=True)
    capacity_limit = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True,
                                         help_text="Maximum capacity (in retail units)")
    temperature_requirement = models.CharField(max_length=50, blank=True,
                                               help_text="Temperature requirements (e.g., '2-8°C')")
    responsible_staff = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                          related_name='managed_locations')
    is_active = models.BooleanField(default=True)
    is_selling = models.BooleanField(
        default=True,
        help_text="If true, POS deducts stock from this location. For single location, mark it true. For multi, mark only sub-locations where sales happen; stock manager can break bulk to restock them."
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['location_type', 'name']
        indexes = [
            models.Index(fields=['location_code']),
            models.Index(fields=['location_type', 'is_active']),
            models.Index(fields=['is_selling', 'is_active']),
        ]
    
    def __str__(self):
        return f"{self.name} ({self.get_location_type_display()})"

    def _generate_location_code(self):
        """Generate unique location_code from warehouse (or type) prefix + slug of name."""
        from django.utils.text import slugify
        if self.warehouse_id:
            prefix = (self.warehouse.code or 'WH').strip()[:10]
        else:
            type_prefix = {
                'shelf': 'SH', 'refrigerator': 'RF', 'shop_floor': 'SF',
                'cold_storage': 'CS', 'frozen': 'FR', 'dry_storage': 'DR', 'other': 'OT',
            }.get(self.location_type or 'shelf', 'OT')
            prefix = type_prefix
        base_slug = (slugify(self.name) or 'loc')[:20].replace('-', '')
        base_code = f"{prefix}-{base_slug}" if base_slug else f"{prefix}-1"
        code = base_code
        n = 0
        while Location.objects.filter(location_code=code).exclude(pk=self.pk).exists():
            n += 1
            code = f"{base_code}-{n}"
        return code[:50]

    def save(self, *args, **kwargs):
        if not self.location_code or not self.location_code.strip():
            self.location_code = self._generate_location_code()
        super().save(*args, **kwargs)


class StockLocation(models.Model):
    """
    Track stock levels at specific locations
    DEPRECATED: Quantities should be calculated from StockMovement records
    Kept for backward compatibility and as a cache - should be updated via signals
    """
    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name='stock_locations')
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name='stock_items')
    quantity = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                   help_text="Stock quantity in retail units (cached - use get_quantity() for accurate value)")
    quantity_bulk = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                        help_text="Stock quantity in bulk units (cached - use get_quantity_bulk() for accurate value)")
    last_updated = models.DateTimeField(auto_now=True)
    last_updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    
    class Meta:
        unique_together = [['product', 'location']]
        indexes = [
            models.Index(fields=['product', 'location']),
            models.Index(fields=['location', 'quantity']),
        ]
    
    def __str__(self):
        return f"{self.product.name} @ {self.location.name}: {self.get_quantity()} {self.product.retail_unit}"
    
    def get_quantity(self, unit_type='retail'):
        """
        Calculate stock quantity from movements (source of truth)
        Stock = SUM(incoming movements) - SUM(outgoing movements)
        """
        from django.db.models import Sum
        
        movements = self.product.stock_movements.filter(
            is_reversed=False
        )
        
        # Incoming movements to this location
        incoming = movements.filter(
            to_location=self.location
        ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
        
        # Outgoing movements from this location
        outgoing = movements.filter(
            from_location=self.location
        ).aggregate(total=Sum('quantity'))['total'] or Decimal('0')
        
        stock = incoming - outgoing
        
        # Convert to requested unit type
        if unit_type == 'bulk' and self.product.conversion_factor > 0:
            return stock / self.product.conversion_factor
        elif unit_type == 'retail':
            return stock
        
        return stock
    
    def get_quantity_bulk(self):
        """Get stock in bulk units (calculated from movements)"""
        return self.get_quantity(unit_type='bulk')
    
    def update_quantity(self, new_quantity, unit_type='retail', user=None):
        """
        DEPRECATED: Use StockMovement records instead
        This method is kept for backward compatibility but should not be used for new code
        """
        if unit_type == 'bulk':
            self.quantity_bulk = new_quantity
            self.quantity = self.product.convert_bulk_to_retail(new_quantity)
        else:
            self.quantity = new_quantity
            self.quantity_bulk = self.product.convert_retail_to_bulk(new_quantity)
        
        if user:
            self.last_updated_by = user
        self.save()


class BreakBulkTransfer(models.Model):
    """Track break-bulk operations (moving stock from warehouse to shop floor)"""
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('in_progress', 'In Progress'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    
    transfer_number = models.CharField(max_length=50, unique=True)
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='break_bulk_transfers')
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='transfers_from')
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name='transfers_to')
    quantity_bulk = models.DecimalField(max_digits=10, decimal_places=3,
                                       help_text="Quantity in bulk units to transfer")
    quantity_retail = models.DecimalField(max_digits=10, decimal_places=3,
                                          help_text="Equivalent quantity in retail units (auto-calculated)")
    transfer_unit = models.CharField(
        max_length=10,
        choices=[('base', 'Base (e.g. pieces)'), ('bulk', 'Bulk (e.g. boxes)')],
        default='bulk',
        help_text='Unit for transfer quantity: base (pieces) or bulk (boxes).'
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    requested_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='break_bulk_requests')
    completed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                      related_name='break_bulk_completions')
    requested_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    notes = models.TextField(blank=True)
    
    class Meta:
        ordering = ['-requested_at']
        indexes = [
            models.Index(fields=['status', '-requested_at']),
            models.Index(fields=['product', 'status']),
        ]
    
    def __str__(self):
        return f"Break-Bulk {self.transfer_number}: {self.product.name} ({self.quantity_bulk} {self.product.bulk_unit})"
    
    def save(self, *args, **kwargs):
        """Auto-calculate retail quantity from bulk quantity"""
        if self.product and self.quantity_bulk:
            self.quantity_retail = self.product.convert_bulk_to_retail(self.quantity_bulk)
        super().save(*args, **kwargs)


class StockMovement(models.Model):
    """
    CORE TABLE: Tracks all stock movements - source of truth for stock levels
    Stock is NEVER stored directly - always calculated from movements
    Inventory valuation is ALWAYS at cost price - never selling price
    """
    MOVEMENT_TYPES = [
        ('purchase', 'Purchase/Receiving'),
        ('transfer', 'Transfer (Location to Location)'),
        ('open_box', 'Open Box (Box to Pieces)'),
        ('sale_wholesale', 'Sale - Wholesale (Box)'),
        ('sale_retail_piece', 'Sale - Retail (Piece)'),
        ('sale_retail_box', 'Sale - Retail (Box)'),
        ('damage', 'Damage/Loss'),
        ('return', 'Return'),
        ('adjustment', 'Stock Adjustment'),
        ('break_bulk', 'Break-Bulk Transfer'),
    ]
    
    UNIT_TYPES = [
        ('box', 'Box/Bulk Unit'),
        ('piece', 'Piece/Retail Unit'),
    ]
    
    movement_id = models.CharField(max_length=50, unique=True, help_text="Unique movement identifier")
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='stock_movements')
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, null=True, blank=True,
                              related_name='movements', help_text='Batch/lot for batch-tracked products')
    movement_type = models.CharField(max_length=30, choices=MOVEMENT_TYPES)
    unit_type = models.CharField(max_length=10, choices=UNIT_TYPES, help_text="Unit of measurement for this movement")
    quantity = models.DecimalField(max_digits=10, decimal_places=3, help_text="Quantity moved in the specified unit_type")
    
    # Location tracking
    from_location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True,
                                      related_name='movements_from', help_text="Source location (null for purchases)")
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True,
                                    related_name='movements_to', help_text="Destination location (null for sales)")
    
    # Cost tracking (ALWAYS at cost price - never selling price)
    cost_per_unit = models.DecimalField(max_digits=10, decimal_places=2,
                                        help_text="Cost per unit at time of movement (for inventory valuation)")
    total_cost = models.DecimalField(max_digits=10, decimal_places=2,
                                     help_text="Total cost value of this movement (quantity × cost_per_unit)")
    input_vat_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=Decimal('0'),
        help_text="Input VAT on this purchase (when supplier invoice included VAT); for VAT returns"
    )
    supplier_invoice_number = models.CharField(
        max_length=100, blank=True,
        help_text='Supplier tax invoice number — input VAT counts toward returns only when recorded (see accountant VAT settings).',
    )
    supplier_invoice_date = models.DateField(
        null=True, blank=True,
        help_text='Date on supplier invoice',
    )
    supplier_invoice_recorded_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='movements_invoice_recorded',
    )
    supplier_invoice_recorded_at = models.DateTimeField(null=True, blank=True)

    # Reference tracking
    reference_type = models.CharField(max_length=50, blank=True,
                                      help_text="Type of reference (e.g., 'GRN', 'Sale', 'BreakBulk')")
    reference_id = models.CharField(max_length=50, blank=True,
                                    help_text="ID of related record (e.g., GRN number, Sale ID)")
    
    # Audit fields
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='created_movements')
    created_at = models.DateTimeField(auto_now_add=True)
    notes = models.TextField(blank=True, help_text="Additional notes about this movement")
    
    # Reversal tracking
    is_reversed = models.BooleanField(default=False, help_text="True if this movement was reversed")
    reversed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='reversed_movements')
    reversed_at = models.DateTimeField(null=True, blank=True)
    reversal_reason = models.TextField(blank=True)

    if TYPE_CHECKING:
        purchase_taxes: RelatedManager[PurchaseTax]
        recoverable_input_vat_display: Decimal
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', 'movement_type', '-created_at']),
            models.Index(fields=['from_location', '-created_at']),
            models.Index(fields=['to_location', '-created_at']),
            models.Index(fields=['reference_type', 'reference_id']),
            models.Index(fields=['is_reversed', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.movement_id}: {self.product.name} - {self.get_movement_type_display()} ({self.quantity} {self.get_unit_type_display()})"
    
    def save(self, *args, **kwargs):
        """
        Auto-calculate total_cost and generate movement_id if not provided.
        Uses ids.generate_movement_id() so every movement gets a unique ID (no UNIQUE constraint failures).
        """
        if not self.movement_id:
            from .ids import generate_movement_id
            self.movement_id = generate_movement_id()
        
        # Calculate total cost (always at cost price); skip when batch set (batch uses batch cost)
        # Preserve explicitly provided values (used for frozen historical sale COGS snapshots).
        if not self.batch_id and (self.cost_per_unit is None or self.total_cost is None):
            if self.unit_type == 'box':
                self.cost_per_unit = self.product.cost_price
            else:
                if self.product.conversion_factor > 0:
                    self.cost_per_unit = self.product.cost_price / self.product.conversion_factor
                else:
                    self.cost_per_unit = Decimal('0')
            self.total_cost = self.quantity * self.cost_per_unit

        super().save(*args, **kwargs)
    
    def reverse(self, user, reason=''):
        """
        Reverse this movement by creating an opposite movement
        """
        from django.utils import timezone
        
        if self.is_reversed:
            raise ValueError("This movement has already been reversed")
        
        # Create reverse movement
        reverse_type_map = {
            'purchase': 'return',
            'sale_wholesale': 'return',
            'sale_retail_piece': 'return',
            'sale_retail_box': 'return',
            'transfer': 'transfer',
            'open_box': 'adjustment',  # Special case - would need manual handling
            'damage': 'adjustment',
            'return': 'purchase',
            'adjustment': 'adjustment',
            'break_bulk': 'transfer',
        }
        
        reverse_type = reverse_type_map.get(self.movement_type, 'adjustment')
        from .ids import generate_movement_id
        reverse_movement = StockMovement.objects.create(
            movement_id=generate_movement_id(),
            product=self.product,
            movement_type=reverse_type,
            unit_type=self.unit_type,
            quantity=self.quantity,
            from_location=self.to_location,  # Swap locations
            to_location=self.from_location,
            cost_per_unit=self.cost_per_unit,
            total_cost=self.total_cost,
            reference_type='reversal',
            reference_id=self.movement_id,
            created_by=user,
            notes=f"Reversal of {self.movement_id}: {reason}"
        )
        
        # Mark original as reversed
        self.is_reversed = True
        self.reversed_by = user
        self.reversed_at = timezone.now()
        self.reversal_reason = reason
        self.save()
        
        return reverse_movement


class PendingDirectReceipt(models.Model):
    """Direct stock receipt (no PO) pending manager approval. Inventory is updated only after approval."""
    reference_id = models.CharField(max_length=50, unique=True, help_text="Receipt number (e.g. DIRECT-YYYYMMDD-HHMMSS)")
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=10, decimal_places=3, help_text="Quantity in bulk units")
    cost_price = models.DecimalField(max_digits=12, decimal_places=2)
    conversion_factor = models.DecimalField(max_digits=10, decimal_places=3, default=1)
    cost_includes_vat = models.BooleanField(default=False, help_text="If True, base cost and Input VAT are calculated on approval.")
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, null=True, blank=True, related_name='pending_direct_receipts')
    to_location = models.ForeignKey(Location, on_delete=models.PROTECT, null=True, blank=True)
    received_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='pending_direct_receipts')
    notes = models.TextField(blank=True)
    batch_number = models.CharField(max_length=50, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    applied_at = models.DateTimeField(null=True, blank=True, help_text="When movement was created after approval")

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reference_id} - {self.product.name} x {self.quantity}"


class DirectReceiptApproval(models.Model):
    """Tracks manager approval status for direct received stock (no PO). Inventory updated only when status=approved."""
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    reference_id = models.CharField(max_length=50, unique=True, help_text="DirectReceiving reference_id (e.g. DIRECT-YYYYMMDD-HHMMSS)")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_direct_receipts')
    approved_at = models.DateTimeField(null=True, blank=True)
    rejected_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='rejected_direct_receipts')
    rejected_at = models.DateTimeField(null=True, blank=True)
    rejection_reason = models.TextField(blank=True, help_text='Reason for rejection (e.g. suspicious or problem with receipt)')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reference_id} - {self.get_status_display()}"


class ProductSerial(models.Model):
    """Serial / IMEI tracking for electrical and high-value items."""
    STATUS_CHOICES = [
        ('in_stock', 'In stock'),
        ('sold', 'Sold'),
        ('returned', 'Returned'),
        ('rtv', 'Returned to vendor'),
    ]
    product = models.ForeignKey(Product, on_delete=models.PROTECT, related_name='serials')
    serial_number = models.CharField(max_length=100)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='in_stock')
    received_reference = models.CharField(max_length=50, blank=True)
    movement = models.ForeignKey(
        'StockMovement', on_delete=models.SET_NULL, null=True, blank=True, related_name='serials'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = [['product', 'serial_number']]
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.serial_number} ({self.product.name})"


class StockTake(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
    ]
    reference = models.CharField(max_length=50, unique=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    notes = models.TextField(blank=True)
    counted_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='stock_takes')
    completed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.reference


class StockTakeLine(models.Model):
    stock_take = models.ForeignKey(StockTake, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    system_qty = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    counted_qty = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    variance = models.DecimalField(max_digits=12, decimal_places=3, default=0)
    applied = models.BooleanField(default=False)

    class Meta:
        unique_together = [['stock_take', 'product']]

    def save(self, *args, **kwargs):
        self.variance = self.counted_qty - self.system_qty
        super().save(*args, **kwargs)


class VendorReturn(models.Model):
    """Return goods to supplier (RTV)."""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('posted', 'Posted'),
        ('cancelled', 'Cancelled'),
    ]
    reference_id = models.CharField(max_length=50, unique=True)
    supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    reason = models.TextField(blank=True)
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='vendor_returns')
    posted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return self.reference_id


class VendorReturnLine(models.Model):
    vendor_return = models.ForeignKey(VendorReturn, on_delete=models.CASCADE, related_name='lines')
    product = models.ForeignKey(Product, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=12, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    notes = models.CharField(max_length=255, blank=True)
