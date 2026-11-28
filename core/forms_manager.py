from django import forms
from .models import SalesTarget, KPIDefinition, Promotion, StaffSchedule
from sales.models import CreditApplication

class KPIConfigForm(forms.ModelForm):
    """Form for KPI configuration"""
    class Meta:
        model = KPIDefinition
        fields = ['name', 'calculation_formula', 'target_value', 'period', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'calculation_formula': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'target_value': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'period': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class SalesTargetForm(forms.ModelForm):
    """Form for sales target"""
    class Meta:
        model = SalesTarget
        fields = ['period_type', 'target_date', 'target_amount']
        widgets = {
            'period_type': forms.Select(attrs={'class': 'form-select'}),
            'target_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'target_amount': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }

class PromotionForm(forms.ModelForm):
    """Form for creating promotions"""
    class Meta:
        model = Promotion
        fields = ['name', 'promotion_type', 'value', 'start_date', 'end_date', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'promotion_type': forms.Select(attrs={'class': 'form-select'}),
            'value': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class StaffScheduleForm(forms.ModelForm):
    """Form for staff scheduling"""
    class Meta:
        model = StaffSchedule
        fields = ['staff', 'shift_date', 'shift_start', 'shift_end', 'role', 'notes', 'is_confirmed']
        widgets = {
            'staff': forms.Select(attrs={'class': 'form-select'}),
            'shift_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'shift_start': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'shift_end': forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}),
            'role': forms.TextInput(attrs={'class': 'form-control'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'is_confirmed': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

class BulkPricingForm(forms.Form):
    """Form for bulk pricing update"""
    category = forms.ModelChoiceField(
        queryset=None,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
        empty_label="All Categories"
    )
    price_change_type = forms.ChoiceField(
        choices=[
            ('percentage', 'Percentage Change'),
            ('fixed', 'Fixed Amount Change'),
            ('set', 'Set to Amount'),
        ],
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    value = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )
    price_type = forms.ChoiceField(
        choices=[
            ('retail', 'Retail Price'),
            ('wholesale', 'Wholesale Price'),
            ('cost', 'Cost Price'),
        ],
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    csv_file = forms.FileField(
        required=False,
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.csv'}),
        help_text="Upload CSV file with product barcodes and new prices"
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from inventory.models import Category
        self.fields['category'].queryset = Category.objects.all()
