from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("oauth", "0006_issue_notice"),
    ]

    operations = [
        migrations.AddField(
            model_name="authorizationcode",
            name="authenticated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="devicecredential",
            name="authenticated_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
    ]
