# Manual migration: Category & Attribute Management spec (hierarchical categories, attributes per category, Unit type/conversion)

from decimal import Decimal
from django.core.validators import MinValueValidator
from django.db import migrations, models
from django.utils import timezone


def default_now():
    return timezone.now()


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0012_backfill_price_from_product'),
    ]

    operations = [
        # Unit: add type, conversion_factor, base_unit, timestamps
        migrations.AddField(
            model_name='unit',
            name='type',
            field=models.CharField(choices=[('base', 'Base'), ('selling', 'Selling')], default='base', max_length=20),
        ),
        migrations.AddField(
            model_name='unit',
            name='conversion_factor',
            field=models.DecimalField(blank=True, decimal_places=4, help_text='For selling: how many base units = 1 of this unit (e.g. 10 = 1 carton = 10 kg)', max_digits=12, null=True, validators=[MinValueValidator(Decimal('0.0001'))]),
        ),
        migrations.AddField(
            model_name='unit',
            name='base_unit',
            field=models.ForeignKey(blank=True, null=True, on_delete=models.CASCADE, related_name='selling_units', to='inventory.unit'),
        ),
        migrations.AddField(
            model_name='unit',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=default_now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='unit',
            name='updated_at',
            field=models.DateTimeField(auto_now=True, default=default_now),
            preserve_default=False,
        ),
        # Category: add base_unit, timestamps
        migrations.AddField(
            model_name='category',
            name='base_unit',
            field=models.ForeignKey(blank=True, null=True, on_delete=models.SET_NULL, related_name='categories_using_as_base', to='inventory.unit'),
        ),
        migrations.AddField(
            model_name='category',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=default_now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='category',
            name='updated_at',
            field=models.DateTimeField(auto_now=True, default=default_now),
            preserve_default=False,
        ),
        # Attribute: rename required -> is_required, add category, display_order, parent_attribute, timestamps
        migrations.RenameField(
            model_name='attribute',
            old_name='required',
            new_name='is_required',
        ),
        migrations.AddField(
            model_name='attribute',
            name='category',
            field=models.ForeignKey(blank=True, null=True, on_delete=models.CASCADE, related_name='attributes', to='inventory.category'),
        ),
        migrations.AddField(
            model_name='attribute',
            name='display_order',
            field=models.PositiveIntegerField(default=0),
        ),
        migrations.AddField(
            model_name='attribute',
            name='parent_attribute',
            field=models.ForeignKey(blank=True, null=True, on_delete=models.CASCADE, related_name='child_attributes', to='inventory.attribute'),
        ),
        migrations.AddField(
            model_name='attribute',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=default_now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='attribute',
            name='updated_at',
            field=models.DateTimeField(auto_now=True, default=default_now),
            preserve_default=False,
        ),
        # AttributeOption: timestamps
        migrations.AddField(
            model_name='attributeoption',
            name='created_at',
            field=models.DateTimeField(auto_now_add=True, default=default_now),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name='attributeoption',
            name='updated_at',
            field=models.DateTimeField(auto_now=True, default=default_now),
            preserve_default=False,
        ),
    ]
