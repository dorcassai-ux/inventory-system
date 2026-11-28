# Generated data migration: backfill Price table from Product.retail_price / wholesale_price
# Single source of truth going forward is Price table; this ensures existing products have Price rows.

from decimal import Decimal
from django.db import migrations


def backfill_prices(apps, schema_editor):
    Product = apps.get_model('inventory', 'Product')
    Unit = apps.get_model('inventory', 'Unit')
    PriceList = apps.get_model('inventory', 'PriceList')
    Price = apps.get_model('inventory', 'Price')
    retail_pl, _ = PriceList.objects.get_or_create(name='Retail', defaults={})
    wholesale_pl, _ = PriceList.objects.get_or_create(name='Wholesale', defaults={})
    for product in Product.objects.all():
        ru = (product.retail_unit or 'piece').lower()
        bu = (product.bulk_unit or 'box').lower()
        retail_unit = Unit.objects.filter(name__iexact=ru).first()
        bulk_unit = Unit.objects.filter(name__iexact=bu).first()
        if not retail_unit:
            retail_unit, _ = Unit.objects.get_or_create(name=ru, defaults={})
        if not bulk_unit:
            bulk_unit, _ = Unit.objects.get_or_create(name=bu, defaults={})
        if retail_pl and retail_unit and product.retail_price is not None:
            Price.objects.get_or_create(
                product=product, price_list=retail_pl, unit=retail_unit, quantity_break=None,
                defaults={'price': product.retail_price}
            )
        if wholesale_pl and bulk_unit and product.wholesale_price is not None:
            Price.objects.get_or_create(
                product=product, price_list=wholesale_pl, unit=bulk_unit, quantity_break=None,
                defaults={'price': product.wholesale_price}
            )


def noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0011_smart_retail_wholesale_enhancement'),
    ]

    operations = [
        migrations.RunPython(backfill_prices, noop),
    ]
