"""
Payroll module: Employee and SalaryPayment models.
Admin: full CRUD employees. Accountant: read employees, create payments.
Payments auto-create Expense when status = paid.
"""
from django.db import models
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator
from django.utils import timezone
from decimal import Decimal


def generate_employee_id():
    """Generate unique employee ID e.g. EMP-001"""
    last = Employee.objects.order_by('-id').values_list('employee_id', flat=True).first()
    if last and last.startswith('EMP-'):
        try:
            num = int(last.split('-')[1]) + 1
        except (ValueError, IndexError):
            num = 1
    else:
        num = 1
    return f'EMP-{num:03d}'


def generate_payment_id():
    """Generate unique payment ID e.g. SAL-202401-001"""
    prefix = f"SAL-{timezone.now().strftime('%Y%m')}-"
    last = SalaryPayment.objects.filter(payment_id__startswith=prefix).order_by('-payment_id').values_list('payment_id', flat=True).first()
    if last:
        try:
            num = int(last.split('-')[-1]) + 1
        except (ValueError, IndexError):
            num = 1
    else:
        num = 1
    return f'{prefix}{num:03d}'


class Employee(models.Model):
    """Employee record. Admin: full CRUD. Accountant: read-only."""
    employee_id = models.CharField(max_length=20, unique=True, blank=True, editable=False)
    name = models.CharField(max_length=200)
    position = models.CharField(max_length=100, help_text='e.g. Cashier, Stock Keeper')
    department = models.CharField(max_length=100, blank=True)
    hire_date = models.DateField()
    is_active = models.BooleanField(default=True)
    is_archived = models.BooleanField(default=False, help_text='Archived employees are no longer workers; they appear only in Archives.')
    monthly_salary = models.DecimalField(
        max_digits=12, decimal_places=2,
        validators=[MinValueValidator(Decimal('0'))],
        default=Decimal('0')
    )
    # Ghana fields (optional)
    tin_number = models.CharField(max_length=50, blank=True)
    ssnit_number = models.CharField(max_length=50, blank=True)
    bank_name = models.CharField(max_length=100, blank=True)
    bank_account = models.CharField(max_length=50, blank=True)
    created_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='employees_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.employee_id:
            self.employee_id = generate_employee_id()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.employee_id} - {self.name}"


class SalaryPayment(models.Model):
    """Salary payment. Accountant creates; when status=paid, an Expense is created."""
    PAYMENT_METHODS = [
        ('bank', 'Bank Transfer'),
        ('cash', 'Cash'),
        ('cheque', 'Cheque'),
        ('momo', 'Mobile Money'),
    ]
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('approved', 'Approved'),
        ('paid', 'Paid'),
        ('cancelled', 'Cancelled'),
    ]

    payment_id = models.CharField(max_length=30, unique=True, blank=True, editable=False)
    employee = models.ForeignKey(Employee, on_delete=models.PROTECT, related_name='salary_payments')
    payment_period = models.CharField(max_length=50, help_text='e.g. January 2024')
    payment_date = models.DateField()

    # Earnings
    basic_salary = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    overtime = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    bonus = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    total_earnings = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), editable=False)

    # Deductions
    paye_tax = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    employee_ssnit = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    employer_ssnit = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    other_deductions = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal('0'))], default=Decimal('0'))
    total_deductions = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), editable=False)

    net_pay = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0'), editable=False)

    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHODS, default='bank')
    reference = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft')

    expense = models.OneToOneField(
        'accounting.Expense',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='salary_payment'
    )
    approved_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='salary_payments_approved')
    created_by = models.ForeignKey(User, on_delete=models.PROTECT, related_name='salary_payments_created')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-payment_date', '-created_at']
        unique_together = [['employee', 'payment_period']]

    def save(self, *args, **kwargs):
        if not self.payment_id:
            self.payment_id = generate_payment_id()
        self.total_earnings = self.basic_salary + self.overtime + self.bonus
        self.total_deductions = self.paye_tax + self.employee_ssnit + self.other_deductions
        self.net_pay = self.total_earnings - self.total_deductions
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.payment_id} - {self.employee.name} - {self.payment_period}"
