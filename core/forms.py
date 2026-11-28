from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.forms import UserCreationForm
from django.conf import settings
from .models import UserProfile, Role, get_role_choices

class UserCreateForm(UserCreationForm):
    """Form for creating new users. Only create users for staff who need system access."""
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=30, required=False)
    last_name = forms.CharField(max_length=30, required=False)
    phone = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=[], required=True)

    # Permission flags
    can_approve_credit = forms.BooleanField(required=False)
    can_manage_users = forms.BooleanField(required=False)
    can_view_reports = forms.BooleanField(required=False, initial=True)
    can_manage_inventory = forms.BooleanField(required=False)

    class Meta:
        model = User
        fields = ('username', 'email', 'first_name', 'last_name', 'password1', 'password2')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = get_role_choices()
        self.fields['username'].widget.attrs.update({'class': 'form-control'})
        self.fields['email'].widget.attrs.update({'class': 'form-control'})
        self.fields['first_name'].widget.attrs.update({'class': 'form-control'})
        self.fields['last_name'].widget.attrs.update({'class': 'form-control'})
        self.fields['password1'].widget.attrs.update({'class': 'form-control'})
        self.fields['password2'].widget.attrs.update({'class': 'form-control'})
        self.fields['phone'].widget.attrs.update({'class': 'form-control'})
        self.fields['role'].widget.attrs.update({'class': 'form-select'})
    
    def save(self, commit=True):
        user = super().save(commit=False)
        user.email = self.cleaned_data['email']
        user.first_name = self.cleaned_data['first_name']
        user.last_name = self.cleaned_data['last_name']
        if commit:
            user.save()
            profile = user.userprofile
            profile.role = self.cleaned_data['role']
            profile.phone = self.cleaned_data.get('phone', '')
            profile.apply_role_permissions()
            if not getattr(settings, 'MINI_SHOP_MODE', False):
                profile.can_approve_credit = self.cleaned_data.get('can_approve_credit', False)
                profile.can_manage_users = self.cleaned_data.get('can_manage_users', False)
                profile.can_view_reports = self.cleaned_data.get('can_view_reports', True)
                profile.can_manage_inventory = self.cleaned_data.get('can_manage_inventory', False)
            profile.force_password_change = True
            profile.save()
        return user

class UserEditForm(forms.ModelForm):
    """Form for editing existing users"""
    email = forms.EmailField(required=True)
    first_name = forms.CharField(max_length=30, required=False)
    last_name = forms.CharField(max_length=30, required=False)
    phone = forms.CharField(max_length=20, required=False)
    role = forms.ChoiceField(choices=[], required=True)

    class Meta:
        model = User
        fields = ('username', 'email', 'first_name', 'last_name', 'is_active')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['role'].choices = get_role_choices()
        if self.instance and hasattr(self.instance, 'userprofile'):
            self.fields['phone'].initial = self.instance.userprofile.phone
            self.fields['role'].initial = self.instance.userprofile.role

        for field in self.fields:
            if isinstance(self.fields[field].widget, forms.CheckboxInput):
                self.fields[field].widget.attrs.update({'class': 'form-check-input'})
            elif isinstance(self.fields[field].widget, forms.Select):
                self.fields[field].widget.attrs.update({'class': 'form-select'})
            else:
                self.fields[field].widget.attrs.update({'class': 'form-control'})
    
    def save(self, commit=True):
        user = super().save(commit=False)
        if commit:
            user.save()
            profile = user.userprofile
            profile.phone = self.cleaned_data.get('phone', '')
            profile.role = self.cleaned_data.get('role', 'sales')
            profile.apply_role_permissions()
            profile.save()
        return user

class RoleForm(forms.ModelForm):
    """Form for adding/editing roles (Admin)."""
    class Meta:
        model = Role
        fields = ('name', 'code', 'description', 'is_active')
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. cashier'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['description'].required = False


class CreditApprovalForm(forms.Form):
    """Form for approving/rejecting credit sales"""
    APPROVAL_CHOICES = [
        ('approve', 'Approve'),
        ('reject', 'Reject'),
    ]
    
    action = forms.ChoiceField(choices=APPROVAL_CHOICES, widget=forms.RadioSelect)
    notes = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        required=False,
        help_text="Optional notes for this decision"
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['action'].widget.attrs.update({'class': 'form-check-input'})

class StockUpdateForm(forms.Form):
    """Form for updating stock levels"""
    quantity = forms.DecimalField(
        max_digits=10,
        decimal_places=3,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'})
    )
    notes = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        required=False
    )
    adjustment_type = forms.ChoiceField(
        choices=[
            ('add', 'Add Stock'),
            ('remove', 'Remove Stock'),
            ('set', 'Set Stock Level'),
        ],
        widget=forms.Select(attrs={'class': 'form-select'})
    )

class ExpenseForm(forms.Form):
    """Form for recording expenses (Accountant)"""
    amount = forms.DecimalField(
        max_digits=10,
        decimal_places=2,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'})
    )
    category = forms.ChoiceField(
        choices=[
            ('rent', 'Rent'),
            ('utilities', 'Utilities'),
            ('salaries', 'Salaries'),
            ('supplies', 'Supplies'),
            ('maintenance', 'Maintenance'),
            ('other', 'Other'),
        ],
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    description = forms.CharField(
        widget=forms.Textarea(attrs={'rows': 3, 'class': 'form-control'}),
        required=True
    )
    date = forms.DateField(
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
        required=True
    )

class BackupForm(forms.Form):
    """Form for database backup (Admin)"""
    backup_name = forms.CharField(
        max_length=100,
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
        help_text="Optional custom name for the backup"
    )
    include_media = forms.BooleanField(
        required=False,
        initial=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'})
    )
    encrypted = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        help_text="Encrypt backup file for sensitive data"
    )

class AuditLogFilterForm(forms.Form):
    """Form for filtering audit logs"""
    date_from = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )
    date_to = forms.DateField(
        required=False,
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'})
    )
    user = forms.ModelChoiceField(
        queryset=None,
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'}),
        empty_label="All Users"
    )
    action_type = forms.ChoiceField(
        choices=[('', 'All Actions')] + [('', '')],  # Will be populated dynamically
        required=False,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    search = forms.CharField(
        required=False,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Search description...'})
    )
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from django.contrib.auth.models import User
        from .models import AuditLog
        self.fields['user'].queryset = User.objects.all().order_by('username')
        self.fields['action_type'].choices = [('', 'All Actions')] + AuditLog.ACTION_TYPES

class SystemSettingsForm(forms.Form):
    """Form for system settings"""
    # General Settings (optional so save works when empty)
    store_name = forms.CharField(max_length=200, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Store name'}))
    store_address = forms.CharField(required=False, widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Address'}))
    store_phone = forms.CharField(max_length=50, required=False, widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Phone'}))
    store_email = forms.EmailField(required=False, widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'Email'}))
    
    # Business Settings (VAT rate removed; use tax/VAT from accounting)
    currency = forms.CharField(max_length=10, initial='GHS', required=False, widget=forms.TextInput(attrs={'class': 'form-control'}))
    business_hours_start = forms.TimeField(required=False, widget=forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}))
    business_hours_end = forms.TimeField(required=False, widget=forms.TimeInput(attrs={'class': 'form-control', 'type': 'time'}))
    location_mode = forms.ChoiceField(
        choices=[('single', 'Single location (default)'), ('multi', 'Multiple locations')],
        widget=forms.Select(attrs={'class': 'form-select'}),
        help_text='Single: hide location in POS, use default internally. Multi: require storage location in cart.'
    )
    
    # Security Settings
    password_min_length = forms.IntegerField(min_value=6, max_value=20, required=False, widget=forms.NumberInput(attrs={'class': 'form-control'}))
    session_timeout = forms.IntegerField(min_value=5, required=False, widget=forms.NumberInput(attrs={'class': 'form-control'}))

class NetworkConfigForm(forms.ModelForm):
    """Form for network configuration"""
    class Meta:
        from .models import NetworkConfiguration
        model = NetworkConfiguration
        fields = ['server_ip', 'server_port', 'is_active']
        widgets = {
            'server_ip': forms.TextInput(attrs={'class': 'form-control'}),
            'server_port': forms.NumberInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }