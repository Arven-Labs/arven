from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_account_sessions_valid_after_identity"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="email",
            field=models.CharField(blank=True, default="", max_length=254),
        ),
    ]
