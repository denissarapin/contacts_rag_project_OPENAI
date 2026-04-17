from django.conf import settings
from django.db import models
from pgvector.django import VectorField

CANONICAL_STATUS_NAMES = ("new", "in progress", "lost", "outdated")


class ContactStatus(models.Model):
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Contact(models.Model):
    class Job(models.TextChoices):
        FRONTEND_DEVELOPER = "frontend developer", "frontend developer"
        BACKEND_DEVELOPER = "backend developer", "backend developer"
        FULL_STACK_DEVELOPER = "full stack developer", "full stack developer"
        MOBILE_APP_DEVELOPER = "mobile app developer", "mobile app developer"
        DEVOPS_ENGINEER = "devops engineer", "devops engineer"
        QA_AUTOMATION_ENGINEER = "qa automation engineer", "qa automation engineer"
        DATA_SCIENTIST = "data scientist", "data scientist"
        DATA_ENGINEER = "data engineer", "data engineer"
        MACHINE_LEARNING_ENGINEER = "machine learning engineer", "machine learning engineer"
        CYBERSECURITY_ENGINEER = "cybersecurity engineer", "cybersecurity engineer"
        CLOUD_ENGINEER = "cloud engineer", "cloud engineer"
        SYSTEM_ADMINISTRATOR = "system administrator", "system administrator"
        NETWORK_ENGINEER = "network engineer", "network engineer"
        UI_UX_DESIGNER = "ui/ux designer", "ui/ux designer"
        DATABASE_ADMINISTRATOR = "database administrator", "database administrator"

    class Seniority(models.TextChoices):
        JUNIOR = "junior", "junior"
        MIDDLE = "middle", "middle"
        SENIOR = "senior", "senior"

    first_name = models.CharField(max_length=80)
    last_name = models.CharField(max_length=80)
    phone_number = models.CharField(max_length=30, unique=True)
    email = models.EmailField(unique=True)
    city = models.CharField(max_length=120)
    job = models.CharField(
        max_length=40,
        choices=Job.choices,
        default=Job.BACKEND_DEVELOPER,
    )
    seniority = models.CharField(
        max_length=10,
        choices=Seniority.choices,
        default=Seniority.JUNIOR,
    )
    status = models.ForeignKey(ContactStatus, on_delete=models.PROTECT, related_name="contacts")
    created_at = models.DateTimeField(auto_now_add=True)
    search_document = models.TextField(blank=True, default="")
    embedding = VectorField(
        dimensions=getattr(settings, "RAG_EMBEDDING_DIMENSIONS", 1536),
        null=True,
        blank=True,
    )

    class Meta:
        ordering = ["last_name", "-created_at"]

    def __str__(self):
        return f"{self.first_name} {self.last_name}"

    def build_search_document(self) -> str:
        status_name = ""
        if self.status_id:
            status_name = (
                ContactStatus.objects.filter(pk=self.status_id)
                .values_list("name", flat=True)
                .first()
                or ""
            )
        parts = [
            (self.last_name or "").strip(),
            (self.first_name or "").strip(),
            (self.city or "").strip(),
            (self.job or "").strip(),
            (self.seniority or "").strip(),
            (self.email or "").strip(),
            (self.phone_number or "").strip(),
            status_name,
        ]
        return " | ".join(p for p in parts if p)

    def save(self, *args, **kwargs):
        self.search_document = self.build_search_document()
        super().save(*args, **kwargs)


class OpenAIUsageRecord(models.Model):

    class Operation(models.TextChoices):
        EMBEDDING = "embedding", "Embeddings"
        CHAT = "chat", "Chat completion"
        CHAT_STREAM = "chat_stream", "Chat completion (stream)"

    class EmbeddingKind(models.TextChoices):
        DOCUMENT = "document", "Document / contact indexing"
        QUERY = "query", "Query-time (RAG search)"
        UNKNOWN = "unknown", "Unknown embedding call"

    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    operation = models.CharField(max_length=32, choices=Operation.choices)
    model = models.CharField(max_length=80)
    prompt_tokens = models.PositiveIntegerField(default=0)
    completion_tokens = models.PositiveIntegerField(default=0)
    total_tokens = models.PositiveIntegerField(default=0)

    embedding_kind = models.CharField(
        max_length=20,
        choices=EmbeddingKind.choices,
        null=True,
        blank=True,
        help_text="Only for operation=embedding: ingestion vs query; empty for chat.",
    )
    est_tokens_embedding_input = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Tiktoken estimate of embedding input strings.",
    )

    est_tokens_system_persona = models.PositiveIntegerField(null=True, blank=True)
    est_tokens_system_rag_rules = models.PositiveIntegerField(null=True, blank=True)
    est_tokens_history = models.PositiveIntegerField(null=True, blank=True)
    est_tokens_rag_context = models.PositiveIntegerField(null=True, blank=True)
    est_tokens_user_envelope = models.PositiveIntegerField(null=True, blank=True)
    est_tokens_user_message = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.operation} {self.model} @ {self.created_at}"

    @property
    def estimated_chat_content_sum(self) -> int | None:
        if self.operation not in (
            OpenAIUsageRecord.Operation.CHAT,
            OpenAIUsageRecord.Operation.CHAT_STREAM,
        ):
            return None
        parts = [
            self.est_tokens_system_persona,
            self.est_tokens_system_rag_rules,
            self.est_tokens_history,
            self.est_tokens_rag_context,
            self.est_tokens_user_envelope,
            self.est_tokens_user_message,
        ]
        if all(p is None for p in parts):
            return None
        return sum(int(p or 0) for p in parts)

    @property
    def prompt_tokens_minus_estimated_chat_sum(self) -> int | None:
        """How much prompt_tokens (API) exceeds the sum of est parts (chat format overhead)."""
        s = self.estimated_chat_content_sum
        if s is None:
            return None
        return int(self.prompt_tokens) - int(s)
