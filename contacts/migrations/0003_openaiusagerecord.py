from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("contacts", "0002_contact_search_vector_embedding"),
    ]

    operations = [
        migrations.CreateModel(
            name="OpenAIUsageRecord",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("created_at", models.DateTimeField(auto_now_add=True, db_index=True)),
                (
                    "operation",
                    models.CharField(
                        choices=[
                            ("embedding", "Embeddings"),
                            ("chat", "Chat completion"),
                            ("chat_stream", "Chat completion (stream)"),
                        ],
                        max_length=32,
                    ),
                ),
                ("model", models.CharField(max_length=80)),
                ("prompt_tokens", models.PositiveIntegerField(default=0)),
                ("completion_tokens", models.PositiveIntegerField(default=0)),
                ("total_tokens", models.PositiveIntegerField(default=0)),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
    ]
