"""Add ScheduledDelivery, which stops a scheduled email being sent twice (#919).

One new, empty table; nothing else changes. See ScheduledDelivery for how it is used.
"""
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("qatrack_core", "0002_cache_table"),
    ]

    operations = [
        migrations.CreateModel(
            name="ScheduledDelivery",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("kind", models.CharField(max_length=100)),
                ("object_id", models.PositiveBigIntegerField()),
                ("occurrence", models.CharField(max_length=255)),
                ("created", models.DateTimeField(auto_now_add=True)),
                ("claimed_at", models.DateTimeField(blank=True, null=True)),
                ("sent_at", models.DateTimeField(blank=True, null=True)),
            ],
            options={
                "default_permissions": (),
            },
        ),
        migrations.AddConstraint(
            model_name="scheduleddelivery",
            constraint=models.UniqueConstraint(
                fields=("kind", "object_id", "occurrence"),
                name="qatrack_core_scheduleddelivery_unique_occurrence",
            ),
        ),
    ]
