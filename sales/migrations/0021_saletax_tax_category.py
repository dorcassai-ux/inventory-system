# Generated manually for generic tax reporting

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0020_remove_legacy_business_tax_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='saletax',
            name='tax_category',
            field=models.CharField(
                choices=[
                    ('VAT_LIKE', 'VAT-like'),
                    ('NON_VAT', 'Government levy'),
                    ('CHARGE', 'Charge'),
                ],
                db_index=True,
                default='VAT_LIKE',
                help_text='Snapshot of tax category at checkout; drives VAT vs other-tax reporting.',
                max_length=16,
            ),
        ),
    ]
