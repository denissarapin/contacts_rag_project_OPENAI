from django.db import migrations, models


JOBS = [
    "programista",
    "lekarz",
    "pielęgniarka",
    "nauczyciel",
    "kucharz",
    "kierowca",
    "sprzedawca",
    "mechanik",
    "elektryk",
    "hydraulik",
    "budowlaniec",
    "inżynier",
    "księgowy",
    "prawnik",
    "policjant",
    "strażak",
    "fryzjer",
    "kelner",
    "magazynier",
    "pracownik biurowy",
]

SENIORITIES = ["junior", "middle", "senior"]


def assign_job_seniority_and_refresh_search_document(apps, schema_editor):
    Contact = apps.get_model("contacts", "Contact")
    ContactStatus = apps.get_model("contacts", "ContactStatus")
    status_map = dict(ContactStatus.objects.values_list("id", "name"))

    for idx, contact in enumerate(Contact.objects.order_by("id").iterator(chunk_size=500)):
        job = JOBS[idx % len(JOBS)]
        seniority = SENIORITIES[idx % len(SENIORITIES)]
        status_name = status_map.get(contact.status_id, "")
        parts = [
            (contact.last_name or "").strip(),
            (contact.first_name or "").strip(),
            (contact.city or "").strip(),
            (job or "").strip(),
            (seniority or "").strip(),
            (contact.email or "").strip(),
            (contact.phone_number or "").strip(),
            (status_name or "").strip(),
        ]
        Contact.objects.filter(pk=contact.pk).update(
            job=job,
            seniority=seniority,
            search_document=" | ".join(p for p in parts if p),
            embedding=None,
        )


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("contacts", "0004_openaiusagerecord_breakdown"),
    ]

    operations = [
        migrations.AddField(
            model_name="contact",
            name="job",
            field=models.CharField(
                choices=[
                    ("programista", "programista"),
                    ("lekarz", "lekarz"),
                    ("pielęgniarka", "pielęgniarka"),
                    ("nauczyciel", "nauczyciel"),
                    ("kucharz", "kucharz"),
                    ("kierowca", "kierowca"),
                    ("sprzedawca", "sprzedawca"),
                    ("mechanik", "mechanik"),
                    ("elektryk", "elektryk"),
                    ("hydraulik", "hydraulik"),
                    ("budowlaniec", "budowlaniec"),
                    ("inżynier", "inżynier"),
                    ("księgowy", "księgowy"),
                    ("prawnik", "prawnik"),
                    ("policjant", "policjant"),
                    ("strażak", "strażak"),
                    ("fryzjer", "fryzjer"),
                    ("kelner", "kelner"),
                    ("magazynier", "magazynier"),
                    ("pracownik biurowy", "pracownik biurowy"),
                ],
                default="programista",
                max_length=40,
            ),
        ),
        migrations.AddField(
            model_name="contact",
            name="seniority",
            field=models.CharField(
                choices=[("junior", "junior"), ("middle", "middle"), ("senior", "senior")],
                default="junior",
                max_length=10,
            ),
        ),
        migrations.RunPython(assign_job_seniority_and_refresh_search_document, noop_reverse),
    ]
