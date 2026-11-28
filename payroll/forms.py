"""Payroll forms with validation and Bootstrap 5 styling."""
from datetime import date
from django import forms
from .models import Employee, SalaryPayment


class EmployeeForm(forms.ModelForm):
    class Meta:
        model = Employee
        fields = [
            'name', 'position', 'department', 'hire_date', 'is_active',
            'monthly_salary', 'tin_number', 'ssnit_number', 'bank_name', 'bank_account',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'position': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Cashier, Stock Keeper'}),
            'department': forms.TextInput(attrs={'class': 'form-control'}),
            'hire_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'monthly_salary': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'tin_number': forms.TextInput(attrs={'class': 'form-control'}),
            'ssnit_number': forms.TextInput(attrs={'class': 'form-control'}),
            'bank_name': forms.TextInput(attrs={'class': 'form-control'}),
            'bank_account': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Disable future dates for hire date (admin can select today or past only)
        self.fields['hire_date'].widget.attrs.setdefault('max', date.today().isoformat())

    def clean_hire_date(self):
        value = self.cleaned_data.get('hire_date')
        if value and value > date.today():
            raise forms.ValidationError('Hire date cannot be in the future.')
        return value


class SalaryPaymentForm(forms.ModelForm):
    class Meta:
        model = SalaryPayment
        fields = [
            'employee', 'payment_period', 'payment_date',
            'basic_salary', 'overtime', 'bonus',
            'paye_tax', 'employee_ssnit', 'employer_ssnit', 'other_deductions',
            'payment_method', 'reference',
        ]
        widgets = {
            'employee': forms.Select(attrs={'class': 'form-select'}),
            'payment_period': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. January 2024'}),
            'payment_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'basic_salary': forms.NumberInput(attrs={'class': 'form-control form-control-sm salary-input', 'step': '0.01', 'min': '0'}),
            'overtime': forms.NumberInput(attrs={'class': 'form-control form-control-sm salary-input', 'step': '0.01', 'min': '0'}),
            'bonus': forms.NumberInput(attrs={'class': 'form-control form-control-sm salary-input', 'step': '0.01', 'min': '0'}),
            'paye_tax': forms.NumberInput(attrs={'class': 'form-control form-control-sm deduction-input', 'step': '0.01', 'min': '0'}),
            'employee_ssnit': forms.NumberInput(attrs={'class': 'form-control form-control-sm deduction-input', 'step': '0.01', 'min': '0'}),
            'employer_ssnit': forms.NumberInput(attrs={'class': 'form-control form-control-sm deduction-input', 'step': '0.01', 'min': '0'}),
            'other_deductions': forms.NumberInput(attrs={'class': 'form-control form-control-sm deduction-input', 'step': '0.01', 'min': '0'}),
            'payment_method': forms.Select(attrs={'class': 'form-select'}),
            'reference': forms.TextInput(attrs={'class': 'form-control'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['employee'].queryset = Employee.objects.filter(is_active=True).order_by('name')
