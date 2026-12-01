from django.apps import AppConfig


class FormsConfig(AppConfig):
    """Fillable forms sent to named recipients (the stakeholder's question 14)."""

    default_auto_field = "django.db.models.BigAutoField"
    name = "forms"
    verbose_name = "Forms"
