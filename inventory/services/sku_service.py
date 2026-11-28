"""
Smart SKU generation: category pattern + attribute short codes.
Enforces uniqueness; allows manual override with validation.
"""
import re
from django.db import transaction
from django.core.exceptions import ValidationError

from inventory.models import Category, Product, AttributeOption, Unit


class SKUService:
    PLACEHOLDER_PATTERN = re.compile(r'\{(\w+)\}')

    @classmethod
    def get_category_pattern(cls, category):
        """Return SKU pattern for category or default."""
        if category and category.sku_pattern:
            return category.sku_pattern.strip()
        if category and category.category_code:
            return '{category_code}-{seq}'
        return 'SKU-{seq}'

    @classmethod
    def get_placeholder_values(cls, category, attributes_dict, product=None):
        """
        Build dict of placeholder -> value for pattern substitution.
        attributes_dict: e.g. {"brand_code": "COC", "model_code": "500"}
        """
        values = {}
        if category:
            values['category_code'] = (category.category_code or '').upper().replace(' ', '')[:10]
        if attributes_dict:
            for k, v in (attributes_dict or {}).items():
                if v is not None and str(v).strip():
                    values[k] = str(v).strip().upper().replace(' ', '')[:20]
        # seq: next available number for uniqueness
        if product and product.pk:
            values['seq'] = str(product.pk)
        else:
            values['seq'] = ''
        return values

    @classmethod
    def generate_sku(cls, category, attributes_dict, product=None):
        """
        Generate SKU from category pattern and attributes.
        If product is None, seq is left as placeholder; caller should set after save.
        """
        pattern = cls.get_category_pattern(category)
        values = cls.get_placeholder_values(category, attributes_dict, product)
        sku = pattern
        for key, val in values.items():
            sku = sku.replace('{' + key + '}', val)
        # Replace any remaining placeholders with empty or seq
        sku = cls.PLACEHOLDER_PATTERN.sub('', sku)
        sku = re.sub(r'-+', '-', sku).strip('-').upper()
        if not sku:
            sku = 'SKU'
        return sku[:100]  # DB limit

    @classmethod
    def ensure_unique_sku(cls, sku, product=None):
        """Ensure SKU is unique; if product given, exclude it from check."""
        qs = Product.objects.filter(sku=sku)
        if product and product.pk:
            qs = qs.exclude(pk=product.pk)
        if qs.exists():
            raise ValidationError({'sku': f'SKU "{sku}" is already in use.'})
        return sku

    @classmethod
    def set_product_sku(cls, product, sku_override=None):
        """
        Set product.sku: use override if provided and valid, else generate from category + attributes_json.
        Call after product is saved if generating with seq (so pk exists).
        """
        if sku_override and str(sku_override).strip():
            sku = str(sku_override).strip()[:100]
            cls.ensure_unique_sku(sku, product)
            product.sku = sku
            product.save(update_fields=['sku'])
            return sku
        category = getattr(product, 'category', None)
        attrs = getattr(product, 'attributes_json', None) or {}
        sku = cls.generate_sku(category, attrs, product)
        if '{' in sku or not sku:
            sku = cls.generate_sku(category, attrs, product) or f"SKU-{product.pk}"
        cls.ensure_unique_sku(sku, product)
        product.sku = sku
        product.save(update_fields=['sku'])
        return sku

    @classmethod
    def preview_sku(cls, category_id, attributes_dict):
        """Real-time preview for form: return suggested SKU (may not be final if seq not set)."""
        from inventory.models import Category
        category = Category.objects.filter(pk=category_id).first()
        return cls.generate_sku(category, attributes_dict, product=None)
