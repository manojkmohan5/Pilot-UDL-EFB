import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0003_apitoken_oxygen_source"),
        ("release", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Allocation",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("released_at", models.DateTimeField(default=django.utils.timezone.now)),
                (
                    "consumer",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="allocations", to="core.apitoken"),
                ),
                (
                    "released_by",
                    models.ForeignKey(
                        blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to=settings.AUTH_USER_MODEL
                    ),
                ),
                (
                    "revision",
                    models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="allocations", to="core.revision"),
                ),
            ],
            options={
                "ordering": ["released_at", "pk"],
                "constraints": [models.UniqueConstraint(fields=("revision", "consumer"), name="unique_allocation")],
            },
        ),
    ]
