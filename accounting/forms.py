from django import forms
from django.core.exceptions import ValidationError
from sales.models import Business

from .models import (
    Expense, ExpenseCategory, TaxRate, Tax, VATCalculation, VATReturn,
    Receivable, Payable, CustomerPayment, PaymentAllocation, SupplierPayment,
    FinancialPeriod, FixedAsset, DepreciationEntry, Budget,
)

class ExpenseForm(forms.ModelForm):
    """Form for recording/editing expenses with VAT fields."""
    class Meta:
        model = Expense
        fields = [
            'amount', 'category', 'description', 'vendor', 'payment_method',
            'expense_date', 'receipt', 'tax_code', 'vat_amount', 'input_vat_amount',
            'status', 'requires_approval',
        ]
        widgets = {
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'vendor': forms.TextInput(attrs={'class': 'form-control'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'expense_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'receipt': forms.FileInput(attrs={'class': 'form-control', 'accept': 'image/*,.pdf'}),
            'tax_code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. VAT'}),
            'vat_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0'}),
            'input_vat_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0'}),
            'status': forms.Select(attrs={'class': 'form-select'}),
            'requires_approval': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class ExpenseCategoryForm(forms.ModelForm):
    """Form for expense categories"""
    class Meta:
        model = ExpenseCategory
        fields = ['name', 'description', 'budget_amount', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'budget_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class TaxForm(forms.ModelForm):
    """Per-business output taxes — accountant only; POS is read-only."""

    class Meta:
        model = Tax
        fields = [
            'business', 'name', 'rate', 'category', 'active', 'mandatory',
            'effective_from', 'valid_to',
        ]
        help_texts = {
            'business': 'Tax belongs to this legal entity / store profile.',
            'rate': 'Decimal fraction (e.g. 0.125 = 12.5%). POS applies automatically; cashiers cannot edit.',
            'category': 'VAT_LIKE feeds VAT returns; other categories are reported separately from VAT.',
            'mandatory': 'Advisory flag for accountants.',
            'effective_from': 'Optional. First day this definition applies.',
            'valid_to': 'Optional. Last day this definition applies.',
        }
        widgets = {
            'business': forms.Select(attrs={'class': 'form-select'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. VAT 12.5%'}),
            'rate': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.000001', 'min': '0', 'placeholder': '0.125 = 12.5%'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'mandatory': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'effective_from': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'valid_to': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

    def clean(self):
        data = super().clean()
        business = data.get('business')
        name = (data.get('name') or '').strip()
        eff = data.get('effective_from')
        end = data.get('valid_to')
        if eff and end and eff > end:
            raise ValidationError('Effective from must be on or before valid to.')
        if business and name:
            qs = Tax.objects.filter(business=business, name=name)
            if self.instance and self.instance.pk:
                qs = qs.exclude(pk=self.instance.pk)
            if qs.exists():
                raise ValidationError({'name': 'This business already has a tax with that name.'})
        return data


class TaxRateForm(forms.ModelForm):
    """Create or update tax on goods (VAT, NHIL, GETFund, other). Tax Master for POS and Input/Output VAT."""
    class Meta:
        model = TaxRate
        fields = [
            'code', 'name', 'rate_type', 'rate_percent', 'fixed_amount',
            'is_vat', 'is_active', 'effective_from', 'valid_to', 'notes'
        ]
        widgets = {
            'code': forms.Select(attrs={'class': 'form-select'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. VAT 12.5%'}),
            'rate_type': forms.Select(attrs={'class': 'form-select'}),
            'rate_percent': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'fixed_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0', 'placeholder': 'Fixed amount'}),
            'is_vat': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'effective_from': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'valid_to': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def clean(self):
        data = super().clean()
        rate_type = data.get('rate_type')
        if rate_type == 'percentage':
            if not data.get('rate_percent') and data.get('rate_percent') != 0:
                self.add_error('rate_percent', 'Rate % is required for percentage type.')
        elif rate_type == 'fixed':
            if data.get('fixed_amount') is None or data.get('fixed_amount') == 0:
                self.add_error('fixed_amount', 'Fixed amount is required for fixed type.')
        return data


class VATCalculationForm(forms.ModelForm):
    """Form for VAT calculation"""
    class Meta:
        model = VATCalculation
        fields = ['period_start', 'period_end']
        widgets = {
            'period_start': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'period_end': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }


class VATReturnForm(forms.ModelForm):
    """GRA VAT return — figures from Tax Management (SaleTax / PurchaseTax) + expenses."""

    class Meta:
        model = VATReturn
        fields = [
            'vat_registration_number', 'business', 'period_start', 'period_end', 'period_type',
            'require_supplier_invoice_for_input', 'adjustments_total', 'notes',
        ]
        widgets = {
            'vat_registration_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'GRA VAT Reg No'}),
            'business': forms.Select(attrs={'class': 'form-select'}),
            'period_start': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'period_end': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'period_type': forms.Select(attrs={'class': 'form-select'}),
            'require_supplier_invoice_for_input': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'adjustments_total': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['business'].required = False
        self.fields['business'].empty_label = 'All businesses'
        self.fields['business'].queryset = Business.objects.order_by('name')
        self.fields['business'].help_text = (
            'Optional. If set, sales and inventory input VAT use this business only. '
            'Expense input VAT is included only when “All businesses” is selected.'
        )
        self.fields['require_supplier_invoice_for_input'].help_text = (
            'If checked, only purchase movements with a supplier invoice number count toward input VAT.'
        )
        self.fields['adjustments_total'].help_text = (
            'Optional. Penalties, prior-period corrections (positive = more payable to GRA).'
        )
        self.fields['adjustments_total'].required = False


class VATReturnUpdateForm(forms.ModelForm):
    """Post-generation adjustments and declaration."""

    class Meta:
        model = VATReturn
        fields = ['adjustments_total', 'declared_by_name', 'notes', 'filing_status']
        widgets = {
            'adjustments_total': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'declared_by_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Name of authorised person'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'filing_status': forms.Select(attrs={'class': 'form-select'}),
        }


class FinancialReportParamForm(forms.Form):
    """Financial report parameters (P&L, Balance Sheet, Cash Flow)."""
    REPORT_TYPES = [
        ('pl', 'Profit & Loss'),
        ('balance_sheet', 'Balance Sheet'),
        ('cash_flow', 'Cash Flow'),
    ]
    report_type = forms.ChoiceField(choices=REPORT_TYPES, widget=forms.Select(attrs={'class': 'form-select'}))
    date_from = forms.DateField(widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))
    date_to = forms.DateField(widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))
    compare_previous = forms.BooleanField(required=False, initial=True,
                                          widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}))
    export_format = forms.ChoiceField(
        choices=[('html', 'View in browser'), ('pdf', 'PDF'), ('excel', 'Excel'), ('csv', 'CSV')],
        widget=forms.Select(attrs={'class': 'form-select'})
    )


class CustomerPaymentForm(forms.ModelForm):
    """Customer payment entry for allocation to invoices."""
    class Meta:
        model = CustomerPayment
        fields = ['customer', 'amount', 'payment_method', 'payment_date', 'reference', 'notes']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'reference': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class PaymentAllocationForm(forms.Form):
    """Allocate payment to specific receivable(s)."""
    receivable_id = forms.IntegerField(widget=forms.HiddenInput())
    amount_allocated = forms.DecimalField(max_digits=12, decimal_places=2,
                                           widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}))


class SupplierPaymentForm(forms.ModelForm):
    """Supplier payment entry for allocation to open payables."""
    class Meta:
        model = SupplierPayment
        fields = ['supplier', 'amount', 'payment_method', 'payment_date', 'reference', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'reference': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }


class BankReconciliationForm(forms.Form):
    """Bank reconciliation - upload statement CSV and match."""
    statement_file = forms.FileField(
        label='Upload bank statement (CSV)',
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.csv'})
    )
    account_name = forms.CharField(max_length=100, required=False,
                                  widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Account name'}))
    statement_date = forms.DateField(required=False,
                                     widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}))

class ReceivableForm(forms.ModelForm):
    """Form for receivables"""
    class Meta:
        model = Receivable
        fields = ['customer', 'invoice', 'amount', 'due_date']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-select'}),
            'invoice': forms.Select(attrs={'class': 'form-select'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }

class PayableForm(forms.ModelForm):
    """Form for payables"""
    class Meta:
        model = Payable
        fields = ['supplier', 'invoice_number', 'amount', 'due_date']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select'}),
            'invoice_number': forms.TextInput(attrs={'class': 'form-control'}),
            'amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'due_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        }
