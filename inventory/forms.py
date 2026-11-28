import re
from django import forms
from .models import Product, StockAdjustment, PurchaseOrder, PurchaseOrderItem, Supplier, Category, Location, BreakBulkTransfer, StockLocation, Warehouse, PendingDirectReceipt

# Email: standard format (local@domain.tld)
EMAIL_REGEX = re.compile(
    r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)*\.[a-zA-Z]{2,}$'
)

class StockAdjustmentForm(forms.ModelForm):
    """Form for stock adjustments"""
    class Meta:
        model = StockAdjustment
        fields = ['product', 'adjustment_type', 'quantity', 'reason']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select'}),
            'adjustment_type': forms.Select(attrs={'class': 'form-select'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
            'reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

class PurchaseOrderForm(forms.ModelForm):
    """Form for purchase orders"""
    class Meta:
        model = PurchaseOrder
        fields = ['supplier', 'order_date', 'expected_delivery_date', 'notes']
        widgets = {
            'supplier': forms.Select(attrs={'class': 'form-select'}),
            'order_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'expected_delivery_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Only show active, non-archived suppliers (plus current if editing)
        qs = Supplier.objects.filter(is_active=True, is_archived=False).order_by('name')
        if self.instance and self.instance.pk and self.instance.supplier_id:
            from django.db.models import Q
            qs = Supplier.objects.filter(
                Q(is_active=True, is_archived=False) | Q(pk=self.instance.supplier_id)
            ).order_by('name')
        self.fields['supplier'].queryset = qs

class PurchaseOrderItemForm(forms.ModelForm):
    """Form for purchase order items"""
    class Meta:
        model = PurchaseOrderItem
        fields = ['product', 'quantity', 'unit_price']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
            'unit_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01'}),
        }

class SupplierForm(forms.ModelForm):
    """Form for suppliers (supplier_number is auto-generated on create)."""
    class Meta:
        model = Supplier
        fields = ['name', 'contact_person', 'phone', 'alternate_phone', 'email', 'address', 'payment_terms', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'contact_person': forms.TextInput(attrs={'class': 'form-control'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Digits only'}),
            'alternate_phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Digits only'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'payment_terms': forms.TextInput(attrs={'class': 'form-control'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_phone(self):
        value = (self.cleaned_data.get('phone') or '').strip()
        if not value:
            return value
        digits = re.sub(r'\D', '', value)
        if not digits:
            raise forms.ValidationError('Phone number must contain only digits.')
        return digits

    def clean_alternate_phone(self):
        value = (self.cleaned_data.get('alternate_phone') or '').strip()
        if not value:
            return value
        digits = re.sub(r'\D', '', value)
        if not digits:
            raise forms.ValidationError('Alternate phone must contain only digits.')
        return digits

    def clean_email(self):
        value = (self.cleaned_data.get('email') or '').strip()
        if not value:
            return value
        if not EMAIL_REGEX.match(value):
            raise forms.ValidationError('Enter a valid email address (e.g. name@example.com).')
        return value

class ProductEditLimitedForm(forms.ModelForm):
    """Edit product: only name, category, retail_price, wholesale_price (stock keeper edit)."""
    class Meta:
        model = Product
        fields = ['name', 'category', 'retail_price', 'wholesale_price']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'retail_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': 'Per retail unit'}),
            'wholesale_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'placeholder': 'Per bulk unit'}),
        }


class ProductForm(forms.ModelForm):
    """Product upload: identity, category, base unit, attributes, tracking settings. No stock; quantity set to 0."""
    class Meta:
        model = Product
        # Exclude current_stock: product creation sets quantity to 0; stock is added only via Stock Receiving
        fields = ['name', 'sku', 'barcode', 'category', 'subcategory', 'brand', 'description',
                  'base_unit', 'bulk_unit', 'conversion_factor',
                  'min_stock_level', 'max_stock_level', 'reorder_point',
                  'min_warehouse_boxes', 'max_warehouse_boxes', 'min_shelf_pieces', 'max_shelf_pieces',
                  'track_batch', 'track_expiry', 'allow_serial', 'allow_negative_stock',
                  'has_expiry', 'shelf_life_days', 'requires_refrigeration',
                  'is_active', 'is_sellable', 'is_discontinued']
        labels = {
            'conversion_factor': 'Pieces in One Box',
            'min_warehouse_boxes': 'Minimum (bulk unit) in Storage location',
            'max_warehouse_boxes': 'Maximum (bulk unit) in Storage location',
            'min_shelf_pieces': 'Minimum (base unit) in Stock section',
            'max_shelf_pieces': 'Maximum (base unit) in Stock section',
            'subcategory': 'Subcategory',
            'requires_refrigeration': 'Requires Refrigeration',
            'track_batch': 'Track batch/lot',
            'track_expiry': 'Track expiry date',
            'allow_serial': 'Track serial numbers',
            'allow_negative_stock': 'Allow negative stock',
            'is_sellable': 'Sellable',
            'is_discontinued': 'Discontinued',
        }
        help_texts = {
            'conversion_factor': 'e.g. 24 = 24 packets in 1 box. This defines "1 Box = 24 Pieces" permanently for this product.',
            'min_warehouse_boxes': 'When storage location stock falls below this, reorder from supplier',
            'max_warehouse_boxes': 'Maximum capacity of storage location for this product',
            'min_shelf_pieces': 'When stock section falls below this, transfer from storage location',
            'max_shelf_pieces': 'Maximum capacity of stock section for this product',
        }
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'sku': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Auto-generated if blank', 'readonly': True}),
            'barcode': forms.TextInput(attrs={'class': 'form-control'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'brand': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Brand/Manufacturer'}),
            'subcategory': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Noodles, Rice, Snacks'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'base_unit': forms.Select(attrs={'class': 'form-select'}),
            'bulk_unit': forms.Select(attrs={'class': 'form-select'}),
            'conversion_factor': forms.NumberInput(attrs={'class': 'form-control', 'step': '1', 'min': '1', 'placeholder': 'e.g. 20'}),
            'min_stock_level': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Min (bulk unit)'}),
            'max_stock_level': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Max (bulk unit)'}),
            'reorder_point': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Reorder point (bulk unit)'}),
            'min_warehouse_boxes': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Min in storage location'}),
            'max_warehouse_boxes': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Max in storage location'}),
            'min_shelf_pieces': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Min in stock section'}),
            'max_shelf_pieces': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'placeholder': 'Max in stock section'}),
            'track_batch': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'track_expiry': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'allow_serial': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'allow_negative_stock': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'has_expiry': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'requires_refrigeration': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'shelf_life_days': forms.NumberInput(attrs={'class': 'form-control', 'min': '1'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_sellable': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_discontinued': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
    
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Categories: only active for selection; include current category on edit if it became inactive
        if 'category' in self.fields:
            from .models import Category
            from django.db.models import Q
            if self.instance and self.instance.pk and getattr(self.instance, 'category_id', None):
                self.fields['category'].queryset = Category.objects.filter(
                    Q(is_active=True) | Q(pk=self.instance.category_id)
                ).order_by('name')
            else:
                self.fields['category'].queryset = Category.objects.filter(is_active=True).order_by('name')
        # Base unit: only base-type units so user selection (Can, Piece, Packet, etc.) is saved and used in records
        if 'base_unit' in self.fields:
            from .models import Unit
            from django.db.models import Q
            qs = Unit.objects.filter(type='base').order_by('name')
            if self.instance and self.instance.pk and getattr(self.instance, 'base_unit_id', None):
                qs = Unit.objects.filter(Q(type='base') | Q(pk=self.instance.base_unit_id)).distinct().order_by('name')
            self.fields['base_unit'].queryset = qs
    
    def clean(self):
        cleaned_data = super().clean()
        conversion_factor = cleaned_data.get('conversion_factor') or 1
        min_warehouse_boxes = cleaned_data.get('min_warehouse_boxes')
        max_warehouse_boxes = cleaned_data.get('max_warehouse_boxes')
        min_shelf_pieces = cleaned_data.get('min_shelf_pieces')
        max_shelf_pieces = cleaned_data.get('max_shelf_pieces')
        
        if min_warehouse_boxes and max_warehouse_boxes:
            if min_warehouse_boxes >= max_warehouse_boxes:
                raise forms.ValidationError({
                    'min_warehouse_boxes': "Minimum storage location (bulk) must be less than maximum."
                })
        
        if min_shelf_pieces and max_shelf_pieces:
            if min_shelf_pieces >= max_shelf_pieces:
                raise forms.ValidationError({
                    'min_shelf_pieces': "Minimum stock section (base unit) must be less than maximum."
                })
        
        return cleaned_data


class WarehouseForm(forms.ModelForm):
    """Form for warehouse. code is auto-generated from name."""
    class Meta:
        model = Warehouse
        fields = ['name', 'description', 'is_active']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }


class LocationForm(forms.ModelForm):
    """Form for location. Warehouse is set automatically from Storage location (parent) or default. location_code auto-generated."""
    class Meta:
        model = Location
        fields = ['name', 'location_type', 'parent_location', 'description',
                  'capacity_limit', 'temperature_requirement', 'responsible_staff', 'is_active', 'is_selling']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'location_type': forms.Select(attrs={'class': 'form-select'}),
            'parent_location': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'capacity_limit': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001'}),
            'temperature_requirement': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., 2-8°C'}),
            'responsible_staff': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_selling': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['parent_location'].label = 'Storage location (optional)'
        self.fields['parent_location'].required = False

    def save(self, commit=True):
        from .location_utils import get_default_warehouse
        obj = super().save(commit=False)
        if obj.parent_location_id:
            obj.warehouse_id = obj.parent_location.warehouse_id
        else:
            wh = get_default_warehouse()
            obj.warehouse = wh
        if commit:
            obj.save()
        return obj


class BreakBulkTransferForm(forms.ModelForm):
    """Form for break-bulk transfer requests. Supports transfer in base (pieces) or bulk (boxes) between any two locations."""
    quantity = forms.DecimalField(
        min_value=0.001,
        max_digits=10,
        decimal_places=3,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'}),
        help_text='Quantity in the unit selected below (base or bulk).'
    )

    class Meta:
        model = BreakBulkTransfer
        fields = ['product', 'from_location', 'to_location', 'transfer_unit', 'notes']
        widgets = {
            'product': forms.Select(attrs={'class': 'form-select'}),
            'from_location': forms.Select(attrs={'class': 'form-select'}),
            'to_location': forms.Select(attrs={'class': 'form-select'}),
            'transfer_unit': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # From = any active location (usually storage). To = is_selling locations (restock for POS); fallback all if none
        self.fields['from_location'].queryset = Location.objects.filter(is_active=True).order_by('name')
        to_qs = Location.objects.filter(is_active=True, is_selling=True).order_by('name')
        if not to_qs.exists():
            to_qs = Location.objects.filter(is_active=True).order_by('name')
        self.fields['to_location'].queryset = to_qs

    def clean(self):
        cleaned = super().clean()
        product = cleaned.get('product')
        transfer_unit = cleaned.get('transfer_unit') or 'bulk'
        quantity = cleaned.get('quantity')
        if product is None or quantity is None:
            return cleaned
        cf = getattr(product, 'conversion_factor', None) or 0
        if transfer_unit == 'base':
            if cf <= 0:
                self.add_error('quantity', 'Product has no bulk conversion; use bulk unit or set conversion factor.')
                return cleaned
            cleaned['quantity_bulk'] = quantity / cf
        else:
            cleaned['quantity_bulk'] = quantity
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        if 'quantity_bulk' in self.cleaned_data:
            instance.quantity_bulk = self.cleaned_data['quantity_bulk']
        if commit:
            instance.save()
        return instance


class EditDirectReceivedForm(forms.ModelForm):
    """Edit a pending direct receipt line (quantity, cost, location, notes) before approval."""
    class Meta:
        model = PendingDirectReceipt
        fields = ['quantity', 'cost_price', 'conversion_factor', 'to_location', 'notes']
        widgets = {
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'}),
            'cost_price': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.01', 'min': '0'}),
            'conversion_factor': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.001', 'min': '0.001'}),
            'to_location': forms.Select(attrs={'class': 'form-select'}),
            'notes': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['to_location'].queryset = Location.objects.filter(is_active=True).order_by('name')
