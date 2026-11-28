# VATReturn fields for Tax Management (SaleTax / PurchaseTax) breakdown

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0021_saletax_tax_category'),
        ('accounting', '0006_business_taxes_purchase_tax'),
    ]

    operations = [
        migrations.AlterUniqueTogether(
            name='vatreturn',
            unique_together=set(),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='business',
            field=models.ForeignKey(
                blank=True,
                help_text='Optional: limit sales/inventory figures to this business. Leave blank for all.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='vat_returns',
                to='sales.business',
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='input_vat_inventory',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Input VAT-like from purchases (PurchaseTax + legacy movements).', max_digits=12),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='input_vat_expenses',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Input VAT from approved expenses in period.', max_digits=12),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='output_levies_other',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Other non–VAT-like output taxes (names not matching NHIL/GETFund/COVID).', max_digits=12),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='other_input_taxes',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Non–VAT-like purchase taxes (informational; not in net VAT).', max_digits=12),
        ),
        migrations.AlterField(
            model_name='vatreturn',
            name='input_vat',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Total claimable input VAT (inventory + expenses) for net calculation.', max_digits=12),
        ),
        migrations.AlterField(
            model_name='vatreturn',
            name='output_vat',
            field=models.DecimalField(decimal_places=2, default=0, help_text='Output VAT-like tax (SaleTax category VAT_LIKE).', max_digits=12),
        ),
        migrations.AlterField(
            model_name='vatreturn',
            name='output_vat_getfund',
            field=models.DecimalField(decimal_places=2, default=0, help_text='GETFund/COVID-style levies on sales', max_digits=12),
        ),
        migrations.AlterField(
            model_name='vatreturn',
            name='output_vat_nhil',
            field=models.DecimalField(decimal_places=2, default=0, help_text='NHIL-style levies on sales', max_digits=12),
        ),
        migrations.AddConstraint(
            model_name='vatreturn',
            constraint=models.UniqueConstraint(fields=('period_start', 'period_end', 'business'), name='accounting_vatreturn_period_business_uniq'),
        ),
    ]
