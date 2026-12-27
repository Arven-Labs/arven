from django.db import migrations, models


class Migration(migrations.Migration):
    initial = True

    # A restrição tem o mesmo nome na tabela antiga, e o nome é único no schema: a antiga sai
    # primeiro. A tabela antiga só guardava contadores de 20 minutos.
    dependencies = [
        ("oauth", "0004_delete_ratewindow"),
    ]

    operations = [
        migrations.CreateModel(
            name="RateWindow",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True, primary_key=True, serialize=False, verbose_name="ID"
                    ),
                ),
                ("key", models.CharField(max_length=64)),
                ("window_start", models.DateTimeField(db_index=True)),
                ("count", models.PositiveIntegerField()),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(fields=("key",), name="rate_window_key_unique"),
                ],
            },
        ),
    ]
