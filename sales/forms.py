from django import forms
from django.core.validators import MinValueValidator
from decimal import Decimal
from .models import (
    Customer, Sale, SaleItem, Return, ReturnItem, CashDrawer, LoyaltyProgram,
    Cart, CartItem, DraftCart, ReturnTransaction, ReturnTransactionItem,
    VoidTransaction, MobileMoneyTransaction
)
from inventory.models import Product

class POSForm(forms.Form):
    """Form for Point of Sale"""
    product_barcode = forms.CharField(
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Scan or enter barcode'}),
        help_text="Scan barcode or enter product code"
    )
    product_id = forms.IntegerField(
        required=False,
        widget=forms.HiddenInput()
    )
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=0.001,
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'})
    )
    customer_phone = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Customer phone (optional)'})
    )
    discount_percent = forms.DecimalField(
        max_digits=5,
        decimal_places=2,
        min_value=0,
        max_value=100,
        required=False,
        initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )

class CustomerForm(forms.ModelForm):
    """Form for customer registration"""
    class Meta:
        model = Customer
        fields = ['name', 'phone', 'email', 'address', 'customer_type', 'credit_limit']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'customer_type': forms.Select(attrs={'class': 'form-select'}),
            'credit_limit': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }

class SaleForm(forms.ModelForm):
    """Form for sales"""
    class Meta:
        model = Sale
        fields = ['customer', 'customer_name', 'payment_method', 'notes']
        widgets = {
            'customer': forms.Select(attrs={'class': 'form-select'}),
            'customer_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Walk-in customer'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

class ReturnForm(forms.ModelForm):
    """Form for returns"""
    class Meta:
        model = Return
        fields = ['sale', 'reason', 'notes']
        widgets = {
            'sale': forms.Select(attrs={'class': 'form-select'}),
            'reason': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

class CashDrawerForm(forms.Form):
    """Form for opening cash drawer"""
    opening_float = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': '0.00'})
    )
    opening_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Opening notes...'})
    )

class CashDrawerCloseForm(forms.Form):
    """Form for closing cash drawer"""
    counted_balance = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'id': 'counted_balance'})
    )
    discrepancy_explanation = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control', 
            'rows': 3, 
            'placeholder': 'Explain any discrepancy (required if discrepancy > GH₵5.00)...',
            'id': 'discrepancy_explanation'
        }),
        help_text="Required if discrepancy is above GH₵5.00"
    )
    closing_notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Closing notes...'})
    )

class CashDropForm(forms.Form):
    """Form for cash drop"""
    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )
    description = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Reason for cash drop...'})
    )
    instructed_by = forms.ModelChoiceField(
        queryset=None,
        required=True,
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text="Who instructed this cash drop? (Manager/Supervisor)"
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Additional notes...'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Get managers and supervisors
        from django.contrib.auth.models import User
        from core.models import UserProfile
        # Query by role field, not property
        managers = User.objects.filter(
            userprofile__role__in=['manager', 'admin']
        ).distinct()
        self.fields['instructed_by'].queryset = managers

class PaidOutForm(forms.Form):
    """Form for paid out transactions"""
    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        required=True,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )
    description = forms.CharField(
        max_length=200,
        required=True,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'What is this payment for?'})
    )
    instructed_by = forms.ModelChoiceField(
        queryset=None,
        required=True,
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text="Who instructed this paid out? (Manager/Supervisor)"
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Additional notes...'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Get managers and supervisors
        from django.contrib.auth.models import User
        from core.models import UserProfile
        # Query by role field, not property
        managers = User.objects.filter(
            userprofile__role__in=['manager', 'admin']
        ).distinct()
        self.fields['instructed_by'].queryset = managers

# ==================== GHANA POS FORMS ====================

class AddToCartForm(forms.Form):
    """Form to add product to cart"""
    product_id = forms.IntegerField(widget=forms.HiddenInput())
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=Decimal('0.001'),
        initial=1,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'})
    )
    discount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        min_value=0,
        required=False,
        initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'})
    )

class CompleteSaleForm(forms.Form):
    """Form to complete a sale"""
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    customer_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Walk-in customer name'})
    )
    payment_method = forms.ChoiceField(
        choices=Sale.PAYMENT_METHODS,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    mobile_provider = forms.ChoiceField(
        choices=MobileMoneyTransaction.PROVIDER_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    mobile_number = forms.CharField(
        max_length=20,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Mobile Money number'})
    )
    discount_amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=0,
        required=False,
        initial=0,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Additional notes'})
    )

class SaveDraftForm(forms.Form):
    """Form to save cart as draft"""
    customer = forms.ModelChoiceField(
        queryset=Customer.objects.filter(is_active=True),
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    customer_name = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Customer name'})
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Draft notes'})
    )

class ReturnTransactionForm(forms.ModelForm):
    """Form for processing returns"""
    class Meta:
        model = ReturnTransaction
        fields = ['sale', 'primary_reason', 'notes', 'refund_method']
        widgets = {
            'sale': forms.Select(attrs={'class': 'form-select'}),
            'primary_reason': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'refund_method': forms.Select(attrs={'class': 'form-select'}),
        }
    
    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user:
            # Filter sales to recent ones
            from datetime import timedelta
            from django.utils import timezone
            recent_date = timezone.now() - timedelta(days=30)
            self.fields['sale'].queryset = Sale.objects.filter(
                sale_date__gte=recent_date,
                status='completed'
            ).order_by('-sale_date')[:100]
        
        # Set choices for primary_reason
        self.fields['primary_reason'].choices = [
            ('', '-- Select Reason --'),
            ('QUALITY_ISSUE', 'Quality Issue - Item spoiled/damaged/expired'),
            ('WRONG_ITEM', 'Wrong Item - Customer received wrong product'),
            ('PRICE_ERROR', 'Price Error - Charged incorrect price'),
            ('CUSTOMER_ERROR', 'Customer Error - Bought wrong item'),
            ('STORE_ERROR', 'Store Error - Staff scanning mistake'),
            ('EXCHANGE', 'Exchange - Want different item'),
            ('RECALL', 'Recall - Manufacturer recall'),
        ]

class ReturnItemForm(forms.Form):
    """Form for return items"""
    sale_item_id = forms.IntegerField(widget=forms.HiddenInput())
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=3,
        min_value=Decimal('0.001'),
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'})
    )
    reason = forms.CharField(
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Return reason'})
    )

class VoidTransactionForm(forms.ModelForm):
    """Form for voiding transactions"""
    manager_pin = forms.CharField(
        max_length=20,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Manager PIN'}),
        help_text="Enter manager PIN to authorize void"
    )
    
    class Meta:
        model = VoidTransaction
        fields = ['sale', 'reason', 'notes']
        widgets = {
            'sale': forms.Select(attrs={'class': 'form-select'}),
            'reason': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }
    
    def __init__(self, *args, **kwargs):
        user = kwargs.pop('user', None)
        super().__init__(*args, **kwargs)
        if user:
            # Filter to recent sales only
            from datetime import timedelta
            from django.utils import timezone
            recent_date = timezone.now() - timedelta(days=7)
            self.fields['sale'].queryset = Sale.objects.filter(
                sale_date__gte=recent_date,
                status='completed'
            ).order_by('-sale_date')[:50]

class MobileMoneyForm(forms.ModelForm):
    """Form for Mobile Money payment"""
    class Meta:
        model = MobileMoneyTransaction
        fields = ['provider', 'phone_number']
        widgets = {
            'provider': forms.Select(attrs={'class': 'form-select'}),
            'phone_number': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., 0244123456'}),
        }

class ManagerOverrideForm(forms.Form):
    """Form for manager override authorization"""
    manager_pin = forms.CharField(
        max_length=20,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Manager PIN'}),
        help_text="Enter manager PIN to authorize this action"
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Reason for override'}),
        help_text="Explain why this override is necessary"
    )
    amount = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        widget=forms.HiddenInput()
    )

class PaymentForm(forms.Form):
    """Form for recording customer payments"""
    amount_paid = forms.DecimalField(
        max_digits=12,
        decimal_places=2,
        min_value=Decimal('0.01'),
        widget=forms.NumberInput(attrs={
            'class': 'form-control',
            'step': '0.01',
            'min': '0.01',
            'placeholder': 'Enter payment amount'
        }),
        help_text="Enter the amount the customer is paying"
    )
    payment_method = forms.ChoiceField(
        choices=Sale.PAYMENT_METHODS,
        widget=forms.Select(attrs={'class': 'form-select'}),
        initial='cash'
    )
    payment_reference = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control',
            'placeholder': 'Check number, transaction ID, etc.'
        }),
        help_text="Optional: Reference number for the payment"
    )
    invoice = forms.ModelChoiceField(
        queryset=None,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text="Optional: Select specific invoice to pay"
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'form-control',
            'rows': 3,
            'placeholder': 'Additional notes about this payment'
        })
    )
    
    def __init__(self, *args, **kwargs):
        customer = kwargs.pop('customer', None)
        super().__init__(*args, **kwargs)
        if customer:
            from .models import Invoice
            self.fields['invoice'].queryset = Invoice.objects.filter(
                customer=customer,
                status='pending'
            ).order_by('-due_date')
