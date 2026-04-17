from django.db import migrations, models


STATUS_MAPPING = {
    "new": "new",
    "nowy": "new",
    "in progress": "in progress",
    "w trakcie": "in progress",
    "lost": "lost",
    "zagubiony": "lost",
    "outdated": "outdated",
    "nieaktualny": "outdated",
}

JOB_MAPPING = {
    "programista": "software engineer",
    "software engineer": "software engineer",
    "developer": "software engineer",
    "lekarz": "doctor",
    "doctor": "doctor",
    "pielęgniarka": "nurse",
    "nurse": "nurse",
    "nauczyciel": "teacher",
    "teacher": "teacher",
    "kucharz": "chef",
    "chef": "chef",
    "kierowca": "driver",
    "driver": "driver",
    "sprzedawca": "salesperson",
    "salesperson": "salesperson",
    "mechanik": "mechanic",
    "mechanic": "mechanic",
    "elektryk": "electrician",
    "electrician": "electrician",
    "hydraulik": "plumber",
    "plumber": "plumber",
    "budowlaniec": "construction worker",
    "construction worker": "construction worker",
    "inżynier": "engineer",
    "engineer": "engineer",
    "księgowy": "accountant",
    "accountant": "accountant",
    "prawnik": "lawyer",
    "lawyer": "lawyer",
    "policjant": "police officer",
    "police officer": "police officer",
    "strażak": "firefighter",
    "firefighter": "firefighter",
    "fryzjer": "hairdresser",
    "hairdresser": "hairdresser",
    "kelner": "waiter",
    "waiter": "waiter",
    "magazynier": "warehouse worker",
    "warehouse worker": "warehouse worker",
    "pracownik biurowy": "office worker",
    "office worker": "office worker",
}

CANONICAL_STATUS_NAMES = ("new", "in progress", "lost", "outdated")


def forward_english_canonical(apps, schema_editor):
    Contact = apps.get_model("contacts", "Contact")
    ContactStatus = apps.get_model("contacts", "ContactStatus")

    status_id_by_name = {
        (name or "").strip().lower(): sid
        for sid, name in ContactStatus.objects.values_list("id", "name")
    }
    canonical_status_ids = {}
    for name in CANONICAL_STATUS_NAMES:
        status, _ = ContactStatus.objects.get_or_create(name=name)
        canonical_status_ids[name] = status.id

    unknown_statuses = sorted(
        {
            (name or "").strip()
            for name in ContactStatus.objects.values_list("name", flat=True)
            if (name or "").strip().lower() not in STATUS_MAPPING
        }
    )
    if unknown_statuses:
        raise RuntimeError(
            "Unmapped status values found. Extend STATUS_MAPPING before migration: "
            + ", ".join(unknown_statuses)
        )

    unknown_jobs = sorted(
        {
            (job or "").strip()
            for job in Contact.objects.values_list("job", flat=True)
            if (job or "").strip().lower() not in JOB_MAPPING
        }
    )
    if unknown_jobs:
        raise RuntimeError(
            "Unmapped job values found. Extend JOB_MAPPING before migration: "
            + ", ".join(unknown_jobs)
        )

    for contact in Contact.objects.select_related("status").all().iterator(chunk_size=500):
        old_status_name = ((contact.status.name if contact.status_id else "") or "").strip().lower()
        old_job = (contact.job or "").strip().lower()
        canonical_status = STATUS_MAPPING.get(old_status_name)
        canonical_job = JOB_MAPPING.get(old_job)
        if canonical_status is None or canonical_job is None:
            continue
        Contact.objects.filter(pk=contact.pk).update(
            status_id=canonical_status_ids[canonical_status],
            job=canonical_job,
        )

    for status in ContactStatus.objects.exclude(name__in=CANONICAL_STATUS_NAMES):
        if not Contact.objects.filter(status_id=status.id).exists():
            status.delete()


def backward_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("contacts", "0005_contact_job_seniority"),
    ]

    operations = [
        migrations.AlterField(
            model_name="contact",
            name="job",
            field=models.CharField(
                choices=[
                    ("software engineer", "software engineer"),
                    ("doctor", "doctor"),
                    ("nurse", "nurse"),
                    ("teacher", "teacher"),
                    ("chef", "chef"),
                    ("driver", "driver"),
                    ("salesperson", "salesperson"),
                    ("mechanic", "mechanic"),
                    ("electrician", "electrician"),
                    ("plumber", "plumber"),
                    ("construction worker", "construction worker"),
                    ("engineer", "engineer"),
                    ("accountant", "accountant"),
                    ("lawyer", "lawyer"),
                    ("police officer", "police officer"),
                    ("firefighter", "firefighter"),
                    ("hairdresser", "hairdresser"),
                    ("waiter", "waiter"),
                    ("warehouse worker", "warehouse worker"),
                    ("office worker", "office worker"),
                ],
                default="software engineer",
                max_length=40,
            ),
        ),
        migrations.RunPython(forward_english_canonical, backward_noop),
    ]
