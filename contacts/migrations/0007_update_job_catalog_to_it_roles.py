from django.db import migrations, models


JOB_MAPPING = {
    "software engineer": "full stack developer",
    "doctor": "data scientist",
    "nurse": "qa automation engineer",
    "teacher": "frontend developer",
    "chef": "backend developer",
    "driver": "devops engineer",
    "salesperson": "ui/ux designer",
    "mechanic": "system administrator",
    "electrician": "network engineer",
    "plumber": "cloud engineer",
    "construction worker": "devops engineer",
    "engineer": "backend developer",
    "accountant": "data engineer",
    "lawyer": "cybersecurity engineer",
    "police officer": "cybersecurity engineer",
    "firefighter": "devops engineer",
    "hairdresser": "ui/ux designer",
    "waiter": "frontend developer",
    "warehouse worker": "system administrator",
    "office worker": "database administrator",
    "frontend developer": "frontend developer",
    "backend developer": "backend developer",
    "full stack developer": "full stack developer",
    "mobile app developer": "mobile app developer",
    "devops engineer": "devops engineer",
    "qa automation engineer": "qa automation engineer",
    "data scientist": "data scientist",
    "data engineer": "data engineer",
    "machine learning engineer": "machine learning engineer",
    "cybersecurity engineer": "cybersecurity engineer",
    "cloud engineer": "cloud engineer",
    "system administrator": "system administrator",
    "network engineer": "network engineer",
    "ui/ux designer": "ui/ux designer",
    "database administrator": "database administrator",
}


def forward_map_jobs(apps, schema_editor):
    Contact = apps.get_model("contacts", "Contact")
    unknown_jobs = sorted(
        {
            (job or "").strip().lower()
            for job in Contact.objects.values_list("job", flat=True)
            if (job or "").strip().lower() not in JOB_MAPPING
        }
    )
    if unknown_jobs:
        raise RuntimeError(
            "Unmapped job values found. Extend JOB_MAPPING before migration: "
            + ", ".join(unknown_jobs)
        )
    for old_job, new_job in JOB_MAPPING.items():
        Contact.objects.filter(job__iexact=old_job).update(job=new_job)


def backward_noop(apps, schema_editor):
    pass


class Migration(migrations.Migration):
    dependencies = [
        ("contacts", "0006_english_canonical_job_status"),
    ]

    operations = [
        migrations.AlterField(
            model_name="contact",
            name="job",
            field=models.CharField(
                choices=[
                    ("frontend developer", "frontend developer"),
                    ("backend developer", "backend developer"),
                    ("full stack developer", "full stack developer"),
                    ("mobile app developer", "mobile app developer"),
                    ("devops engineer", "devops engineer"),
                    ("qa automation engineer", "qa automation engineer"),
                    ("data scientist", "data scientist"),
                    ("data engineer", "data engineer"),
                    ("machine learning engineer", "machine learning engineer"),
                    ("cybersecurity engineer", "cybersecurity engineer"),
                    ("cloud engineer", "cloud engineer"),
                    ("system administrator", "system administrator"),
                    ("network engineer", "network engineer"),
                    ("ui/ux designer", "ui/ux designer"),
                    ("database administrator", "database administrator"),
                ],
                default="backend developer",
                max_length=40,
            ),
        ),
        migrations.RunPython(forward_map_jobs, backward_noop),
    ]
