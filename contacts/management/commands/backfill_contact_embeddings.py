from django.core.management.base import BaseCommand

from contacts.models import Contact
from contacts.tasks import index_contact_embedding


class Command(BaseCommand):
    help = "Queue Celery tasks to recompute embeddings for contacts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--missing-only",
            action="store_true",
            help="Only for records without an embedding",
        )

    def handle(self, *args, **options):
        qs = Contact.objects.all().order_by("pk")
        if options["missing_only"]:
            qs = qs.filter(embedding__isnull=True)
        pks = list(qs.values_list("pk", flat=True))
        for pk in pks:
            index_contact_embedding.delay(pk)
        self.stdout.write(self.style.SUCCESS(f"Queued {len(pks)} embedding task(s)."))
