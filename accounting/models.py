from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from decimal import Decimal


class ExpenseCategory(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    budget_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = 'Expense Categories'
        ordering = ['name']

    def __str__(self):
        return self.name


def generate_expense_id():
    """Generate unique expense ID e.g. EXP-20240210-0001"""
    from django.utils import timezone
    today = timezone.now().strftime('%Y%m%d')
    prefix = f'EXP-{today}-'
    last = Expense.objects.filter(expense_id__startswith=prefix).order_by('-expense_id').values_list('expense_id', flat=True).first()
    if last:
        try:
            num = int(last.split('-')[-1]) + 1
        except (ValueError, IndexError):
            num = 1
    else:
        num = 1
    return f'{prefix}{num:04d}'


class Expense(models.Model):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('pending', 'Pending Approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank', 'Bank Transfer'),
        ('check', 'Check'),
        ('card', 'Card'),
        ('mobile_money', 'Mobile Money'),
        ('other', 'Other'),
    ]

    expense_id = models.CharField(max_length=50, unique=True, blank=True, null=True,
                                   help_text='Unique expense reference e.g. EXP-20240210-0001')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    category = models.ForeignKey(ExpenseCategory, on_delete=models.PROTECT)
    description = models.TextField()
    vendor = models.CharField(max_length=200, blank=True)
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash')
    expense_date = models.DateField()
    receipt = models.ImageField(upload_to='expense_receipts/%Y/%m/', blank=True, null=True,
                                help_text='Receipt/upload document')
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='expenses_recorded')
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='expenses_approved')
    approved_at = models.DateTimeField(null=True, blank=True)
    approval_notes = models.TextField(blank=True)
    is_approved = models.BooleanField(default=False)
    requires_approval = models.BooleanField(default=False)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')
    # VAT/input tax (Ghana: input VAT on qualifying expenses)
    tax_code = models.CharField(max_length=20, blank=True, help_text='Tax code if VAT-applicable')
    vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='VAT on this expense if any')
    input_vat_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                           help_text='Input VAT claimable (same as vat_amount for VAT-registered)')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-expense_date', '-created_at']
        indexes = [
            models.Index(fields=['-expense_date']),
            models.Index(fields=['category', '-expense_date']),
            models.Index(fields=['status', '-expense_date']),
        ]

    def save(self, *args, **kwargs):
        if not self.expense_id:
            self.expense_id = generate_expense_id()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.expense_id or self.id} - {self.category.name} - GH₵{self.amount} - {self.expense_date}"


class TaxRate(models.Model):
    """Tax Master: configurable tax on goods (VAT, NHIL, GETFund, other). Used for POS, receipts, and Input/Output VAT reporting."""
    RATE_TYPE_CHOICES = [
        ('percentage', 'Percentage (%)'),
        ('fixed', 'Fixed Amount'),
    ]
    CODE_CHOICES = [
        ('VAT', 'VAT (Value Added Tax)'),
        ('NHIL', 'NHIL (National Health Insurance Levy)'),
        ('GETFUND', 'GETFund (Ghana Education Trust Fund)'),
        ('OTHER', 'Other / Additional Tax'),
    ]
    code = models.CharField(max_length=20, unique=True, choices=CODE_CHOICES)
    name = models.CharField(max_length=100, help_text='Display name e.g. VAT 12.5%')
    rate_type = models.CharField(max_length=20, choices=RATE_TYPE_CHOICES, default='percentage')
    rate_percent = models.DecimalField(
        max_digits=6, decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
        default=Decimal('0'),
        help_text='Rate as percentage e.g. 12.5 for 12.5% (used when rate_type=percentage)'
    )
    fixed_amount = models.DecimalField(
        max_digits=10, decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
        null=True, blank=True, default=None,
        help_text='Fixed tax amount per unit (used when rate_type=fixed)'
    )
    is_vat = models.BooleanField(
        default=False,
        help_text='Yes = used for Input/Output VAT reporting. Only one tax should be VAT.'
    )
    is_active = models.BooleanField(default=True)
    effective_from = models.DateField(null=True, blank=True, help_text='Valid from (optional)')
    valid_to = models.DateField(null=True, blank=True, help_text='Valid to (optional); tax available only within Valid From–Valid To')
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ['code']

    def __str__(self):
        if self.rate_type == 'percentage':
            return f"{self.name} ({self.rate_percent}%)"
        return f"{self.name} (fixed {self.fixed_amount})"

    def is_valid_for_date(self, d=None):
        """Return True if this tax is active and d is within effective_from and valid_to."""
        from datetime import date
        if not self.is_active:
            return False
        d = d or date.today()
        if self.effective_from is not None and d < self.effective_from:
            return False
        if self.valid_to is not None and d > self.valid_to:
            return False
        return True

    @property
    def rate_decimal(self):
        """Rate as decimal multiplier e.g. 0.125 for 12.5% (for percentage type)."""
        return (self.rate_percent / Decimal('100')).quantize(Decimal('0.0001'))

    def get_percent_for_calculation(self):
        """Return effective rate as percentage for tax-inclusive/exclusive formulas (percentage type only)."""
        if self.rate_type == 'percentage':
            return self.rate_percent
        return Decimal('0')


class VATCalculation(models.Model):
    """Legacy VAT calculation - prefer VATReturn for GRA-compliant returns."""
    period_start = models.DateField()
    period_end = models.DateField()
    sales_vat = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    purchase_vat = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    net_vat = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    filing_date = models.DateField(null=True, blank=True)
    is_filed = models.BooleanField(default=False)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_end']

    def __str__(self):
        return f"VAT {self.period_start} to {self.period_end} - GH₵{self.net_vat}"

    def calculate_net_vat(self):
        self.net_vat = self.sales_vat - self.purchase_vat
        return self.net_vat


class VATReturn(models.Model):
    """GRA-compliant VAT return (Ghana)."""
    FILING_STATUS = [
        ('draft', 'Draft'),
        ('calculated', 'Calculated'),
        ('filed', 'Filed'),
        ('paid', 'Paid'),
    ]
    PERIOD_TYPE = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
    ]

    vat_registration_number = models.CharField(max_length=50, blank=True,
                                               help_text='GRA VAT registration number')
    business = models.ForeignKey(
        'sales.Business',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='vat_returns',
        help_text='Optional: limit sales/inventory figures to this business. Leave blank for all.',
    )
    period_start = models.DateField()
    period_end = models.DateField()
    period_type = models.CharField(max_length=20, choices=PERIOD_TYPE, default='monthly')
    # Output VAT (sales) — from Tax Management snapshots (SaleTax)
    output_vat = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Output VAT-like tax (SaleTax category VAT_LIKE).',
    )
    output_vat_nhil = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='NHIL-style levies on sales')
    output_vat_getfund = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='GETFund/COVID-style levies on sales')
    output_levies_other = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Other non–VAT-like output taxes (names not matching NHIL/GETFund/COVID).',
    )
    # Input VAT — inventory (PurchaseTax / legacy) + expenses
    input_vat_inventory = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Input VAT-like from purchases (PurchaseTax + legacy movements).',
    )
    input_vat_expenses = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Input VAT from approved expenses in period.',
    )
    input_vat = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Total claimable input VAT (inventory + expenses) for net calculation.',
    )
    other_input_taxes = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Non–VAT-like purchase taxes (informational; not in net VAT).',
    )
    # Net
    net_vat_payable = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    filing_status = models.CharField(max_length=20, choices=FILING_STATUS, default='draft')
    filed_at = models.DateTimeField(null=True, blank=True)
    gra_reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    # Snapshots at generation (audit / GRA-style header)
    taxpayer_snapshot_name = models.CharField(max_length=200, blank=True)
    taxpayer_snapshot_tin = models.CharField(max_length=50, blank=True)
    snapshot_total_sales_amount = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        help_text='Sum of completed sale totals in scope for the period.',
    )
    snapshot_taxable_supplies = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        help_text='Sum of (subtotal − discount) for standard-rated completed sales in scope.',
    )
    snapshot_exempt_zero_rated_sales = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        help_text='Sum of sale totals for exempt / zero-rated supplies in scope.',
    )
    snapshot_total_purchase_cost = models.DecimalField(
        max_digits=14, decimal_places=2, default=0,
        help_text='Sum of purchase movement costs in scope for the period.',
    )
    require_supplier_invoice_for_input = models.BooleanField(
        default=False,
        help_text='If True, input VAT included only where supplier invoice ref is on the stock movement.',
    )
    adjustments_total = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text='Prior-period corrections, penalties, credits (positive increases amount due to GRA).',
    )
    declared_by_name = models.CharField(max_length=200, blank=True)
    declared_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, related_name='vat_returns_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-period_end']
        constraints = [
            models.UniqueConstraint(
                fields=['period_start', 'period_end', 'business'],
                name='accounting_vatreturn_period_business_uniq',
            ),
        ]

    def __str__(self):
        return f"VAT Return {self.period_start} to {self.period_end} - GH₵{self.net_vat_payable}"

    def calculate_net(self):
        self.net_vat_payable = self.output_vat - self.input_vat
        return self.net_vat_payable

    @property
    def final_vat_position(self):
        """Net VAT after manual adjustments (penalties, prior period, etc.)."""
        return (self.net_vat_payable or Decimal('0')) + (self.adjustments_total or Decimal('0'))


class FinancialPeriod(models.Model):
    """Accounting period (monthly, quarterly, yearly) for closing."""
    PERIOD_TYPES = [
        ('monthly', 'Monthly'),
        ('quarterly', 'Quarterly'),
        ('yearly', 'Yearly'),
    ]
    STATUS_CHOICES = [
        ('open', 'Open'),
        ('closed', 'Closed'),
    ]

    name = models.CharField(max_length=100)
    period_start = models.DateField()
    period_end = models.DateField()
    period_type = models.CharField(max_length=20, choices=PERIOD_TYPES, default='monthly')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='open')
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='periods_closed')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_end']
        indexes = [models.Index(fields=['period_start', 'period_end'])]

    def __str__(self):
        return f"{self.name} ({self.period_start} to {self.period_end})"


class FixedAsset(models.Model):
    """Fixed assets for depreciation."""
    DEPRECIATION_METHODS = [
        ('straight_line', 'Straight Line'),
        ('reducing_balance', 'Reducing Balance'),
    ]

    name = models.CharField(max_length=200)
    purchase_date = models.DateField()
    purchase_cost = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    useful_life_years = models.PositiveIntegerField(default=5)
    depreciation_method = models.CharField(max_length=30, choices=DEPRECIATION_METHODS, default='straight_line')
    current_value = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                       help_text='Net book value; updated by depreciation')
    residual_value = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-purchase_date']

    def __str__(self):
        return f"{self.name} - GH₵{self.current_value or self.purchase_cost}"

    def save(self, *args, **kwargs):
        if not self.current_value and self.purchase_cost:
            self.current_value = self.purchase_cost
        super().save(*args, **kwargs)


class DepreciationEntry(models.Model):
    """Depreciation charge per period per asset."""
    asset = models.ForeignKey(FixedAsset, on_delete=models.CASCADE, related_name='depreciation_entries')
    period_start = models.DateField()
    period_end = models.DateField()
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    entry_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-period_end', '-entry_date']
        unique_together = [['asset', 'period_start', 'period_end']]

    def __str__(self):
        return f"{self.asset.name} - {self.period_end} - GH₵{self.amount}"


class Budget(models.Model):
    """Budget per category per period for comparison with actual."""
    category = models.ForeignKey(ExpenseCategory, on_delete=models.CASCADE, related_name='budgets')
    period_start = models.DateField()
    period_end = models.DateField()
    budgeted_amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))])
    actual_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                        help_text='Can be updated from actual expenses or left to compute on the fly')
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-period_end']
        unique_together = [['category', 'period_start', 'period_end']]

    def __str__(self):
        return f"{self.category.name} - {self.period_end} - GH₵{self.budgeted_amount}"


class CustomerPayment(models.Model):
    """Customer payment for allocation to invoices/receivables."""
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank', 'Bank Transfer'),
        ('check', 'Check'),
        ('mobile_money', 'Mobile Money'),
        ('other', 'Other'),
    ]

    customer = models.ForeignKey('sales.Customer', on_delete=models.PROTECT, related_name='accounting_payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='cash')
    payment_date = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='customer_payments_recorded')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-payment_date']

    def __str__(self):
        return f"{self.customer.name} - GH₵{self.amount} - {self.payment_date}"


class PaymentAllocation(models.Model):
    """Allocation of a customer payment to specific receivable(s)."""
    payment = models.ForeignKey(CustomerPayment, on_delete=models.CASCADE, related_name='allocations')
    receivable = models.ForeignKey('accounting.Receivable', on_delete=models.PROTECT, related_name='allocations')
    amount_allocated = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Payment {self.payment.id} -> Receivable {self.receivable.id} GH₵{self.amount_allocated}"

class Receivable(models.Model):
    customer = models.ForeignKey('sales.Customer', on_delete=models.PROTECT, related_name='receivables')
    invoice = models.ForeignKey('sales.Sale', on_delete=models.PROTECT, related_name='receivables')
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    due_date = models.DateField()
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, default='pending')  # pending, partial, paid, overdue
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['due_date']
        indexes = [
            models.Index(fields=['due_date']),
            models.Index(fields=['status', 'due_date']),
        ]
    
    def __str__(self):
        return f"{self.customer.name} - ${self.balance} - Due: {self.due_date}"
    
    def update_status(self):
        from django.utils import timezone
        today = timezone.now().date()
        if self.balance <= 0:
            self.status = 'paid'
        elif self.paid_amount > 0:
            self.status = 'partial'
        elif self.due_date < today:
            self.status = 'overdue'
        else:
            self.status = 'pending'
        self.save()

class Payable(models.Model):
    supplier = models.ForeignKey('inventory.Supplier', on_delete=models.PROTECT, related_name='payables')
    invoice_number = models.CharField(max_length=100)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    due_date = models.DateField()
    paid_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    balance = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=20, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    
    class Meta:
        ordering = ['due_date']
    
    def __str__(self):
        return f"{self.supplier.name} - ${self.balance} - Due: {self.due_date}"

    def update_status(self):
        from django.utils import timezone
        today = timezone.now().date()
        if self.balance <= 0:
            self.status = 'paid'
        elif self.paid_amount > 0:
            self.status = 'partial'
        elif self.due_date < today:
            self.status = 'overdue'
        else:
            self.status = 'pending'
        self.save()


class SupplierPayment(models.Model):
    """Supplier payment header for allocations to payables."""
    PAYMENT_METHODS = [
        ('cash', 'Cash'),
        ('bank', 'Bank Transfer'),
        ('check', 'Check'),
        ('mobile_money', 'Mobile Money'),
        ('other', 'Other'),
    ]

    supplier = models.ForeignKey('inventory.Supplier', on_delete=models.PROTECT, related_name='supplier_payments')
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='bank')
    payment_date = models.DateField()
    reference = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='supplier_payments_recorded')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-payment_date', '-created_at']

    def __str__(self):
        return f"{self.supplier.name} - GH₵{self.amount} - {self.payment_date}"


class SupplierPaymentAllocation(models.Model):
    """Allocation of one supplier payment to one payable invoice."""
    payment = models.ForeignKey(SupplierPayment, on_delete=models.CASCADE, related_name='allocations')
    payable = models.ForeignKey('accounting.Payable', on_delete=models.PROTECT, related_name='allocations')
    amount_allocated = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0.01'))])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"SupplierPayment {self.payment.id} -> Payable {self.payable.id} GH₵{self.amount_allocated}"


# ---------------------------------------------------------------------------
# Generic per-business taxes (accountant module only; POS read-only + snapshots)
# ---------------------------------------------------------------------------


class Tax(models.Model):
    """
    Output tax definition owned by a business (not a global catalogue).
    Rate is a decimal fraction (0.125 = 12.5%). Category drives VAT vs other reporting.
    """
    class Category(models.TextChoices):
        VAT_LIKE = 'VAT_LIKE', 'VAT-like (output/input VAT reporting)'
        NON_VAT = 'NON_VAT', 'Government levy (not part of VAT)'
        CHARGE = 'CHARGE', 'Service or private charge'

    business = models.ForeignKey(
        'sales.Business',
        on_delete=models.CASCADE,
        related_name='taxes',
    )
    name = models.CharField(max_length=100)
    rate = models.DecimalField(
        max_digits=10,
        decimal_places=6,
        validators=[MinValueValidator(Decimal('0'))],
        help_text='Decimal fraction e.g. 0.125 for 12.5%',
    )
    category = models.CharField(
        max_length=16,
        choices=Category.choices,
        default=Category.VAT_LIKE,
        db_index=True,
        help_text='VAT_LIKE rolls into VAT returns; other categories are reported separately.',
    )
    active = models.BooleanField(
        default=True,
        help_text='Inactive taxes are ignored at POS and on new purchases.',
    )
    mandatory = models.BooleanField(
        default=False,
        help_text='Advisory flag for accountants.',
    )
    effective_from = models.DateField(
        null=True,
        blank=True,
        help_text='First date this rate applies (inclusive). Empty = no start limit.',
    )
    valid_to = models.DateField(
        null=True,
        blank=True,
        help_text='Last date this rate applies (inclusive). Empty = no end limit.',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['business', 'name']
        verbose_name_plural = 'Taxes'
        constraints = [
            models.UniqueConstraint(fields=['business', 'name'], name='uniq_tax_business_name'),
        ]

    def __str__(self):
        pct = (self.rate or Decimal('0')) * Decimal('100')
        return f'{self.business.name} — {self.name} ({pct:.4g}%)'


class TaxDeletionLog(models.Model):
    """Audit trail for tax deactivation/deletion actions."""
    tax = models.ForeignKey(
        Tax,
        on_delete=models.PROTECT,
        related_name='deletion_logs',
    )
    deleted_by = models.ForeignKey(
        User,
        on_delete=models.PROTECT,
        related_name='tax_deletions',
    )
    deleted_at = models.DateTimeField(auto_now_add=True)
    reason = models.CharField(max_length=255, blank=True)
    tax_name_snapshot = models.CharField(max_length=100)
    tax_rate_snapshot = models.DecimalField(max_digits=10, decimal_places=6)
    tax_category_snapshot = models.CharField(max_length=16)
    business_name_snapshot = models.CharField(max_length=200)

    class Meta:
        ordering = ['-deleted_at']
        verbose_name = 'Tax deletion log'
        verbose_name_plural = 'Tax deletion logs'

    def __str__(self):
        return f'{self.tax_name_snapshot} deleted by {self.deleted_by} at {self.deleted_at:%Y-%m-%d %H:%M}'


class PurchaseTax(models.Model):
    """
    Input tax snapshot per purchase movement (mirrors SaleTax for sales).
    Only lines with category VAT_LIKE count toward input VAT on returns.
    """
    movement = models.ForeignKey(
        'inventory.StockMovement',
        on_delete=models.CASCADE,
        related_name='purchase_taxes',
    )
    business = models.ForeignKey(
        'sales.Business',
        on_delete=models.PROTECT,
        related_name='purchase_taxes',
    )
    tax_name = models.CharField(max_length=100)
    tax_rate = models.DecimalField(max_digits=10, decimal_places=6)
    tax_amount = models.DecimalField(max_digits=12, decimal_places=2)
    tax_category = models.CharField(max_length=16, choices=Tax.Category.choices, default=Tax.Category.VAT_LIKE)

    class Meta:
        ordering = ['movement', 'id']

    def __str__(self):
        return f'{self.movement.movement_id} — {self.tax_name}: {self.tax_amount}'
