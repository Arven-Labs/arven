from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("accounts", "0002_account_sessions_valid_after_identity"),
    ]

    operations = [
        migrations.AddField(
            model_name="account",
            name="email",
            field=models.CharField(blank=True, db_default="", default="", max_length=254),
        ),
    ]
