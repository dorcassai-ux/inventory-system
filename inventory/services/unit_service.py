"""
Base unit + selling units conversion. All inventory movements in base unit.
"""
from decimal import Decimal
from inventory.models import Product, Unit, ProductUnit


class UnitConversionService:
    @classmethod
    def get_base_unit(cls, product):
        """Return base Unit for product; fallback to legacy retail_unit string."""
        if getattr(product, 'base_unit_id', None) and product.base_unit_id:
            return product.base_unit
        # Legacy: no Unit row; product.retail_unit is string
        name = (product.retail_unit or 'piece').lower()
        unit, _ = Unit.objects.get_or_create(name=name, defaults={})
        return unit

    @classmethod
    def to_base_quantity(cls, product, quantity, from_unit):
        """
        Convert quantity in from_unit to base unit.
        from_unit: Unit instance or name string.
        """
        if not product or quantity <= 0:
            return Decimal('0')
        base = cls.get_base_unit(product)
        if isinstance(from_unit, str):
            from_unit = Unit.objects.filter(name__iexact=from_unit).first() or base
        if from_unit and from_unit.id == base.id:
            return Decimal(quantity)
        pu = ProductUnit.objects.filter(product=product, unit=from_unit).first()
        if pu and pu.conversion_factor_to_base:
            return Decimal(quantity) * pu.conversion_factor_to_base
        # Legacy: from_unit is bulk (e.g. carton) -> multiply by conversion_factor
        if from_unit and product.bulk_unit and from_unit.name.lower() == product.bulk_unit.lower():
            return Decimal(quantity) * (product.conversion_factor or Decimal('1'))
        return Decimal(quantity)

    @classmethod
    def from_base_quantity(cls, product, quantity_base, to_unit):
        """Convert quantity in base unit to to_unit."""
        if not product or quantity_base <= 0:
            return Decimal('0')
        base = cls.get_base_unit(product)
        if isinstance(to_unit, str):
            to_unit = Unit.objects.filter(name__iexact=to_unit).first() or base
        if to_unit and to_unit.id == base.id:
            return Decimal(quantity_base)
        pu = ProductUnit.objects.filter(product=product, unit=to_unit).first()
        if pu and pu.conversion_factor_to_base and pu.conversion_factor_to_base > 0:
            return Decimal(quantity_base) / pu.conversion_factor_to_base
        if to_unit and product.bulk_unit and to_unit.name.lower() == product.bulk_unit.lower():
            cf = product.conversion_factor or Decimal('1')
            if cf > 0:
                return Decimal(quantity_base) / cf
        return Decimal(quantity_base)
