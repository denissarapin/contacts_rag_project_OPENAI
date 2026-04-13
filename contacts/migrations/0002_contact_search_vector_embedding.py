from django.db import migrations, models
from pgvector.django import VectorField


def populate_search_documents(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    Contact = apps.get_model("contacts", "Contact")
    ContactStatus = apps.get_model("contacts", "ContactStatus")
    for c in Contact.objects.iterator(chunk_size=500):
        sn = ""
        if c.status_id:
            sn = (
                ContactStatus.objects.filter(pk=c.status_id)
                .values_list("name", flat=True)
                .first()
                or ""
            )
        parts = [
            (c.last_name or "").strip(),
            (c.first_name or "").strip(),
            (c.city or "").strip(),
            (c.email or "").strip(),
            (c.phone_number or "").strip(),
            sn,
        ]
        doc = " | ".join(p for p in parts if p)
        Contact.objects.filter(pk=c.pk).update(search_document=doc)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("contacts", "0001_initial"),
    ]

    operations = [
        migrations.RunSQL(
            sql="CREATE EXTENSION IF NOT EXISTS vector;",
            reverse_sql="DROP EXTENSION IF EXISTS vector CASCADE;",
        ),
        migrations.AddField(
            model_name="contact",
            name="search_document",
            field=models.TextField(blank=True, default=""),
        ),
        migrations.RunPython(populate_search_documents, noop_reverse),
        migrations.AddField(
            model_name="contact",
            name="embedding",
            field=VectorField(dimensions=1536, null=True, blank=True),
        ),
        migrations.RunSQL(
            sql="""
            ALTER TABLE contacts_contact
            ADD COLUMN search_vector tsvector
            GENERATED ALWAYS AS (to_tsvector('simple', coalesce(search_document, ''))) STORED;
            """,
            reverse_sql="ALTER TABLE contacts_contact DROP COLUMN IF EXISTS search_vector;",
        ),
        migrations.RunSQL(
            sql="""
            CREATE INDEX contacts_contact_search_vector_gin
            ON contacts_contact USING gin (search_vector);
            """,
            reverse_sql="DROP INDEX IF EXISTS contacts_contact_search_vector_gin;",
        ),
    ]
