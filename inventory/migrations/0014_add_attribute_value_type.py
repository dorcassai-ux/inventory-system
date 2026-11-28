# Add Attribute.value_type (what values the attribute accepts)

from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('inventory', '0013_category_attribute_unit_spec'),
    ]

    operations = [
        migrations.AddField(
            model_name='attribute',
            name='value_type',
            field=models.CharField(
                choices=[
                    ('mixed', 'Mixed (letters, digits, symbols)'),
                    ('digits_only', 'Digits only'),
                    ('numbers_only', 'Numbers only (including decimals)'),
                    ('letters_only', 'Letters only'),
                    ('alphanumeric', 'Letters and digits only'),
                ],
                default='mixed',
                help_text='What values this attribute accepts',
                max_length=20,
            ),
        ),
    ]
