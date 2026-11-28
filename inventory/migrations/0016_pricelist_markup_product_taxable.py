# PriceList: markup_percent, min_quantity. Product: is_taxable.

from decimal import Decimal
from django.db import migrations, models
from django.core.validators import MinValueValidator


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0015_product_tracking_category_active'),
    ]

    operations = [
        migrations.AddField(
            model_name='pricelist',
            name='markup_percent',
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                help_text='Selling price = cost × (1 + markup%/100). Leave blank for manual prices.',
                max_digits=6,
                null=True,
                validators=[MinValueValidator(Decimal('0'))],
            ),
        ),
        migrations.AddField(
            model_name='pricelist',
            name='min_quantity',
            field=models.PositiveIntegerField(
                blank=True,
                help_text='Minimum quantity (in base unit) for this price list at POS; e.g. wholesale tier.',
                null=True,
            ),
        ),
        migrations.AddField(
            model_name='product',
            name='is_taxable',
            field=models.BooleanField(
                default=True,
                help_text='When checked, tax applies in POS (receipt, cart, reports).',
            ),
        ),
    ]
