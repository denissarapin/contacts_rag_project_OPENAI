from django.contrib import admin
from .models import Contact, ContactStatus, OpenAIUsageRecord

@admin.register(ContactStatus)
class ContactStatusAdmin(admin.ModelAdmin):
    list_display = ["name"]

@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = [
        "first_name",
        "last_name",
        "phone_number",
        "email",
        "city",
        "job",
        "seniority",
        "status",
        "created_at",
    ]
    search_fields = ["first_name", "last_name", "email", "phone_number", "city", "job", "seniority"]
    list_filter = ["status", "city", "job", "seniority"]


@admin.register(OpenAIUsageRecord)
class OpenAIUsageRecordAdmin(admin.ModelAdmin):
    list_display = [
        "created_at",
        "operation",
        "model",
        "embedding_kind",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "est_tokens_embedding_input",
    ]
    list_filter = ["operation", "model", "embedding_kind"]
    ordering = ["-created_at"]
    readonly_fields = [
        "created_at",
        "operation",
        "model",
        "embedding_kind",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "est_tokens_embedding_input",
        "est_tokens_system_persona",
        "est_tokens_system_rag_rules",
        "est_tokens_history",
        "est_tokens_rag_context",
        "est_tokens_user_envelope",
        "est_tokens_user_message",
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
