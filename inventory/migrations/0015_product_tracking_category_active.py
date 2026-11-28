# Product tracking settings, category is_active, optional pricing
# Preserves existing data; new fields have defaults.

from django.db import migrations, models


def set_has_expiry_to_track_expiry(apps, schema_editor):
    """Sync existing has_expiry to track_expiry for existing products."""
    Product = apps.get_model('inventory', 'Product')
    Product.objects.filter(has_expiry=True).update(track_expiry=True)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0014_add_attribute_value_type'),
    ]

    operations = [
        # Category: is_active for admin CRUD
        migrations.AddField(
            model_name='category',
            name='is_active',
            field=models.BooleanField(default=True, help_text='Inactive categories are hidden from product selection'),
        ),
        # Product: inventory tracking settings (influence stock receiving)
        migrations.AddField(
            model_name='product',
            name='track_batch',
            field=models.BooleanField(default=False, help_text='Require batch/lot number when receiving stock'),
        ),
        migrations.AddField(
            model_name='product',
            name='track_expiry',
            field=models.BooleanField(default=False, help_text='Require expiry date when receiving stock'),
        ),
        migrations.AddField(
            model_name='product',
            name='allow_serial',
            field=models.BooleanField(default=False, help_text='Allow serial number tracking'),
        ),
        migrations.AddField(
            model_name='product',
            name='reorder_level',
            field=models.PositiveIntegerField(blank=True, help_text='Reorder when stock falls below this (in base unit)', null=True),
        ),
        migrations.AddField(
            model_name='product',
            name='allow_negative_stock',
            field=models.BooleanField(default=False, help_text='Allow stock to go negative'),
        ),
        migrations.AddField(
            model_name='product',
            name='is_sellable',
            field=models.BooleanField(default=True, help_text='Available for sale at POS'),
        ),
        migrations.AddField(
            model_name='product',
            name='is_discontinued',
            field=models.BooleanField(default=False, help_text='Product discontinued'),
        ),
        # Sync has_expiry -> track_expiry for existing products
        migrations.RunPython(set_has_expiry_to_track_expiry, noop_reverse),
        # Pricing optional at upload (allow null; existing rows keep values)
        migrations.AlterField(
            model_name='product',
            name='cost_price',
            field=models.DecimalField(blank=True, decimal_places=2, default=0, help_text='Price per bulk unit from supplier (optional at creation)', max_digits=10, null=True),
        ),
        migrations.AlterField(
            model_name='product',
            name='wholesale_price',
            field=models.DecimalField(blank=True, decimal_places=2, default=0, help_text='Selling price per bulk unit to wholesale customers', max_digits=10, null=True),
        ),
        migrations.AlterField(
            model_name='product',
            name='retail_price',
            field=models.DecimalField(blank=True, decimal_places=2, default=0, help_text='Selling price per retail/base unit to retail customers', max_digits=10, null=True),
        ),
    ]
