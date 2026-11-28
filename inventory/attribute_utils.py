"""Shared helpers for global (category) and custom product attributes."""
from itertools import zip_longest

from django.utils.text import slugify
from django.core.exceptions import ValidationError


def attribute_code_key(attr):
    """JSON storage key for a global Attribute (matches product create API / edit forms)."""
    name = attr.name if hasattr(attr, 'name') else str(attr)
    return (slugify(name) or 'attr').replace('-', '_') + '_code'


def get_attributes_for_category(category_id):
    """
    Category attributes for a category.
    Source of truth is CategoryAttributeMapping only.
    If a category has no mappings, the product has no category attributes.
    """
    from .models import Category, CategoryAttributeMapping

    if not category_id:
        return []
    try:
        category = Category.objects.get(pk=category_id)
    except Category.DoesNotExist:
        return []

    mapped = list(
        CategoryAttributeMapping.objects.filter(category=category)
        .select_related('attribute')
        .order_by('display_order', 'attribute__name')
    )
    return [m.attribute for m in mapped]


def filter_attribute_choices_for_category(category_id):
    """For product list filter dropdown: [{ 'name', 'code_key' }, ...]."""
    return [
        {'name': a.name, 'code_key': attribute_code_key(a)}
        for a in get_attributes_for_category(category_id)
    ]


def parse_custom_attributes_from_post(request):
    """
    WooCommerce-style custom rows: paired name/value fields.
    Returns list of dicts: [{"name": "...", "value": "..."}, ...]
    """
    names = request.POST.getlist('custom_attr_name')
    values = request.POST.getlist('custom_attr_value')
    out = []
    for n, v in zip_longest(names, values, fillvalue=''):
        n = str(n or '').strip()
        v = str(v or '').strip()
        if n and v:
            out.append({'name': n[:200], 'value': v[:500]})
    return out


def _validate_value_type(raw_value, value_type):
    val = str(raw_value or '').strip()
    if value_type == 'digits_only' and not val.isdigit():
        return False
    if value_type == 'numbers_only':
        try:
            float(val)
        except ValueError:
            return False
    if value_type == 'letters_only' and not val.replace(' ', '').isalpha():
        return False
    if value_type == 'alphanumeric' and not val.replace(' ', '').isalnum():
        return False
    return True


def build_and_validate_category_attributes(category_id, post_data):
    """
    Build normalized attributes_json from POST attr_* fields with strict validation.
    Raises ValidationError on required missing / invalid values.
    """
    from .models import AttributeOption

    attrs = get_attributes_for_category(category_id)
    if not attrs:
        return {}

    errors = []
    result = {}
    for a in attrs:
        key = attribute_code_key(a)
        post_key = f'attr_{key}'
        raw = post_data.get(post_key, '')
        raw = '' if raw is None else str(raw).strip()

        if a.type in ('checkbox', 'boolean'):
            # Normalize checkbox/boolean to stable values.
            if raw.lower() in ('1', 'true', 'on', 'yes'):
                raw = '1'
            elif raw.lower() in ('0', 'false', 'off', 'no', ''):
                raw = '0'
            else:
                errors.append(f'{a.name}: invalid boolean value.')

        if a.is_required and raw in ('', None):
            errors.append(f'{a.name} is required.')
            continue
        if raw in ('', None):
            continue

        if a.type in ('dropdown', 'radio'):
            allowed = set(
                str(v)
                for v in AttributeOption.objects.filter(attribute_id=a.id).values_list('short_code', flat=True)
                if str(v or '').strip()
            )
            # fallback to option value if short_code is empty
            allowed_vals = set(
                str(v)
                for v in AttributeOption.objects.filter(attribute_id=a.id).values_list('value', flat=True)
                if str(v or '').strip()
            )
            if raw not in allowed and raw not in allowed_vals:
                errors.append(f'{a.name}: invalid option selected.')
                continue

        if a.type == 'number':
            try:
                float(raw)
            except ValueError:
                errors.append(f'{a.name}: number required.')
                continue

        if not _validate_value_type(raw, getattr(a, 'value_type', 'mixed')):
            errors.append(f'{a.name}: value format is invalid.')
            continue

        result[key] = raw

    if errors:
        raise ValidationError(errors)
    return result


def normalize_custom_attributes_json(raw):
    """Ensure list of {name, value} dicts from DB or legacy shapes."""
    if not raw:
        return []
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        n = str(item.get('name', '')).strip()
        v = str(item.get('value', '')).strip()
        if n and v:
            out.append({'name': n[:200], 'value': v[:500]})
    return out
