from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.utils import timezone
from decimal import Decimal
import uuid

def generate_cart_id():
    return f"CART-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_draft_id():
    return f"DRF-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_return_number():
    return f"RET-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_void_number():
    return f"VOID-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_audit_log_id():
    return f"AUD-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_momo_transaction_id():
    return f"MM-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"

def generate_receipt_number():
    return f"REC-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_credit_note_number():
    return f"CN-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_payment_receipt_number():
    return f"PAY-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_statement_number():
    return f"STMT-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_waste_id():
    return f"WASTE-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_drawer_id():
    return f"DRAWER-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

def generate_cash_transaction_id():
    return f"CT-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"


class CustomerGroup(models.Model):
    """Customer group for default price list (e.g. Retail, Wholesale Tier 1)."""
    name = models.CharField(max_length=100)
    default_price_list = models.ForeignKey(
        'inventory.PriceList', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='customer_groups'
    )
    
    class Meta:
        ordering = ['name']
    
    def __str__(self):
        return self.name


class Customer(models.Model):
    CUSTOMER_TYPES = [
        ('retail', 'Retail'),
        ('wholesale', 'Wholesale'),
    ]
    
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    customer_type = models.CharField(max_length=20, choices=CUSTOMER_TYPES, default='retail')
    group = models.ForeignKey(
        CustomerGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='customers', help_text='Customer group for price list (overrides customer_type for pricing)'
    )
    credit_limit = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    outstanding_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['name']
        indexes = [
            models.Index(fields=['name']),
            models.Index(fields=['phone']),
        ]
    
    def __str__(self):
        return self.name


class Business(models.Model):
    """
    Legal entity / store profile. Tax rates are NOT stored here — use Accounting → Taxes
    and Tax configuration per business. POS only reads vat_registered, TIN, and pricing mode.
    """
    name = models.CharField(max_length=200)
    vat_registered = models.BooleanField(default=False)
    tin_number = models.CharField(max_length=50, blank=True, help_text='GRA TIN (optional)')
    prices_tax_inclusive = models.BooleanField(
        default=False,
        help_text='If True, cart line totals include tax; accountant sets this (not editable at POS).',
    )

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Sale(models.Model):
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('card', 'Card'),
        ('credit', 'Credit'),
        ('mobile', 'Mobile Payment'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('completed', 'Completed'),
        ('cancelled', 'Cancelled'),
        ('refunded', 'Refunded'),
    ]

    TAX_TYPE_CHOICES = [
        ('NONE', 'No tax'),
        ('VAT', 'VAT (Ghana stack)'),
        ('FLAT', 'Flat display'),
    ]
    
    class SupplyVatTreatment(models.TextChoices):
        STANDARD = 'STANDARD', 'Standard rated'
        ZERO_RATED = 'ZERO_RATED', 'Zero rated'
        EXEMPT = 'EXEMPT', 'Exempt'

    invoice_number = models.CharField(max_length=50, unique=True)
    business = models.ForeignKey(
        Business, on_delete=models.PROTECT, null=True, blank=True,
        related_name='sales',
    )
    supply_vat_treatment = models.CharField(
        max_length=16,
        choices=SupplyVatTreatment.choices,
        default=SupplyVatTreatment.STANDARD,
        db_index=True,
        help_text='GRA supply classification. VAT_LIKE taxes apply only where treatment is Standard (POS default).',
    )
    tax_type = models.CharField(max_length=10, choices=TAX_TYPE_CHOICES, default='NONE')
    tax_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Total tax (NHIL+GETFund+COVID levy+VAT) for the invoice.',
    )
    covid_levy_amount = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='COVID-19 Health Recovery Levy portion of output tax.',
    )
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)  # For walk-in customers
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='sales_created')
    sale_date = models.DateTimeField(auto_now_add=True)
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Ghana tax fields
    nhil_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="National Health Insurance Levy (2.5%)")
    getfund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Ghana Education Trust Fund (2.5%)")
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Value Added Tax (12.5%)")
    total_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='completed')
    notes = models.TextField(blank=True)
    
    # GRA compliance
    gra_reference = models.CharField(max_length=100, blank=True, help_text="GRA fiscal device reference")
    is_fiscal = models.BooleanField(default=False, help_text="Whether this is a fiscal invoice")
    
    class Meta:
        ordering = ['-sale_date']
        indexes = [
            models.Index(fields=['-sale_date']),
            models.Index(fields=['customer', '-sale_date']),
            models.Index(fields=['status', '-sale_date']),
        ]
    
    def __str__(self):
        return f"Invoice {self.invoice_number} - GH₵{self.total_amount}"

    @property
    def invoice_no(self):
        """Alias for invoice_number (API / external docs)."""
        return self.invoice_number

    @property
    def remaining_after_tax(self):
        """Net supply value after deducting output taxes (for inclusive-style reporting)."""
        from decimal import Decimal
        total = self.total_amount or Decimal('0')
        vat = self.vat_amount or Decimal('0')
        nhil = self.nhil_amount or Decimal('0')
        getfund = self.getfund_amount or Decimal('0')
        covid = self.covid_levy_amount or Decimal('0')
        return total - vat - nhil - getfund - covid

    def save(self, *args, **kwargs):
        # Keep legacy total_tax in sync with tax_amount for existing reports/templates.
        if self.tax_amount is not None:
            self.total_tax = self.tax_amount
        super().save(*args, **kwargs)

    @property
    def total(self):
        """Alias for total_amount (spec / API naming)."""
        return self.total_amount


class SaleTax(models.Model):
    """
    Immutable tax breakdown snapshot per sale (audit). Rates/amounts copied at checkout;
    future accountant changes do not alter historical sales.
    """
    class Category(models.TextChoices):
        VAT_LIKE = 'VAT_LIKE', 'VAT-like'
        NON_VAT = 'NON_VAT', 'Government levy'
        CHARGE = 'CHARGE', 'Charge'

    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name='sale_taxes')
    tax_name = models.CharField(max_length=100)
    tax_rate = models.DecimalField(
        max_digits=10,
        decimal_places=6,
        help_text='Snapshot: decimal fraction at time of sale (e.g. 0.125)',
    )
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2)
    tax_category = models.CharField(
        max_length=16,
        choices=Category.choices,
        default=Category.VAT_LIKE,
        db_index=True,
        help_text='Snapshot of tax category at checkout; drives VAT vs other-tax reporting.',
    )

    class Meta:
        ordering = ['sale', 'id']

    def __str__(self):
        return f'{self.sale.invoice_number} — {self.tax_name}: {self.tax_amount}'


class SaleItem(models.Model):
    """Items sold in a sale transaction"""
    UNIT_TYPE_CHOICES = [
        ('retail', 'Retail (Base Unit)'),
        ('bulk', 'Bulk (Wholesale)'),
    ]
    
    sale = models.ForeignKey(Sale, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('inventory.Product', on_delete=models.PROTECT)
    
    # Dual-unit support
    unit_type = models.CharField(max_length=10, choices=UNIT_TYPE_CHOICES, default='retail',
                                 help_text="Whether item was sold in retail or bulk units")
    quantity = models.DecimalField(max_digits=10, decimal_places=3, validators=[MinValueValidator(Decimal('0.001'))],
                                   help_text="Quantity in the selected unit type")
    quantity_retail = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                         help_text="Quantity in retail units (calculated)")
    quantity_bulk = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                        help_text="Quantity in bulk units (calculated)")
    
    # Location tracking
    location = models.ForeignKey('inventory.Location', on_delete=models.SET_NULL, null=True, blank=True,
                                help_text="Location where stock was taken from")
    
    unit_price = models.DecimalField(max_digits=10, decimal_places=2,
                                     help_text="Price per unit (retail or bulk based on unit_type)")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    vat_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0,
                                  help_text="Total tax rate(s) % for this line (for display)")
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                     help_text="VAT portion of line total (for Output VAT reporting)")
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    unit_cost_snapshot = models.DecimalField(
        max_digits=12,
        decimal_places=4,
        null=True,
        blank=True,
        help_text="Frozen unit cost used for COGS at posting time.",
    )
    cogs_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Frozen total COGS for this line at posting time.",
    )
    cost_method_snapshot = models.CharField(
        max_length=20,
        default='MOVEMENT',
        help_text="How COGS was derived when posted (e.g. MOVEMENT/FIFO/WAC fallback).",
    )
    
    class Meta:
        ordering = ['sale', 'id']
    
    def save(self, *args, **kwargs):
        """Auto-calculate retail and bulk quantities"""
        if self.product and self.quantity:
            if self.unit_type == 'bulk':
                self.quantity_bulk = self.quantity
                self.quantity_retail = self.product.convert_bulk_to_retail(self.quantity)
            else:  # retail
                self.quantity_retail = self.quantity
                self.quantity_bulk = self.product.convert_retail_to_bulk(self.quantity)
        super().save(*args, **kwargs)
    
    def __str__(self):
        return f"{self.product.name} x {self.quantity} {self.get_unit_type_display()} = GH₵{self.line_total}"

class Return(models.Model):
    REASON_CHOICES = [
        ('defective', 'Defective Product'),
        ('wrong_item', 'Wrong Item'),
        ('customer_request', 'Customer Request'),
        ('expired', 'Expired Product'),
        ('damaged', 'Damaged in Transit'),
        ('other', 'Other'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('processed', 'Processed'),
    ]
    
    return_number = models.CharField(max_length=50, unique=True)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='returns')
    reason = models.CharField(max_length=50, choices=REASON_CHOICES)
    notes = models.TextField(blank=True)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    processed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Return {self.return_number} - {self.get_status_display()}"

class ReturnItem(models.Model):
    return_obj = models.ForeignKey(Return, on_delete=models.CASCADE, related_name='items')
    sale_item = models.ForeignKey(SaleItem, on_delete=models.PROTECT)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2)
    
    def __str__(self):
        return f"{self.sale_item.product.name} x {self.quantity}"

class CashDrawer(models.Model):
    """Cash drawer session for tracking cash movements"""
    STATUS_CHOICES = [
        ('closed', 'Closed'),
        ('open', 'Open'),
        ('locked', 'Locked'),
        ('reconciling', 'Reconciling'),
    ]
    
    drawer_id = models.CharField(max_length=50, unique=True, default=generate_drawer_id)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='cash_drawers')
    
    # Session tracking
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='closed')
    opened_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    last_activity = models.DateTimeField(auto_now=True)
    
    # Cash balances
    opening_float = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Starting money in drawer")
    current_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Current cash in drawer")
    expected_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Expected balance based on transactions")
    counted_balance = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, help_text="Actual counted balance")
    discrepancy = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Difference between expected and counted")
    
    # Totals for the session
    total_cash_sales = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_cash_refunds = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_cash_drops = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_paid_outs = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Security
    is_locked = models.BooleanField(default=False)
    locked_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='locked_drawers')
    locked_at = models.DateTimeField(null=True, blank=True)
    auto_lock_after = models.IntegerField(default=30, help_text="Auto-lock after minutes of inactivity")
    
    # Discrepancy handling
    discrepancy_requires_approval = models.BooleanField(default=False, help_text="Whether discrepancy requires manager approval")
    discrepancy_approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_discrepancies')
    discrepancy_approved_at = models.DateTimeField(null=True, blank=True)
    discrepancy_explanation = models.TextField(blank=True, help_text="Mandatory explanation for any discrepancy")
    
    # Notes
    opening_notes = models.TextField(blank=True)
    closing_notes = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-opened_at']
        indexes = [
            models.Index(fields=['user', '-opened_at']),
            models.Index(fields=['status', '-opened_at']),
        ]
    
    def __str__(self):
        return f"Drawer {self.drawer_id} - {self.user.username} - {self.get_status_display()}"
    
    def calculate_expected_balance(self):
        """
        Calculate expected balance based on transaction history.
        Formula: Opening Float + Cash Sales - Cash Refunds - Cash Drops - Paid Outs
        
        NOTE: 
        - Current Balance is NOT used in this calculation
        - Opening Float is NOT included in transaction sum (it's the base amount)
        - Only 'sale' transactions add to expected balance (not 'float' transactions)
        """
        from django.db.models import Sum
        
        # Get all cash transactions for this drawer
        transactions = self.cash_transactions.all()
        
        # Cash coming IN: ONLY sales (NOT float - opening_float is the base, not a transaction)
        cash_sales = transactions.filter(transaction_type='sale').aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0')
        
        # Cash going OUT: refunds, drops, paid outs
        cash_out = transactions.filter(transaction_type__in=['refund', 'drop', 'paid_out']).aggregate(
            total=Sum('amount')
        )['total'] or Decimal('0')
        
        # Calculate expected balance: Opening Float (base) + Cash Sales - Cash Out
        # DO NOT include current_balance or opening float transaction in this calculation
        self.expected_balance = self.opening_float + cash_sales - cash_out
        self.save(update_fields=['expected_balance'])
        return self.expected_balance
    
    def calculate_discrepancy(self, save=False):
        """
        Calculate discrepancy between counted balance (physical count) and expected balance.
        Discrepancy = Counted Balance - Expected Balance
        
        Positive = Over (more cash than expected)
        Negative = Short (less cash than expected)
        
        Args:
            save: If True, save the discrepancy to database. Default False to allow batch saves.
        """
        if self.counted_balance is not None:
            # Recalculate expected balance first to ensure it's current
            self.calculate_expected_balance()
            self.discrepancy = self.counted_balance - self.expected_balance
            if save:
                self.save(update_fields=['discrepancy', 'expected_balance'])
        return self.discrepancy

class CashTransaction(models.Model):
    """Individual cash movement transaction"""
    TRANSACTION_TYPES = [
        ('float', 'Opening Float'),
        ('sale', 'Cash Sale'),
        ('refund', 'Cash Refund'),
        ('drop', 'Cash Drop'),
        ('paid_out', 'Paid Out'),
        ('adjustment', 'Adjustment'),
        ('count', 'Count Entry'),
    ]
    
    transaction_id = models.CharField(max_length=50, unique=True, default=generate_cash_transaction_id)
    drawer = models.ForeignKey(CashDrawer, on_delete=models.PROTECT, related_name='cash_transactions')
    
    transaction_type = models.CharField(max_length=20, choices=TRANSACTION_TYPES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    
    # Related records
    sale = models.ForeignKey(Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name='cash_transactions')
    return_transaction = models.ForeignKey('ReturnTransaction', on_delete=models.SET_NULL, null=True, blank=True, related_name='cash_transactions')
    
    # Details
    description = models.CharField(max_length=200, blank=True)
    notes = models.TextField(blank=True)
    
    # Approval (for large transactions)
    requires_approval = models.BooleanField(default=False)
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_cash_transactions')
    approved_at = models.DateTimeField(null=True, blank=True)
    
    # Instruction tracking (for cash drops and paid outs)
    instructed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='instructed_cash_transactions', help_text="Manager or supervisor who authorized this transaction")
    
    # Metadata
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='cash_transactions_created')
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['drawer', '-created_at']),
            models.Index(fields=['transaction_type', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.get_transaction_type_display()} - GH₵{self.amount} - {self.drawer.drawer_id}"

class DrawerDenomination(models.Model):
    """Ghana Cedi denominations tracking"""
    GHANA_DENOMINATIONS = [
        ('200', 'GH₵ 200'),
        ('100', 'GH₵ 100'),
        ('50', 'GH₵ 50'),
        ('20', 'GH₵ 20'),
        ('10', 'GH₵ 10'),
        ('5', 'GH₵ 5'),
        ('2', 'GH₵ 2'),
        ('1', 'GH₵ 1'),
        ('0.50', '50 pesewas'),
        ('0.20', '20 pesewas'),
        ('0.10', '10 pesewas'),
        ('0.05', '5 pesewas'),
    ]
    
    drawer = models.ForeignKey(CashDrawer, on_delete=models.CASCADE, related_name='denominations')
    denomination = models.CharField(max_length=10, choices=GHANA_DENOMINATIONS)
    count = models.PositiveIntegerField(default=0)
    total_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Count types
    opening_count = models.PositiveIntegerField(default=0, help_text="Count at drawer opening")
    current_count = models.PositiveIntegerField(default=0, help_text="Current count")
    closing_count = models.PositiveIntegerField(default=0, help_text="Count at drawer closing")
    
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        unique_together = ['drawer', 'denomination']
        ordering = ['-denomination']
    
    def __str__(self):
        return f"{self.get_denomination_display()} x {self.count} = GH₵{self.total_value}"
    
    def save(self, *args, **kwargs):
        """Calculate total value"""
        denom_value = Decimal(self.denomination)
        self.total_value = denom_value * self.count
        super().save(*args, **kwargs)

class LoyaltyProgram(models.Model):
    TIER_CHOICES = [
        ('bronze', 'Bronze'),
        ('silver', 'Silver'),
        ('gold', 'Gold'),
        ('platinum', 'Platinum'),
    ]
    
    customer = models.OneToOneField(Customer, on_delete=models.CASCADE, related_name='loyalty')
    points = models.PositiveIntegerField(default=0)
    total_purchases = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tier = models.CharField(max_length=20, choices=TIER_CHOICES, default='bronze')
    points_expiry_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-points']
    
    def __str__(self):
        return f"{self.customer.name} - {self.points} points ({self.get_tier_display()})"
    
    def update_tier(self):
        if self.points >= 10000:
            self.tier = 'platinum'
        elif self.points >= 5000:
            self.tier = 'gold'
        elif self.points >= 2000:
            self.tier = 'silver'
        else:
            self.tier = 'bronze'
        self.save()

class CreditApplication(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    
    customer = models.ForeignKey(Customer, on_delete=models.CASCADE, related_name='credit_applications')
    requested_amount = models.DecimalField(max_digits=12, decimal_places=2)
    purpose = models.TextField()
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    approver = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='approved_credits')
    approval_date = models.DateTimeField(null=True, blank=True)
    approval_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"{self.customer.name} - ${self.requested_amount} - {self.get_status_display()}"

# ==================== GHANA POS SYSTEM MODELS ====================

class Cart(models.Model):
    """Active shopping cart for POS"""
    STATUS_CHOICES = [
        ('active', 'Active'),
        ('completed', 'Completed'),
        ('abandoned', 'Abandoned'),
        ('draft', 'Draft'),  # Cart saved as draft
    ]
    
    cart_id = models.CharField(max_length=50, unique=True, default=generate_cart_id)
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='carts')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)
    customer_type = models.CharField(
        max_length=20,
        choices=[('retail', 'Retail'), ('wholesale', 'Wholesale')],
        default='retail',
        help_text="Customer type: Retail (can buy pieces/boxes) or Wholesale (boxes only)"
    )
    customer_group = models.ForeignKey(
        CustomerGroup, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='carts',
        help_text="Price list group (e.g. Wholesale Tier 1/2). Null = retail pricing."
    )
    business = models.ForeignKey(
        Business, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='carts',
        help_text='Tax profile for this checkout; defaults to first Business if unset.',
    )
    pos_location = models.ForeignKey(
        'inventory.Location', on_delete=models.SET_NULL, null=True, blank=True,
        related_name='pos_carts',
        help_text="POS terminal location; stock is deducted from this location only."
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active')
    
    # Ghana tax fields
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhil_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="National Health Insurance Levy (2.5%)")
    getfund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Ghana Education Trust Fund (2.5%)")
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Value Added Tax (12.5%)")
    covid_levy_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Inventory locking
    inventory_locked = models.BooleanField(default=False)
    locked_at = models.DateTimeField(null=True, blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['status', '-created_at']),
        ]
    
    def __str__(self):
        return f"Cart {self.cart_id} - {self.user.username}"
    
    def calculate_totals(self):
        """Apply accountant-configured taxes for this cart's business (POS never edits tax setup)."""
        from .tax_service import compute_checkout_tax, get_default_business

        items = self.items.all()
        self.subtotal = sum(item.line_total for item in items)
        biz = self.business or get_default_business()
        if biz is None:
            self.nhil_amount = Decimal('0')
            self.getfund_amount = Decimal('0')
            self.covid_levy_amount = Decimal('0')
            self.vat_amount = Decimal('0')
            self.total_tax = Decimal('0')
            self.total_amount = self.subtotal - self.discount_amount
            self.save()
            return

        result = compute_checkout_tax(
            business=biz,
            cart_subtotal=self.subtotal,
            discount_amount=self.discount_amount,
        )
        self.nhil_amount = result.nhil_amount
        self.getfund_amount = result.getfund_amount
        self.covid_levy_amount = result.covid_levy_amount
        self.vat_amount = result.vat_amount
        self.total_tax = result.tax_amount
        self.total_amount = result.total_amount
        self.save()

class CartItem(models.Model):
    """Items in the shopping cart"""
    UNIT_TYPE_CHOICES = [
        ('retail', 'Retail (Base Unit)'),
        ('bulk', 'Bulk (Wholesale)'),
    ]
    
    cart = models.ForeignKey(Cart, on_delete=models.CASCADE, related_name='items')
    product = models.ForeignKey('inventory.Product', on_delete=models.PROTECT)
    
    # Dual-unit support
    unit_type = models.CharField(max_length=10, choices=UNIT_TYPE_CHOICES, default='retail',
                                 help_text="Whether item is sold in retail or bulk units")
    quantity = models.DecimalField(max_digits=10, decimal_places=3, validators=[MinValueValidator(Decimal('0.001'))],
                                   help_text="Quantity in the selected unit type (retail or bulk)")
    quantity_retail = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                          help_text="Quantity in retail units (calculated)")
    quantity_bulk = models.DecimalField(max_digits=10, decimal_places=3, default=0,
                                        help_text="Quantity in bulk units (calculated)")
    
    # Location tracking
    location = models.ForeignKey('inventory.Location', on_delete=models.SET_NULL, null=True, blank=True,
                                help_text="Location where stock will be taken from")
    
    unit_price = models.DecimalField(max_digits=10, decimal_places=2,
                                     help_text="Price per unit (retail or bulk based on unit_type)")
    discount = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    line_total = models.DecimalField(max_digits=12, decimal_places=2)
    
    # Inventory locking
    stock_reserved = models.DecimalField(max_digits=10, decimal_places=3, default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['created_at']
        # One line per (cart, product, unit_type) so same product can appear as separate lines for retail and bulk
        unique_together = [['cart', 'product', 'unit_type']]
    
    def __str__(self):
        return f"{self.product.name} x {self.quantity} = GH₵{self.line_total}"
    
    def save(self, *args, **kwargs):
        """Auto-calculate retail/bulk quantities and line total"""
        # Calculate line total first
        self.line_total = (self.unit_price * self.quantity) - self.discount
        
        # Auto-calculate retail and bulk quantities
        if self.product and self.quantity:
            if self.unit_type == 'bulk':
                self.quantity_bulk = self.quantity
                self.quantity_retail = self.product.convert_bulk_to_retail(self.quantity)
            else:  # retail
                self.quantity_retail = self.quantity
                self.quantity_bulk = self.product.convert_retail_to_bulk(self.quantity)
        
        super().save(*args, **kwargs)
        
        # Recalculate cart totals after saving
        if self.cart:
            self.cart.calculate_totals()

class DraftCart(models.Model):
    """Saved draft carts for later completion"""
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('resumed', 'Resumed'),
        ('converted', 'Converted to Sale'),
        ('deleted', 'Deleted'),
    ]
    
    draft_id = models.CharField(max_length=50, unique=True, default=generate_draft_id)
    cart = models.OneToOneField(Cart, on_delete=models.CASCADE, related_name='draft')
    user = models.ForeignKey(User, on_delete=models.PROTECT, related_name='draft_carts')
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    
    # Draft metadata
    notes = models.TextField(blank=True)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    item_count = models.PositiveIntegerField(default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    converted_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-updated_at']
        indexes = [
            models.Index(fields=['user', '-updated_at']),
            models.Index(fields=['status', '-updated_at']),
        ]
    
    def __str__(self):
        return f"Draft {self.draft_id} - GH₵{self.total_amount}"

class ReasonCode(models.Model):
    """Return reason codes with approval requirements"""
    REASON_CODES = [
        ('QUALITY_ISSUE', 'Quality Issue - Item spoiled/damaged/expired'),
        ('WRONG_ITEM', 'Wrong Item - Customer received wrong product'),
        ('PRICE_ERROR', 'Price Error - Charged incorrect price'),
        ('CUSTOMER_ERROR', 'Customer Error - Bought wrong item'),
        ('STORE_ERROR', 'Store Error - Staff scanning mistake'),
        ('EXCHANGE', 'Exchange - Want different item'),
        ('RECALL', 'Recall - Manufacturer recall'),
    ]
    
    code = models.CharField(max_length=50, unique=True, choices=REASON_CODES)
    description = models.CharField(max_length=200)
    requires_manager_approval = models.BooleanField(default=False)
    approval_amount_threshold = models.DecimalField(max_digits=12, decimal_places=2, default=0, 
                                                    help_text="Amount above which manager approval is required")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['code']
    
    def __str__(self):
        return f"{self.code} - {self.description}"

class ReturnTransaction(models.Model):
    """Enhanced return system with Ghana compliance and reason codes"""
    RETURN_TYPES = [
        ('full', 'Full Return'),
        ('partial', 'Partial Return'),
        ('exchange', 'Exchange'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending Authorization'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
        ('processed', 'Processed'),
        ('refunded', 'Refunded'),
    ]
    
    REFUND_METHODS = [
        ('cash', 'Cash Refund'),
        ('store_credit', 'Store Credit'),
        ('original_payment', 'Original Payment Method'),
        ('exchange', 'Exchange'),
    ]
    
    return_number = models.CharField(max_length=50, unique=True, default=generate_return_number)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='return_transactions')
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, null=True, blank=True)
    
    # Return type and reason codes
    return_type = models.CharField(max_length=20, choices=RETURN_TYPES, default='partial')
    reason_codes = models.ManyToManyField(ReasonCode, related_name='returns', blank=True)
    primary_reason = models.CharField(max_length=50, default='CUSTOMER_ERROR', help_text="Primary reason code")
    notes = models.TextField(blank=True)
    
    # Return amounts
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhil_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    getfund_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    vat_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    restocking_fee = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Refund method
    refund_method = models.CharField(max_length=20, choices=REFUND_METHODS, default='cash', blank=True)
    
    # Authorization
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    requires_authorization = models.BooleanField(default=False)
    authorization_level = models.CharField(max_length=20, blank=True, help_text="sales/supervisor/manager")
    
    # Processing
    processed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='processed_returns')
    authorized_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='authorized_returns')
    processed_at = models.DateTimeField(null=True, blank=True)
    
    # Ghana compliance
    gra_reference = models.CharField(max_length=100, blank=True, help_text="GRA reference number if applicable")
    customer_signature = models.TextField(blank=True, help_text="Base64 encoded signature for high-value returns")
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['sale', '-created_at']),
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['customer', '-created_at']),
        ]
    
    def __str__(self):
        return f"Return {self.return_number} - GH₵{self.refund_amount}"
    
    def calculate_refund(self):
        """Refund tax from current accountant tax config (exclusive on refund subtotal)."""
        from decimal import Decimal
        from .tax_service import compute_checkout_tax

        self.subtotal = sum(item.refund_amount for item in self.items.all())
        sale = self.sale
        biz = getattr(sale, 'business', None)
        if not biz or not biz.vat_registered or getattr(sale, 'tax_type', 'NONE') == 'NONE':
            self.nhil_refund = Decimal('0')
            self.getfund_refund = Decimal('0')
            self.vat_refund = Decimal('0')
            self.tax_refund = Decimal('0')
            self.refund_amount = self.subtotal - self.restocking_fee
            self.save()
            return
        res = compute_checkout_tax(
            business=biz,
            cart_subtotal=self.subtotal,
            discount_amount=Decimal('0'),
        )
        self.nhil_refund = res.nhil_amount
        self.getfund_refund = res.getfund_amount
        self.vat_refund = res.vat_amount + res.covid_levy_amount
        self.tax_refund = res.tax_amount
        self.refund_amount = self.subtotal + self.tax_refund - self.restocking_fee
        self.save()

class ReturnTransactionItem(models.Model):
    """Items being returned (for ReturnTransaction)"""
    CONDITION_CHOICES = [
        ('new', 'New/Unopened'),
        ('opened', 'Opened/Used'),
        ('damaged', 'Damaged'),
        ('defective', 'Defective'),
        ('expired', 'Expired'),
    ]
    
    DISPOSITION_CHOICES = [
        ('restocked', 'Restocked'),
        ('waste', 'Waste/Scrap'),
        ('supplier_credit', 'Supplier Credit'),
        ('donated', 'Donated'),
        ('destroyed', 'Destroyed'),
        ('pending', 'Pending Decision'),
    ]
    
    return_transaction = models.ForeignKey(ReturnTransaction, on_delete=models.CASCADE, related_name='items')
    sale_item = models.ForeignKey(SaleItem, on_delete=models.PROTECT)
    product = models.ForeignKey('inventory.Product', on_delete=models.PROTECT, related_name='return_items', null=True, blank=True)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    refund_amount = models.DecimalField(max_digits=10, decimal_places=2)
    reason = models.CharField(max_length=50, default='CUSTOMER_ERROR', help_text="Reason code for this item")
    condition = models.CharField(max_length=20, choices=CONDITION_CHOICES, default='new')
    is_restockable = models.BooleanField(default=True, help_text="Whether this item can be restocked")
    disposition = models.CharField(max_length=20, choices=DISPOSITION_CHOICES, default='pending', help_text="What happened to this returned item")
    notes = models.TextField(blank=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        verbose_name = "Return Transaction Item"
        verbose_name_plural = "Return Transaction Items"
    
    def __str__(self):
        return f"{self.product.name if self.product else 'Unknown'} x {self.quantity} - {self.reason}"
    
    def save(self, *args, **kwargs):
        """Auto-calculate is_restockable based on condition"""
        # Restockable conditions: new, opened (if manager approves)
        # Non-restockable: damaged, defective, expired
        if self.condition in ['damaged', 'defective', 'expired']:
            self.is_restockable = False
        elif self.condition == 'new':
            self.is_restockable = True
        elif self.condition == 'opened':
            # Opened items require manager decision, default to non-restockable
            self.is_restockable = False
        
        super().save(*args, **kwargs)

class VoidTransaction(models.Model):
    """Voided transactions with manager authorization"""
    REASON_CHOICES = [
        ('error', 'Entry Error'),
        ('customer_request', 'Customer Request'),
        ('fraud', 'Suspected Fraud'),
        ('system_error', 'System Error'),
        ('other', 'Other'),
    ]
    
    void_number = models.CharField(max_length=50, unique=True, default=generate_void_number)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='voids')
    reason = models.CharField(max_length=50, choices=REASON_CHOICES)
    notes = models.TextField()
    
    # Authorization
    voided_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='voided_transactions')
    authorized_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='authorized_voids')
    manager_pin = models.CharField(max_length=100, blank=True, help_text="Hashed manager PIN")
    
    # Amounts
    original_amount = models.DecimalField(max_digits=12, decimal_places=2)
    
    # Ghana compliance
    gra_notification = models.BooleanField(default=False, help_text="Whether GRA was notified")
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
    
    def __str__(self):
        return f"Void {self.void_number} - Sale {self.sale.invoice_number}"

class SalesAuditLog(models.Model):
    """Complete audit trail for all sales operations"""
    ACTION_TYPES = [
        ('sale_created', 'Sale Created'),
        ('sale_completed', 'Sale Completed'),
        ('sale_cancelled', 'Sale Cancelled'),
        ('return_initiated', 'Return Initiated'),
        ('return_approved', 'Return Approved'),
        ('return_processed', 'Return Processed'),
        ('void_authorized', 'Void Authorized'),
        ('stock_adjusted', 'Stock Adjusted'),
        ('price_modified', 'Price Modified'),
        ('discount_applied', 'Discount Applied'),
        ('manager_override', 'Manager Override'),
    ]
    
    log_id = models.CharField(max_length=50, unique=True, default=generate_audit_log_id)
    action_type = models.CharField(max_length=50, choices=ACTION_TYPES)
    
    # Related objects
    sale = models.ForeignKey(Sale, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_logs')
    user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='sales_audit_logs')
    
    # Change tracking
    field_name = models.CharField(max_length=100, blank=True)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    
    # Context
    description = models.TextField()
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    
    # Ghana compliance
    gra_compliant = models.BooleanField(default=True)
    
    created_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['sale', '-created_at']),
            models.Index(fields=['user', '-created_at']),
            models.Index(fields=['action_type', '-created_at']),
        ]
    
    def __str__(self):
        return f"{self.get_action_type_display()} - {self.created_at}"

class MobileMoneyTransaction(models.Model):
    """Mobile Money payment transactions (MTN, Vodafone, AirtelTigo)"""
    PROVIDER_CHOICES = [
        ('mtn', 'MTN Mobile Money'),
        ('vodafone', 'Vodafone Cash'),
        ('airteltigo', 'AirtelTigo Money'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('processing', 'Processing'),
        ('completed', 'Completed'),
        ('failed', 'Failed'),
        ('cancelled', 'Cancelled'),
    ]
    
    transaction_id = models.CharField(max_length=100, unique=True, default=generate_momo_transaction_id)
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, related_name='mobile_money_transactions')
    
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES)
    phone_number = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    
    # API response
    api_reference = models.CharField(max_length=100, blank=True)
    api_response = models.TextField(blank=True)
    
    # Timestamps
    initiated_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-initiated_at']
        indexes = [
            models.Index(fields=['sale', '-initiated_at']),
            models.Index(fields=['status', '-initiated_at']),
        ]
    
    def __str__(self):
        return f"{self.get_provider_display()} - {self.phone_number} - GH₵{self.amount}"

# ==================== INVOICE & RECEIPT MODELS ====================

class Receipt(models.Model):
    """Receipt for sales transactions"""
    RECEIPT_TYPES = [
        ('sale', 'Sale Receipt'),
        ('return', 'Return Receipt'),
        ('payment', 'Payment Receipt'),
        ('exchange', 'Exchange Receipt'),
    ]
    
    receipt_number = models.CharField(max_length=50, unique=True, default=generate_receipt_number)
    receipt_type = models.CharField(max_length=20, choices=RECEIPT_TYPES, default='sale')
    
    # Related transaction
    sale = models.ForeignKey(Sale, on_delete=models.PROTECT, null=True, blank=True, related_name='receipts')
    return_transaction = models.ForeignKey(ReturnTransaction, on_delete=models.PROTECT, null=True, blank=True, related_name='receipts')
    
    # Customer info
    customer = models.ForeignKey(Customer, on_delete=models.SET_NULL, null=True, blank=True)
    customer_name = models.CharField(max_length=200, blank=True)
    
    # Amounts
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhil_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    getfund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Payment info
    payment_method = models.CharField(max_length=20, choices=Sale.PAYMENT_METHODS, blank=True)
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    change_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # GRA compliance
    gra_reference = models.CharField(max_length=100, blank=True)
    is_fiscal = models.BooleanField(default=False)
    fiscal_device_id = models.CharField(max_length=100, blank=True)
    
    # Store info (can be from settings)
    store_name = models.CharField(max_length=200, default="Grocery Store")
    store_address = models.TextField(blank=True)
    store_phone = models.CharField(max_length=20, blank=True)
    store_email = models.EmailField(blank=True)
    store_tin = models.CharField(max_length=50, blank=True, help_text="GRA Tax Identification Number")
    
    # Metadata
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='receipts_issued')
    issued_at = models.DateTimeField(auto_now_add=True)
    printed_at = models.DateTimeField(null=True, blank=True)
    is_printed = models.BooleanField(default=False)
    
    class Meta:
        ordering = ['-issued_at']
        indexes = [
            models.Index(fields=['receipt_number']),
            models.Index(fields=['sale', '-issued_at']),
            models.Index(fields=['customer', '-issued_at']),
        ]
    
    def __str__(self):
        return f"Receipt {self.receipt_number} - GH₵{self.total_amount}"

class Invoice(models.Model):
    """Invoice for credit sales and wholesale orders"""
    INVOICE_TYPES = [
        ('tax', 'Tax Invoice'),
        ('proforma', 'Proforma Invoice'),
        ('credit', 'Credit Invoice'),
    ]
    
    invoice_number = models.CharField(max_length=50, unique=True)
    invoice_type = models.CharField(max_length=20, choices=INVOICE_TYPES, default='tax')
    
    # Related sale
    sale = models.OneToOneField(Sale, on_delete=models.PROTECT, related_name='invoice')
    
    # Customer info
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    billing_address = models.TextField()
    shipping_address = models.TextField(blank=True)
    
    # Amounts
    subtotal = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    nhil_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    getfund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_tax = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Payment terms
    payment_terms = models.CharField(max_length=100, default="Net 30 days")
    due_date = models.DateField()
    
    # GRA compliance
    gra_reference = models.CharField(max_length=100, blank=True)
    is_fiscal = models.BooleanField(default=False)
    vat_registration_number = models.CharField(max_length=50, blank=True)
    
    # Store info
    store_name = models.CharField(max_length=200, default="Grocery Store")
    store_address = models.TextField()
    store_phone = models.CharField(max_length=20, blank=True)
    store_email = models.EmailField(blank=True)
    store_tin = models.CharField(max_length=50, blank=True)
    
    # Status
    status = models.CharField(max_length=20, choices=Sale.STATUS_CHOICES, default='pending')
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='invoices_issued')
    issued_at = models.DateTimeField(auto_now_add=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    
    class Meta:
        ordering = ['-issued_at']
        indexes = [
            models.Index(fields=['invoice_number']),
            models.Index(fields=['customer', '-issued_at']),
            models.Index(fields=['status', '-issued_at']),
        ]
    
    def __str__(self):
        return f"Invoice {self.invoice_number} - GH₵{self.total_amount}"

class CreditNote(models.Model):
    """Credit note for returns and adjustments"""
    credit_note_number = models.CharField(max_length=50, unique=True, default=generate_credit_note_number)
    
    # Related return
    return_transaction = models.OneToOneField(ReturnTransaction, on_delete=models.PROTECT, related_name='credit_note')
    
    # Customer
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    
    # Amounts
    refund_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    tax_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_refund = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Reason
    reason = models.TextField()
    
    # GRA compliance
    gra_reference = models.CharField(max_length=100, blank=True)
    
    # Store info
    store_name = models.CharField(max_length=200, default="Grocery Store")
    store_address = models.TextField(blank=True)
    store_tin = models.CharField(max_length=50, blank=True)
    
    # Metadata
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='credit_notes_issued')
    issued_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-issued_at']
    
    def __str__(self):
        return f"Credit Note {self.credit_note_number} - GH₵{self.total_refund}"

class PaymentReceipt(models.Model):
    """Receipt for credit payments"""
    receipt_number = models.CharField(max_length=50, unique=True, default=generate_payment_receipt_number)
    
    # Customer
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    
    # Payment details
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, null=True, blank=True, related_name='payment_receipts')
    amount_paid = models.DecimalField(max_digits=12, decimal_places=2)
    payment_method = models.CharField(max_length=20, choices=Sale.PAYMENT_METHODS)
    payment_reference = models.CharField(max_length=100, blank=True, help_text="Check number, transaction ID, etc.")
    
    # Balance info
    previous_balance = models.DecimalField(max_digits=12, decimal_places=2)
    new_balance = models.DecimalField(max_digits=12, decimal_places=2)
    
    # Store info
    store_name = models.CharField(max_length=200, default="Grocery Store")
    store_address = models.TextField(blank=True)
    
    # Metadata
    issued_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='payment_receipts_issued')
    issued_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-issued_at']
    
    def __str__(self):
        return f"Payment Receipt {self.receipt_number} - GH₵{self.amount_paid}"

class CustomerStatement(models.Model):
    """Customer account statement"""
    statement_number = models.CharField(max_length=50, unique=True, default=generate_statement_number)
    
    # Customer
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT)
    
    # Period
    period_start = models.DateField()
    period_end = models.DateField()
    
    # Balances
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    closing_balance = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_charges = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    total_payments = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    
    # Store info
    store_name = models.CharField(max_length=200, default="Grocery Store")
    store_address = models.TextField(blank=True)
    
    # Metadata
    generated_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='statements_generated')
    generated_at = models.DateTimeField(auto_now_add=True)
    
    class Meta:
        ordering = ['-generated_at']
    
    def __str__(self):
        return f"Statement {self.statement_number} - {self.customer.name}"

class WasteInventory(models.Model):
    """Waste/Scrap inventory from non-restockable returns"""
    WASTE_CATEGORIES = [
        ('expired', 'Expired Product'),
        ('damaged', 'Damaged/Defective'),
        ('contaminated', 'Contaminated'),
        ('recalled', 'Recalled Item'),
        ('opened_unsellable', 'Opened/Unsellable'),
        ('other', 'Other'),
    ]
    
    STATUS_CHOICES = [
        ('pending', 'Pending Disposal'),
        ('supplier_credit', 'Supplier Credit Claimed'),
        ('destroyed', 'Destroyed'),
        ('donated', 'Donated'),
        ('disposed', 'Disposed'),
    ]
    
    waste_id = models.CharField(max_length=50, unique=True, default=generate_waste_id)
    
    # Source return
    return_item = models.OneToOneField(ReturnTransactionItem, on_delete=models.PROTECT, related_name='waste_record', null=True, blank=True)
    return_transaction = models.ForeignKey(ReturnTransaction, on_delete=models.SET_NULL, null=True, blank=True, related_name='waste_items')
    
    # Product details
    product = models.ForeignKey('inventory.Product', on_delete=models.PROTECT, related_name='waste_records')
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_cost = models.DecimalField(max_digits=10, decimal_places=2, help_text="Original cost of the item")
    total_cost = models.DecimalField(max_digits=12, decimal_places=2, help_text="Total cost of wasted inventory")
    
    # Waste details
    category = models.CharField(max_length=20, choices=WASTE_CATEGORIES)
    reason = models.CharField(max_length=200, help_text="Reason for waste")
    condition_notes = models.TextField(blank=True, help_text="Detailed condition description")
    
    # Supplier credit
    supplier_credit_claimed = models.BooleanField(default=False)
    supplier_credit_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    supplier_credit_reference = models.CharField(max_length=100, blank=True)
    supplier_credit_date = models.DateTimeField(null=True, blank=True)
    
    # Disposal
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    disposal_method = models.CharField(max_length=100, blank=True, help_text="How was this disposed?")
    disposal_date = models.DateTimeField(null=True, blank=True)
    disposal_notes = models.TextField(blank=True)
    
    # Financial impact
    financial_loss = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Net financial loss after supplier credit")
    
    # Metadata
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='waste_items_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['product', '-created_at']),
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['category', '-created_at']),
        ]
    
    def __str__(self):
        return f"Waste {self.waste_id} - {self.product.name} x {self.quantity}"
    
    def save(self, *args, **kwargs):
        """Calculate total cost and financial loss"""
        self.total_cost = self.quantity * self.unit_cost
        self.financial_loss = self.total_cost - self.supplier_credit_amount
        super().save(*args, **kwargs)
