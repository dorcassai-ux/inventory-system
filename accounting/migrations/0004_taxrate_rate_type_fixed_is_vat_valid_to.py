# Add TaxRate fields: rate_type, fixed_amount, is_vat, valid_to

from decimal import Decimal
from django.db import migrations, models
import django.core.validators


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0003_add_tax_rate'),
    ]

    operations = [
        migrations.AddField(
            model_name='taxrate',
            name='rate_type',
            field=models.CharField(
                choices=[('percentage', 'Percentage (%)'), ('fixed', 'Fixed Amount')],
                default='percentage',
                max_length=20
            ),
        ),
        migrations.AddField(
            model_name='taxrate',
            name='fixed_amount',
            field=models.DecimalField(
                blank=True,
                decimal_places=2,
                default=None,
                help_text='Fixed tax amount per unit (used when rate_type=fixed)',
                max_digits=10,
                null=True,
                validators=[django.core.validators.MinValueValidator(Decimal('0'))]
            ),
        ),
        migrations.AddField(
            model_name='taxrate',
            name='is_vat',
            field=models.BooleanField(
                default=False,
                help_text='Yes = used for Input/Output VAT reporting. Only one tax should be VAT.'
            ),
        ),
        migrations.AddField(
            model_name='taxrate',
            name='valid_to',
            field=models.DateField(
                blank=True,
                help_text='Valid to (optional); tax available only within Valid From–Valid To',
                null=True
            ),
        ),
    ]
