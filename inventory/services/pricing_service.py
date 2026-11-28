"""
Single source of truth for pricing: Price table.
When cost is set (e.g. at Stock Receiving), selling prices are computed from Price List markup %.
All reads go through get_price/get_price_for_customer.
"""
from decimal import Decimal
from inventory.models import Product, PriceList, Price, Unit
from sales.models import Customer, CustomerGroup


def _retail_unit_name(product):
    return (getattr(product, 'retail_unit', None) or 'piece').lower()


def _bulk_unit_name(product):
    return (getattr(product, 'bulk_unit', None) or 'box').lower()


class PricingService:
    @classmethod
    def get_price_list_for_customer(cls, customer):
        """Resolve price list for a customer (group default or legacy type)."""
        if not customer:
            return None
        if getattr(customer, 'group', None) and customer.group and customer.group.default_price_list_id:
            return customer.group.default_price_list
        # Legacy: map customer_type to a default price list by name
        from inventory.models import PriceList
        if customer.customer_type == 'wholesale':
            return PriceList.objects.filter(name__icontains='wholesale').first()
        return PriceList.objects.filter(name__icontains='retail').first()

    @classmethod
    def get_price(cls, product, price_list, unit, quantity=1):
        """
        Get unit price for product in given price list and unit, with quantity break.
        quantity: in the requested unit (e.g. 2 cartons).
        Returns (price per unit in that unit, currency) or (None, None) if not found.
        """
        if not product or not price_list or not unit:
            return None, None
        # Prefer Price table
        prices = Price.objects.filter(
            product=product,
            price_list=price_list,
            unit=unit
        ).order_by('-quantity_break')  # null last in some DBs; we want default (null) then tiers
        for p in prices:
            if p.quantity_break is None or quantity >= p.quantity_break:
                return p.price, 'GHS'  # or from settings
        # Fallback: product's retail_price / wholesale_price if unit matches legacy
        if unit.name.lower() in ('piece', 'packet', 'pack', 'bottle', 'can', 'g', 'kg', 'ml', 'liter', 'box_small', 'sachet'):
            return product.retail_price, 'GHS'
        if unit.name.lower() in ('box', 'carton', 'case', 'crate', 'sack', 'pallet', 'drum', 'bag'):
            return product.wholesale_price, 'GHS'
        return None, None

    @classmethod
    def get_price_for_customer(cls, product, customer, unit, quantity=1):
        """Single path: resolve price list from customer then return price. Fallback to product fields when no Price row."""
        price_list = cls.get_price_list_for_customer(customer)
        if price_list:
            price, curr = cls.get_price(product, price_list, unit, quantity)
            if price is not None:
                return price, curr
        # No price list or no Price row: use product.retail_price / wholesale_price by unit type
        if unit and unit.name.lower() in ('box', 'carton', 'case', 'crate', 'sack', 'pallet', 'drum', 'bag'):
            return product.wholesale_price, 'GHS'
        return product.retail_price, 'GHS'

    @classmethod
    def update_prices_from_cost(cls, product):
        """
        When cost is set at Stock Receiving, apply markup % for ALL price lists automatically.
        Cost is stored per bulk (box). Conversion factor = pieces per bulk.
        - Cost per piece = cost_per_bulk / conversion_factor
        - Selling per bulk = cost_per_bulk * (1 + markup/100)
        - Selling per piece = cost_per_piece * (1 + markup/100)
        Creates/updates Price rows for both retail unit and bulk unit for each price list
        so POS and reports get consistent prices; avoids manual discretion.
        """
        from django.db import transaction
        cost_per_bulk = product.cost_price or Decimal('0')
        if cost_per_bulk <= 0:
            return
        cf = getattr(product, 'conversion_factor', None) or Decimal('1')
        if cf <= 0:
            cf = Decimal('1')
        cost_per_piece = (cost_per_bulk / cf).quantize(Decimal('0.0001'))
        ru_name = _retail_unit_name(product)
        bu_name = _bulk_unit_name(product)
        retail_unit = Unit.objects.filter(name__iexact=ru_name).first()
        bulk_unit = Unit.objects.filter(name__iexact=bu_name).first()
        if not retail_unit:
            retail_unit = Unit.objects.filter(name__iexact='piece').first()
        if not bulk_unit:
            bulk_unit = Unit.objects.filter(name__iexact='box').first()
        with transaction.atomic():
            for pl in PriceList.objects.filter(markup_percent__isnull=False).exclude(markup_percent=0):
                mult = 1 + (pl.markup_percent / 100)
                selling_per_bulk = (cost_per_bulk * mult).quantize(Decimal('0.01'))
                selling_per_piece = (cost_per_piece * mult).quantize(Decimal('0.01'))
                if bulk_unit:
                    Price.objects.update_or_create(
                        product=product,
                        price_list=pl,
                        unit=bulk_unit,
                        quantity_break=None,
                        defaults={'price': selling_per_bulk}
                    )
                if retail_unit:
                    Price.objects.update_or_create(
                        product=product,
                        price_list=pl,
                        unit=retail_unit,
                        quantity_break=None,
                        defaults={'price': selling_per_piece}
                    )
            # Sync product.retail_price and product.wholesale_price so POS/cart fallback and tax logic work
            update_fields = ['selling_price_set']
            retail_pl = PriceList.objects.filter(name__iexact='retail').first()
            wholesale_pl = PriceList.objects.filter(name__iexact='wholesale').first()
            if retail_pl and retail_unit:
                pr = Price.objects.filter(product=product, price_list=retail_pl, unit=retail_unit, quantity_break__isnull=True).first()
                if pr:
                    product.retail_price = pr.price
                    update_fields.append('retail_price')
            if wholesale_pl and bulk_unit:
                pw = Price.objects.filter(product=product, price_list=wholesale_pl, unit=bulk_unit, quantity_break__isnull=True).first()
                if pw:
                    product.wholesale_price = pw.price
                    update_fields.append('wholesale_price')
            product.selling_price_set = True
            product.save(update_fields=update_fields)

    @classmethod
    def set_product_prices(cls, product, retail_price, wholesale_price):
        """
        Legacy: set retail/wholesale on product and Price table. Prefer update_prices_from_cost when using markup.
        """
        from django.db import transaction
        retail_price = Decimal(str(retail_price))
        wholesale_price = Decimal(str(wholesale_price))
        with transaction.atomic():
            product.retail_price = retail_price
            product.wholesale_price = wholesale_price
            product.selling_price_set = True
            product.save(update_fields=['retail_price', 'wholesale_price', 'selling_price_set'])
            retail_pl = PriceList.objects.filter(name__iexact='retail').first()
            wholesale_pl = PriceList.objects.filter(name__iexact='wholesale').first()
            ru = _retail_unit_name(product)
            bu = _bulk_unit_name(product)
            retail_unit = Unit.objects.filter(name__iexact=ru).first()
            bulk_unit = Unit.objects.filter(name__iexact=bu).first()
            if retail_pl and retail_unit:
                Price.objects.update_or_create(
                    product=product, price_list=retail_pl, unit=retail_unit, quantity_break=None,
                    defaults={'price': retail_price}
                )
            if wholesale_pl and bulk_unit:
                Price.objects.update_or_create(
                    product=product, price_list=wholesale_pl, unit=bulk_unit, quantity_break=None,
                    defaults={'price': wholesale_price}
                )
