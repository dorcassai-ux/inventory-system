# Set all products to active for testing (POS shows all active products)

from django.db import migrations


def set_all_products_active(apps, schema_editor):
    Product = apps.get_model('inventory', 'Product')
    Product.objects.all().update(is_active=True)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0019_add_cost_includes_vat_pending_direct'),
    ]

    operations = [
        migrations.RunPython(set_all_products_active, noop_reverse),
    ]
