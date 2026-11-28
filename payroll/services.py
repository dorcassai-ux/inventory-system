"""
Payroll business logic: create accounting Expense when a salary payment is marked Paid.
"""
from decimal import Decimal
from django.db import transaction

# Map payroll payment_method to accounting.Expense PAYMENT_METHODS
PAYMENT_METHOD_MAP = {
    'bank': 'bank',
    'cash': 'cash',
    'cheque': 'check',
    'momo': 'other',
}


def create_expense_for_salary_payment(salary_payment, recorded_by):
    """
    When a SalaryPayment status is set to 'paid', create an Expense record.
    Amount = net_pay + employer_ssnit (employer cost).
    Category = "Salaries". Link payment to expense via salary_payment.expense.
    """
    from accounting.models import Expense, ExpenseCategory

    category, _ = ExpenseCategory.objects.get_or_create(
        name='Salaries',
        defaults={'description': 'Employee salary and related costs', 'is_active': True}
    )
    amount = salary_payment.net_pay + (salary_payment.employer_ssnit or Decimal('0'))
    description = f"Salary payment for {salary_payment.employee.name} – {salary_payment.payment_period}"
    payment_method = PAYMENT_METHOD_MAP.get(salary_payment.payment_method, 'other')

    with transaction.atomic():
        expense = Expense.objects.create(
            amount=amount,
            category=category,
            description=description,
            vendor=salary_payment.employee.name or '',
            payment_method=payment_method,
            expense_date=salary_payment.payment_date,
            recorded_by=recorded_by,
            approved_by=recorded_by,
            is_approved=True,
            status='approved',
            requires_approval=False,
        )
        salary_payment.expense = expense
        salary_payment.save(update_fields=['expense'])
    return expense
