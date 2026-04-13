from django.conf import settings
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Contact


@receiver(post_save, sender=Contact, dispatch_uid="contacts.schedule_contact_embedding")
def schedule_contact_embedding(sender, instance, **kwargs):
    if not getattr(settings, "RAG_INDEX_EMBEDDINGS", True):
        return
    if kwargs.get("raw"):
        return
    from .tasks import index_contact_embedding

    index_contact_embedding.delay(instance.pk)
