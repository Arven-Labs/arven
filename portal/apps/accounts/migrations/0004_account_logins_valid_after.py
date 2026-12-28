from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0003_account_email"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="logins_valid_after",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
