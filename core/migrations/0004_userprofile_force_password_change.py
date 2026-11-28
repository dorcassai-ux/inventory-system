from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_role_and_profile_role_length"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="force_password_change",
            field=models.BooleanField(default=False),
        ),
    ]

