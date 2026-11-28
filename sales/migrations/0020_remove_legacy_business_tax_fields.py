# Remove per-business rate fields (taxes now in accounting.Tax + TaxConfiguration)

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0019_accountant_pos_taxes'),
        ('accounting', '0005_accountant_pos_taxes'),
    ]

    operations = [
        migrations.RemoveField(model_name='business', name='covid_levy_rate'),
        migrations.RemoveField(model_name='business', name='default_price_tax_inclusive'),
        migrations.RemoveField(model_name='business', name='getfund_rate'),
        migrations.RemoveField(model_name='business', name='nhil_rate'),
        migrations.RemoveField(model_name='business', name='use_flat_tax_display'),
        migrations.RemoveField(model_name='business', name='vat_rate'),
        migrations.RemoveField(model_name='cart', name='price_tax_inclusive'),
        migrations.RemoveField(model_name='cartitem', name='is_taxable'),
    ]
