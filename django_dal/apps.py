from django.apps import AppConfig


class DjangoDALConfig(AppConfig):
    name = "django_dal"

    def ready(self) -> None:
        """Register the system checks of the package."""
        import django_dal.checks  # noqa: F401
