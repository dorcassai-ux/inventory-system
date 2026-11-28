import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('inventory', '0027_tax_engine_and_business'),
    ]

    operations = [
        migrations.AddField(
            model_name='stockmovement',
            name='supplier_invoice_date',
            field=models.DateField(blank=True, help_text='Date on supplier invoice', null=True),
        ),
        migrations.AddField(
            model_name='stockmovement',
            name='supplier_invoice_number',
            field=models.CharField(
                blank=True,
                help_text='Supplier tax invoice number — input VAT counts toward returns only when recorded (see accountant VAT settings).',
                max_length=100,
            ),
        ),
        migrations.AddField(
            model_name='stockmovement',
            name='supplier_invoice_recorded_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='stockmovement',
            name='supplier_invoice_recorded_by',
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='movements_invoice_recorded',
                to=settings.AUTH_USER_MODEL,
            ),
        ),
    ]
