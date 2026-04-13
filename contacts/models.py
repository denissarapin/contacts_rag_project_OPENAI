from django.conf import settings
from django.db import models
from pgvector.django import VectorField


class ContactStatus(models.Model):
    name = models.CharField(max_length=50, unique=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Contact(models.Model):
    class Job(models.TextChoices):
        PROGRAMISTA = "programista", "programista"
        LEKARZ = "lekarz", "lekarz"
        PIELEGNIARKA = "pielęgniarka", "pielęgniarka"
        NAUCZYCIEL = "nauczyciel", "nauczyciel"
        KUCHARZ = "kucharz", "kucharz"
        KIEROWCA = "kierowca", "kierowca"
        SPRZEDAWCA = "sprzedawca", "sprzedawca"
        MECHANIK = "mechanik", "mechanik"
        ELEKTRYK = "elektryk", "elektryk"
        HYDRAULIK = "hydraulik", "hydraulik"
        BUDOWLANIEC = "budowlaniec", "budowlaniec"
        INZYNIER = "inżynier", "inżynier"
        KSIEGOWY = "księgowy", "księgowy"
        PRAWNIK = "prawnik", "prawnik"
        POLICJANT = "policjant", "policjant"
        STRAZAK = "strażak", "strażak"
        FRYZJER = "fryzjer", "fryzjer"
        KELNER = "kelner", "kelner"
        MAGAZYNIER = "magazynier", "magazynier"
        PRACOWNIK_BIUROWY = "pracownik biurowy", "pracownik biurowy"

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
        default=Job.PROGRAMISTA,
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
        help_text="Только для operation=embedding: ingestion vs query; для чата — пусто.",
    )
    est_tokens_embedding_input = models.PositiveIntegerField(
        null=True,
        blank=True,
        help_text="Оценка tiktoken по входным строкам эмбеддинга (estimated).",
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
        """Насколько prompt_tokens API больше суммы est частей (overhead формата чата)."""
        s = self.estimated_chat_content_sum
        if s is None:
            return None
        return int(self.prompt_tokens) - int(s)
