# Product: tax_rate_ids (multiple tax rates from accountant)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0016_pricelist_markup_product_taxable'),
    ]

    operations = [
        migrations.AddField(
            model_name='product',
            name='tax_rate_ids',
            field=models.JSONField(
                blank=True,
                default=list,
                help_text='IDs of tax rates (from Accountant) that apply to this product; multiple selection.',
            ),
        ),
    ]
