from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounting', '0007_vatreturn_tax_module_fields'),
    ]

    operations = [
        migrations.AddField(
            model_name='vatreturn',
            name='adjustments_total',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Prior-period corrections, penalties, credits (positive increases amount due to GRA).',
                max_digits=12,
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='declared_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='declared_by_name',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='require_supplier_invoice_for_input',
            field=models.BooleanField(
                default=False,
                help_text='If True, input VAT included only where supplier invoice ref is on the stock movement.',
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='snapshot_exempt_zero_rated_sales',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Sum of sale totals for exempt / zero-rated supplies in scope.',
                max_digits=14,
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='snapshot_taxable_supplies',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Sum of (subtotal − discount) for standard-rated completed sales in scope.',
                max_digits=14,
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='snapshot_total_purchase_cost',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Sum of purchase movement costs in scope for the period.',
                max_digits=14,
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='snapshot_total_sales_amount',
            field=models.DecimalField(
                decimal_places=2,
                default=0,
                help_text='Sum of completed sale totals in scope for the period.',
                max_digits=14,
            ),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='taxpayer_snapshot_name',
            field=models.CharField(blank=True, max_length=200),
        ),
        migrations.AddField(
            model_name='vatreturn',
            name='taxpayer_snapshot_tin',
            field=models.CharField(blank=True, max_length=50),
        ),
    ]
