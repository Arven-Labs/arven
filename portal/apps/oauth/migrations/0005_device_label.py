from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("oauth", "0004_delete_ratewindow"),
    ]

    operations = [
        migrations.AddField(
            model_name="authorizationcode",
            name="label",
            field=models.CharField(blank=True, db_default="", default="", max_length=40),
        ),
        migrations.AddField(
            model_name="devicecredential",
            name="label",
            field=models.CharField(blank=True, db_default="", default="", max_length=40),
        ),
    ]
