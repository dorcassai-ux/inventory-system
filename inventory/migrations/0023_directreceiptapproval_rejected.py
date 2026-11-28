# Add rejected status and fields for manager reject of direct received stock

from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ('inventory', '0022_breakbulktransfer_transfer_unit'),
    ]

    operations = [
        migrations.AddField(
            model_name='directreceiptapproval',
            name='rejected_at',
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name='directreceiptapproval',
            name='rejected_by',
            field=models.ForeignKey(blank=True, null=True, on_delete=models.SET_NULL, related_name='rejected_direct_receipts', to=settings.AUTH_USER_MODEL),
        ),
        migrations.AddField(
            model_name='directreceiptapproval',
            name='rejection_reason',
            field=models.TextField(blank=True, help_text='Reason for rejection (e.g. suspicious or problem with receipt)'),
        ),
        migrations.AlterField(
            model_name='directreceiptapproval',
            name='status',
            field=models.CharField(choices=[('pending', 'Pending'), ('approved', 'Approved'), ('rejected', 'Rejected')], default='pending', max_length=20),
        ),
    ]
