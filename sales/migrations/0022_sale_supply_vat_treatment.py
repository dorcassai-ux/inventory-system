from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0021_saletax_tax_category'),
    ]

    operations = [
        migrations.AddField(
            model_name='sale',
            name='supply_vat_treatment',
            field=models.CharField(
                choices=[
                    ('STANDARD', 'Standard rated'),
                    ('ZERO_RATED', 'Zero rated'),
                    ('EXEMPT', 'Exempt'),
                ],
                db_index=True,
                default='STANDARD',
                help_text='GRA supply classification. VAT_LIKE taxes apply only where treatment is Standard (POS default).',
                max_length=16,
            ),
        ),
    ]
