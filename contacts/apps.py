from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _ensure_default_contact_statuses(sender, *, apps, **kwargs):
    if sender.label != "contacts":
        return
    ContactStatus = apps.get_model("contacts", "ContactStatus")
    for status_name in ("new", "in progress", "lost", "outdated"):
        ContactStatus.objects.get_or_create(name=status_name)


class ContactsConfig(AppConfig):
    name = "contacts"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        post_migrate.connect(
            _ensure_default_contact_statuses,
            sender=self,
            dispatch_uid="contacts.ensure_default_statuses",
        )
        import contacts.signals  # noqa: F401
