from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("oauth", "0003_ratewindow"),
    ]

    operations = [
        migrations.DeleteModel(name="RateWindow"),
    ]
