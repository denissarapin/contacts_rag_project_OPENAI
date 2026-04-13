from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contacts", "0003_openaiusagerecord"),
    ]

    operations = [
        migrations.AddField(
            model_name="openaiusagerecord",
            name="embedding_kind",
            field=models.CharField(
                blank=True,
                choices=[
                    ("document", "Document / contact indexing"),
                    ("query", "Query-time (RAG search)"),
                    ("unknown", "Unknown embedding call"),
                ],
                help_text="Только для operation=embedding: ingestion vs query; для чата — пусто.",
                max_length=20,
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_embedding_input",
            field=models.PositiveIntegerField(
                blank=True,
                help_text="Оценка tiktoken по входным строкам эмбеддинга (estimated).",
                null=True,
            ),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_history",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_rag_context",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_system_persona",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_system_rag_rules",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_user_envelope",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="openaiusagerecord",
            name="est_tokens_user_message",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
