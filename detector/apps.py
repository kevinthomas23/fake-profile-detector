from django.apps import AppConfig


class DetectorConfig(AppConfig):
    name = 'detector'

    def ready(self):
        from . import signals  # noqa: F401  (registers the signal handlers)
