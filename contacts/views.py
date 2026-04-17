import csv
import io
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError
from django.db.models import Avg, Count, IntegerField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from .forms import ContactForm, CsvImportForm
from .models import CANONICAL_STATUS_NAMES, Contact, ContactStatus, OpenAIUsageRecord
from .services import peek_cached_weather_for_city, weather_cache_has_entry
from .tasks import prefetch_weather_cities

JOB_SEQUENCE = [choice[0] for choice in Contact.Job.choices]
SENIORITY_SEQUENCE = [choice[0] for choice in Contact.Seniority.choices]
IMPORT_REQUIRED_HEADERS = [
    "first_name",
    "last_name",
    "phone_number",
    "email",
    "city",
    "job",
    "seniority",
    "status",
]


@login_required
def contact_list(request):
    search_query = (request.GET.get("q") or "").strip()
    sort_key = (request.GET.get("sort") or "last_name").strip()

    contacts_qs = Contact.objects.select_related("status").all()

    if search_query:
        contacts_qs = contacts_qs.filter(
            Q(first_name__icontains=search_query)
            | Q(last_name__icontains=search_query)
            | Q(email__icontains=search_query)
            | Q(phone_number__icontains=search_query)
            | Q(city__icontains=search_query)
            | Q(job__icontains=search_query)
            | Q(seniority__icontains=search_query)
        )

    if sort_key == "created_at":
        contacts_qs = contacts_qs.order_by("-created_at")
    else:
        contacts_qs = contacts_qs.order_by("last_name", "first_name")

    paginator = Paginator(contacts_qs, 25)
    page_number = request.GET.get("page")
    page_obj = paginator.get_page(page_number)

    page_contacts = page_obj.object_list
    city_names = list({c.city.strip() for c in page_contacts if c.city and c.city.strip()})
    missing_weather = [c for c in city_names if not weather_cache_has_entry(c)]
    if missing_weather:
        prefetch_weather_cities.delay(missing_weather)

    weather_by_city = {
        city: peek_cached_weather_for_city(city) for city in city_names
    }

    context = {
        "contacts": page_obj,
        "search_query": search_query,
        "sort_key": sort_key,
        "weather_by_city": weather_by_city,
        "page_obj": page_obj,
    }
    return render(request, "contacts/contact_list.html", context)


@login_required
@require_http_methods(["GET", "POST"])
def contact_create(request):
    if request.method == "POST":
        form = ContactForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, "Contact created.")
            return redirect("contacts:contact_list")
    else:
        form = ContactForm()
    return render(request, "contacts/contact_form.html", {"form": form, "title": "Add contact"})


@login_required
@require_http_methods(["GET", "POST"])
def contact_update(request, contact_id: int):
    contact = get_object_or_404(Contact, id=contact_id)
    if request.method == "POST":
        form = ContactForm(request.POST, instance=contact)
        if form.is_valid():
            form.save()
            messages.success(request, "Contact updated.")
            return redirect("contacts:contact_list")
    else:
        form = ContactForm(instance=contact)
    return render(request, "contacts/contact_form.html", {"form": form, "title": "Edit contact"})


@login_required
@require_http_methods(["POST"])
def contact_delete(request, contact_id: int):
    contact = get_object_or_404(Contact, id=contact_id)
    contact.delete()
    messages.success(request, "Contact deleted.")
    return redirect("contacts:contact_list")


@login_required
@require_http_methods(["GET", "POST"])
def import_contacts(request):
    if request.method == "POST":
        form = CsvImportForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = form.cleaned_data["file"]
            try:
                decoded_text = uploaded_file.read().decode("utf-8-sig")
            except UnicodeDecodeError:
                messages.error(
                    request,
                    "Import failed: CSV must be UTF-8 encoded.",
                )
                return render(request, "contacts/import_contacts.html", {"form": form})

            if not decoded_text.strip():
                messages.error(request, "Import failed: CSV is empty.")
                return render(request, "contacts/import_contacts.html", {"form": form})

            sample = decoded_text[:2048]
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;")
                delimiter = dialect.delimiter
            except csv.Error:
                delimiter = ","

            reader = csv.DictReader(io.StringIO(decoded_text), delimiter=delimiter)
            parsed_headers = [((h or "").replace("\ufeff", "").strip().lower()) for h in (reader.fieldnames or [])]
            if parsed_headers != IMPORT_REQUIRED_HEADERS:
                messages.error(
                    request,
                    "Import failed: invalid headers. Expected "
                    + ",".join(IMPORT_REQUIRED_HEADERS),
                )
                return render(request, "contacts/import_contacts.html", {"form": form})

            created_count = 0
            skipped_count = 0
            skip_reasons: dict[str, int] = {}

            canonical_status_by_name = {
                s.name.lower(): s
                for s in ContactStatus.objects.filter(name__in=CANONICAL_STATUS_NAMES)
            }
            for status_name in CANONICAL_STATUS_NAMES:
                if status_name not in canonical_status_by_name:
                    canonical_status_by_name[status_name], _ = ContactStatus.objects.get_or_create(
                        name=status_name
                    )

            def mark_skip(reason: str) -> None:
                nonlocal skipped_count
                skipped_count += 1
                skip_reasons[reason] = skip_reasons.get(reason, 0) + 1

            for row in reader:
                first_name = (row.get("first_name") or "").strip()
                last_name = (row.get("last_name") or "").strip()
                phone_number = (row.get("phone_number") or "").strip()
                email = (row.get("email") or "").strip()
                city = (row.get("city") or "").strip()
                status_name = (row.get("status") or "").strip().lower()
                job_name = (row.get("job") or "").strip().lower()
                seniority_name = (row.get("seniority") or "").strip().lower()

                if not (
                    first_name
                    and last_name
                    and phone_number
                    and email
                    and city
                    and job_name
                    and seniority_name
                    and status_name
                ):
                    mark_skip("missing_required_fields")
                    continue

                if job_name not in JOB_SEQUENCE:
                    mark_skip(f"invalid_job:{job_name}")
                    continue

                if seniority_name not in SENIORITY_SEQUENCE:
                    mark_skip(f"invalid_seniority:{seniority_name}")
                    continue

                status = canonical_status_by_name.get(status_name)
                if status is None:
                    mark_skip(f"invalid_status:{status_name}")
                    continue

                try:
                    Contact.objects.create(
                        first_name=first_name,
                        last_name=last_name,
                        phone_number=phone_number,
                        email=email,
                        city=city,
                        job=job_name,
                        seniority=seniority_name,
                        status=status,
                    )
                    created_count += 1
                except IntegrityError:
                    mark_skip("duplicate_email_or_phone")

            summary = ", ".join(
                f"{reason}={count}" for reason, count in sorted(skip_reasons.items())
            ) or "none"
            messages.success(
                request,
                f"Import finished. Created: {created_count}, Skipped: {skipped_count}. Reasons: {summary}.",
            )
            return redirect("contacts:contact_list")
    else:
        form = CsvImportForm()

    return render(request, "contacts/import_contacts.html", {"form": form})


def _usage_aggregate(queryset):
    return queryset.aggregate(
        prompt_tokens=Coalesce(Sum("prompt_tokens"), Value(0), output_field=IntegerField()),
        completion_tokens=Coalesce(Sum("completion_tokens"), Value(0), output_field=IntegerField()),
        total_tokens=Coalesce(Sum("total_tokens"), Value(0), output_field=IntegerField()),
        requests=Count("id"),
    )


def _chat_ops_q() -> Q:
    return Q(
        operation__in=[
            OpenAIUsageRecord.Operation.CHAT,
            OpenAIUsageRecord.Operation.CHAT_STREAM,
        ]
    )


def _est_chat_aggregate(queryset):
    q = queryset.filter(_chat_ops_q())
    return q.aggregate(
        est_system_persona=Coalesce(
            Sum("est_tokens_system_persona"), Value(0), output_field=IntegerField()
        ),
        est_system_rag_rules=Coalesce(
            Sum("est_tokens_system_rag_rules"), Value(0), output_field=IntegerField()
        ),
        est_history=Coalesce(Sum("est_tokens_history"), Value(0), output_field=IntegerField()),
        est_rag=Coalesce(Sum("est_tokens_rag_context"), Value(0), output_field=IntegerField()),
        est_envelope=Coalesce(
            Sum("est_tokens_user_envelope"), Value(0), output_field=IntegerField()
        ),
        est_user_msg=Coalesce(
            Sum("est_tokens_user_message"), Value(0), output_field=IntegerField()
        ),
    )


def _est_chat_last_request(base_qs):
    empty = {
        "est_system_persona": 0,
        "est_system_rag_rules": 0,
        "est_history": 0,
        "est_rag": 0,
        "est_envelope": 0,
        "est_user_msg": 0,
    }
    rec = (
        base_qs.filter(_chat_ops_q())
        .order_by("-created_at", "-id")
        .first()
    )
    if rec is None:
        return empty, None

    def nz(v):
        return int(v) if v is not None else 0

    return (
        {
            "est_system_persona": nz(rec.est_tokens_system_persona),
            "est_system_rag_rules": nz(rec.est_tokens_system_rag_rules),
            "est_history": nz(rec.est_tokens_history),
            "est_rag": nz(rec.est_tokens_rag_context),
            "est_envelope": nz(rec.est_tokens_user_envelope),
            "est_user_msg": nz(rec.est_tokens_user_message),
        },
        rec.created_at,
    )


@login_required
@require_http_methods(["GET"])
def openai_statistics(request):
    base = OpenAIUsageRecord.objects.all()
    today = timezone.now().date()
    today_qs = base.filter(created_at__date=today)

    overall = _usage_aggregate(base)
    today_stats = _usage_aggregate(today_qs)

    by_model_all = (
        base.values("model")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            requests=Count("id"),
        )
        .order_by("-total_tokens")
    )
    by_model_today = (
        today_qs.values("model")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            requests=Count("id"),
        )
        .order_by("-total_tokens")
    )

    by_operation_all = (
        base.values("operation")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            requests=Count("id"),
        )
        .order_by("-total_tokens")
    )
    by_operation_today = (
        today_qs.values("operation")
        .annotate(
            prompt_tokens=Sum("prompt_tokens"),
            completion_tokens=Sum("completion_tokens"),
            total_tokens=Sum("total_tokens"),
            requests=Count("id"),
        )
        .order_by("-total_tokens")
    )

    emb_qs = base.filter(operation=OpenAIUsageRecord.Operation.EMBEDDING)
    embedding_by_kind_all = (
        emb_qs.exclude(embedding_kind__isnull=True)
        .values("embedding_kind")
        .annotate(
            requests=Count("id"),
            prompt_tokens=Sum("prompt_tokens"),
            est_input=Coalesce(
                Sum("est_tokens_embedding_input"), Value(0), output_field=IntegerField()
            ),
        )
        .order_by("-prompt_tokens")
    )
    embedding_by_kind_today = (
        today_qs.filter(operation=OpenAIUsageRecord.Operation.EMBEDDING)
        .exclude(embedding_kind__isnull=True)
        .values("embedding_kind")
        .annotate(
            requests=Count("id"),
            prompt_tokens=Sum("prompt_tokens"),
            est_input=Coalesce(
                Sum("est_tokens_embedding_input"), Value(0), output_field=IntegerField()
            ),
        )
        .order_by("-prompt_tokens")
    )

    est_chat_overall = _est_chat_aggregate(base)
    est_chat_last, est_chat_last_at = _est_chat_last_request(base)

    chat_qs = base.filter(_chat_ops_q())
    avg_chat = chat_qs.aggregate(
        avg_prompt=Avg("prompt_tokens"),
        avg_completion=Avg("completion_tokens"),
        avg_total=Avg("total_tokens"),
    )
    avg_emb = emb_qs.aggregate(
        avg_prompt=Avg("prompt_tokens"),
        avg_completion=Avg("completion_tokens"),
        avg_total=Avg("total_tokens"),
    )
    avg_all = base.aggregate(
        avg_prompt=Avg("prompt_tokens"),
        avg_completion=Avg("completion_tokens"),
        avg_total=Avg("total_tokens"),
    )

    top_expensive = list(base.order_by("-total_tokens")[:25])
    recent = list(base[:50])

    context = {
        "overall": overall,
        "today_stats": today_stats,
        "today_date": today,
        "by_model_all": list(by_model_all),
        "by_model_today": list(by_model_today),
        "by_operation_all": list(by_operation_all),
        "by_operation_today": list(by_operation_today),
        "embedding_by_kind_all": list(embedding_by_kind_all),
        "embedding_by_kind_today": list(embedding_by_kind_today),
        "est_chat_overall": est_chat_overall,
        "est_chat_last": est_chat_last,
        "est_chat_last_at": est_chat_last_at,
        "avg_all": avg_all,
        "avg_chat": avg_chat,
        "avg_emb": avg_emb,
        "top_expensive": top_expensive,
        "recent": recent,
    }
    return render(request, "contacts/openai_statistics.html", context)