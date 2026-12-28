from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("oauth", "0005_device_label"),
    ]

    operations = [
        migrations.CreateModel(
            name="IssueNotice",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("email", models.CharField(max_length=254)),
                ("created_at", models.DateTimeField()),
                ("attempted_at", models.DateTimeField(blank=True, null=True)),
            ],
        ),
    ]
