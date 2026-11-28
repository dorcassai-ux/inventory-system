# Generated migration: Cart POS location (stock deducted from this location only)

from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ('sales', '0015_cart_customer_group'),
    ]

    operations = [
        migrations.AddField(
            model_name='cart',
            name='pos_location',
            field=models.ForeignKey(
                blank=True,
                help_text='POS terminal location; stock is deducted from this location only.',
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name='pos_carts',
                to='inventory.location'
            ),
        ),
    ]
