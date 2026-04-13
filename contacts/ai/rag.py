from __future__ import annotations
import re
from dataclasses import dataclass
from typing import Literal

from django.conf import settings
from django.db import connection
from django.db.models import Case, IntegerField, Q, QuerySet, Value, When

from .rag_gate import filter_meaningful_keyword_terms
from .token_estimate import estimate_tokens_chat

IntentKind = Literal["list_all", "phone", "city", "keyword"]
AttributeKind = Literal["phone", "city", "status", "job", "seniority"]


_RU_TO_LAT = str.maketrans(
    {
        "а": "a",
        "б": "b",
        "в": "v",
        "г": "g",
        "д": "d",
        "е": "e",
        "ё": "e",
        "ж": "zh",
        "з": "z",
        "и": "i",
        "й": "y",
        "к": "k",
        "л": "l",
        "м": "m",
        "н": "n",
        "о": "o",
        "п": "p",
        "р": "r",
        "с": "s",
        "т": "t",
        "у": "u",
        "ф": "f",
        "х": "h",
        "ц": "ts",
        "ч": "ch",
        "ш": "sh",
        "щ": "sch",
        "ъ": "",
        "ы": "y",
        "ь": "",
        "э": "e",
        "ю": "yu",
        "я": "ya",
    }
)

_POLISH_FOLD = str.maketrans(
    {
        "ą": "a",
        "ć": "c",
        "ę": "e",
        "ł": "l",
        "ń": "n",
        "ó": "o",
        "ś": "s",
        "ź": "z",
        "ż": "z",
        "Ą": "a",
        "Ć": "c",
        "Ę": "e",
        "Ł": "l",
        "Ń": "n",
        "Ó": "o",
        "Ś": "s",
        "Ź": "z",
        "Ż": "z",
    }
)

# Ключ — нормализованное (lower + fold) имя; значения — варианты для icontains по полю city
_CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "warsaw": ("warsaw", "warszawa", "варшава"),
    "warszawa": ("warsaw", "warszawa", "варшава"),
    "варшава": ("warsaw", "warszawa", "варшава"),
    "krakow": ("krakow", "kraków", "краков"),
    "kraków": ("krakow", "kraków", "краков"),
    "краков": ("krakow", "kraków", "краков"),
    "wroclaw": ("wroclaw", "wrocław", "вроцлав"),
    "wrocław": ("wroclaw", "wrocław", "вроцлав"),
    "вроцлав": ("wroclaw", "wrocław", "вроцлав"),
    "gdansk": ("gdansk", "gdańsk", "гданьск"),
    "gdańsk": ("gdansk", "gdańsk", "гданьск"),
    "гданьск": ("gdansk", "gdańsk", "гданьск"),
    "lodz": ("lodz", "łódź", "лодзь"),
    "łódź": ("lodz", "łódź", "лодзь"),
    "лодзь": ("lodz", "łódź", "лодзь"),
    "poznan": ("poznan", "poznań", "познань"),
    "poznań": ("poznan", "poznań", "познань"),
    "познань": ("poznan", "poznań", "познань"),
    "lublin": ("lublin", "люблин"),
    "люблин": ("lublin", "люблин"),
    "bialystok": ("bialystok", "białystok", "белосток"),
    "białystok": ("bialystok", "białystok", "белосток"),
    "белосток": ("bialystok", "białystok", "белосток"),
    "szczecin": ("szczecin", "щецин"),
    "щецин": ("szczecin", "щецин"),
    "torun": ("torun", "toruń", "торунь"),
    "toruń": ("torun", "toruń", "торунь"),
    "торунь": ("torun", "toruń", "торунь"),
    "moscow": ("moscow", "moskva", "москва"),
    "москва": ("moscow", "moskva", "москва"),
    "saint petersburg": ("saint petersburg", "st petersburg", "спб", "петербург", "санкт-петербург"),
    "спб": ("saint petersburg", "спб", "петербург"),
}

_LIST_ALL_PATTERNS = tuple(
    re.compile(p, re.I)
    for p in (
        r"покажи\s+мне\s+всех",
        r"покажи\s+всех",
        r"покажи\s+все\s+контакты",
        r"все\s+контакты",
        r"список\s+контакт",
        r"всех\s+контакт",
        r"выведи\s+всех",
        r"list\s+all",
        r"show\s+all",
    )
)

_PHONE_RE = re.compile(r"\+?\d[\d\s\-().]{5,}\d")

_CITY_PATTERNS = [
    re.compile(r"кто\s+в\s+городе\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"в\s+городе\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"из\s+города\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"есть\s+ли\s+.+?\s+в\s+городе\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"пользовател[ья]\s+в\s+городе\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"контакт[аы]?\s+в\s+городе\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"^город\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"in\s+city\s+(.+?)(?:\?|$)", re.I),
    re.compile(r"contacts?\s+in\s+(.+?)(?:\?|$)", re.I),
]

_PAGE_RE = re.compile(r"(?:страниц[ауе]\s+|page\s+)(\d+)", re.I)
_FOLLOWUP_PRONOUN_RE = re.compile(
    r"\b(его|него|нему|ним|нём|нем|он|нее|неё|ней|её|ее|она)\b",
    re.I,
)
_PHONE_ATTR_RE = re.compile(r"\b(номер|телефон|тел|phone)\b", re.I)
_CITY_ATTR_RE = re.compile(r"\b(город|city|откуда)\b", re.I)
_STATUS_ATTR_RE = re.compile(r"\b(статус|status)\b", re.I)
_JOB_ATTR_RE = re.compile(r"\b(работа|профес|должност|кем\s+работ|job|occupation)\b", re.I)
_SENIORITY_ATTR_RE = re.compile(r"\b(seniority|уров|грейд|junior|middle|senior)\b", re.I)
_NAME_TOKEN_RE = re.compile(r"[A-Za-zА-Яа-яЁёĄąĆćĘęŁłŃńÓóŚśŹźŻż]{2,}")

_CITY_FRAGMENT_NORMALIZE: dict[str, str] = {
    "варшаве": "варшава",
    "варшаву": "варшава",
    "warszawie": "warszawa",
    "warszawę": "warszawa",
    "кракове": "краков",
    "кракову": "краков",
    "krakowie": "kraków",
    "вроцлаве": "вроцлав",
    "wrocławiu": "wrocław",
    "гданьске": "гданьск",
    "gdańsku": "gdańsk",
    "лодзи": "лодзь",
    "łodzi": "łódź",
    "познани": "познань",
    "poznaniu": "poznań",
    "люблине": "люблин",
    "белостоке": "белосток",
    "щецине": "щецин",
    "торуни": "торунь",
    "toruniu": "toruń",
    "москве": "москва",
    "москву": "москва",
    "петербурге": "петербург",
    "санкт-петербурге": "санкт-петербург",
}


@dataclass
class RAGIntent:
    kind: IntentKind
    city_terms: tuple[str, ...] | None = None
    phone_digits: str | None = None
    list_page: int = 1
    list_total: int | None = None


@dataclass
class DialogueState:
    active_contact_id: int | None = None
    active_contact_name: str | None = None


@dataclass
class EntityAwareRAGResult:
    rag_block: str | None
    dialogue_state: DialogueState
    clarification: str | None = None


def _fold_for_alias_key(s: str) -> str:
    t = s.lower().strip().translate(_POLISH_FOLD)
    t = re.sub(r"\s+", " ", t)
    return t


def translit_cyrillic_to_latin(text: str) -> str:
    return text.lower().translate(_RU_TO_LAT)


def preprocess_message(text: str) -> str:
    if not text:
        return ""
    t = text.lower().strip()
    t = re.sub(r"[^\w\s\d+а-яё]", " ", t, flags=re.UNICODE)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _digits_only(s: str) -> str:
    return re.sub(r"\D", "", s)


def _expand_city_terms(fragment: str) -> tuple[str, ...]:
    raw = preprocess_message(fragment)
    if not raw:
        return ()
    seen: set[str] = set()
    out: list[str] = []
    for piece in (raw, translit_cyrillic_to_latin(raw), raw.translate(_POLISH_FOLD)):
        piece = piece.strip()
        if len(piece) < 2:
            continue
        key = _fold_for_alias_key(piece)
        variants = _CITY_ALIASES.get(key)
        if variants:
            for v in variants:
                v = v.strip()
                if v and v not in seen:
                    seen.add(v)
                    out.append(v)
        if piece not in seen:
            seen.add(piece)
            out.append(piece)
    lat = translit_cyrillic_to_latin(raw)
    if lat and lat not in seen and len(lat) >= 2:
        seen.add(lat)
        out.append(lat)
    return tuple(out)


def _normalize_city_fragment(fragment: str) -> str:
    """Подставляет каноническое написание для алиасов (падежи RU/PL)."""
    key = preprocess_message((fragment or "").strip())
    if not key:
        return (fragment or "").strip()
    return _CITY_FRAGMENT_NORMALIZE.get(key, (fragment or "").strip())


def _parse_list_page(norm: str) -> int:
    m = _PAGE_RE.search(norm)
    if m:
        return max(1, int(m.group(1)))
    return 1


def _has_followup_pronoun(norm: str) -> bool:
    if not norm:
        return False
    if _FOLLOWUP_PRONOUN_RE.search(norm):
        return True
    return "у него" in norm or "у нее" in norm or "у неё" in norm


def detect_attribute_question(norm: str) -> AttributeKind | None:
    if _PHONE_ATTR_RE.search(norm):
        return "phone"
    if _STATUS_ATTR_RE.search(norm):
        return "status"
    if _CITY_ATTR_RE.search(norm):
        return "city"
    if _JOB_ATTR_RE.search(norm):
        return "job"
    if _SENIORITY_ATTR_RE.search(norm):
        return "seniority"
    return None


def _explicit_contact_from_message(base: QuerySet, message: str):
    text = (message or "").strip()
    if not text:
        return None
    tokens = _NAME_TOKEN_RE.findall(text)
    if len(tokens) < 2:
        return None
    for i in range(len(tokens) - 1):
        first = tokens[i]
        last = tokens[i + 1]
        qs = base.filter(first_name__iexact=first, last_name__iexact=last).distinct()
        if qs.count() == 1:
            return qs.first()
    return None


def detect_intent(norm: str, original: str) -> RAGIntent:
    if any(p.search(norm) for p in _LIST_ALL_PATTERNS):
        return RAGIntent(kind="list_all", list_page=_parse_list_page(norm))

    num_after_word = re.search(
        r"(?:номер|телефон|тел\.?)\s*(\+?\d[\d\s\-().]{5,})",
        original,
        re.I,
    )
    if num_after_word:
        d = _digits_only(num_after_word.group(1))
        if len(d) >= 9:
            return RAGIntent(kind="phone", phone_digits=d)

    phone_match = _PHONE_RE.search(original)
    if phone_match:
        digits = _digits_only(phone_match.group(0))
        if len(digits) >= 9:
            return RAGIntent(kind="phone", phone_digits=digits)

    for pat in _CITY_PATTERNS:
        m = pat.search(norm)
        if m:
            frag = m.group(1).strip()
            canon = _normalize_city_fragment(frag)
            terms = _expand_city_terms(canon) or _expand_city_terms(frag)
            if terms:
                return RAGIntent(kind="city", city_terms=terms)

    if _digits_only(original) and len(_digits_only(original)) >= 9 and not re.search(r"[a-zа-яё]{3,}", norm):
        return RAGIntent(kind="phone", phone_digits=_digits_only(original))

    return RAGIntent(kind="keyword")


def _keyword_terms(norm: str, original: str) -> list[str]:
    raw = (original or "").replace(",", " ")
    raw = re.sub(r"[^\w\s\d+а-яё]", " ", raw, flags=re.UNICODE)
    words = raw.split()
    seen: set[str] = set()
    terms: list[str] = []
    for w in words:
        t = w.strip().lower()
        if len(t) < 2:
            continue
        if t not in seen:
            seen.add(t)
            terms.append(t)
        if any("\u0400" <= c <= "\u04ff" for c in t):
            lat = translit_cyrillic_to_latin(t)
            if lat and len(lat) >= 2 and lat not in seen:
                seen.add(lat)
                terms.append(lat)
        key = _fold_for_alias_key(t)
        if key in _CITY_ALIASES:
            for v in _CITY_ALIASES[key]:
                vl = v.lower()
                if vl not in seen:
                    seen.add(vl)
                    terms.append(vl)
        if len(terms) >= 14:
            break
    return terms


def _build_city_constraint_q(terms: list[str]) -> Q | None:
    terms = list(terms)
    folded = {_fold_for_alias_key(x) for x in terms}
    if folded & {"warsaw", "warszawa", "варшава"}:
        for v in _CITY_ALIASES.get("warsaw", ()):
            if v not in terms:
                terms.append(v)
    q = Q()
    for t in terms:
        if len(t) >= 2:
            q |= Q(city__icontains=t)
    return q if q.children else None


def _qs_ordered_by_ids(base: QuerySet, ids: list[int], kw_limit: int) -> QuerySet:
    if not ids:
        return base.none()
    ids = ids[:kw_limit]
    order_expr = Case(
        *[When(pk=pk, then=Value(i)) for i, pk in enumerate(ids)],
        output_field=IntegerField(),
    )
    return base.filter(pk__in=ids).order_by(order_expr)


def _retrieve_unified_search(
    base: QuerySet,
    user_message: str,
    constraint_q: Q | None,
    keyword_terms: list[str],
) -> QuerySet:
    kw_limit = settings.RAG_MAX_CONTACTS
    msg = (user_message or "").strip()
    use_hybrid = (
        connection.vendor == "postgresql"
        and getattr(settings, "RAG_USE_HYBRID", True)
    )
    meaningful_kw = filter_meaningful_keyword_terms(keyword_terms)
    hybrid_eligible = constraint_q is not None or bool(meaningful_kw)

    hids: list[int] = []
    if use_hybrid and msg and hybrid_eligible:
        from .hybrid import hybrid_contact_ids

        hids = hybrid_contact_ids(msg)

    if constraint_q is not None:
        strict_list = list(
            base.filter(constraint_q)
            .distinct()
            .order_by("last_name", "first_name")
            .values_list("pk", flat=True)[: max(kw_limit * 3, 60)]
        )
        strict_set = set(strict_list)
        if not strict_set:
            return base.none()
        if not hids:
            return (
                base.filter(constraint_q)
                .distinct()
                .order_by("last_name", "first_name")[:kw_limit]
            )
        ordered: list[int] = []
        for pk in hids:
            if pk in strict_set and pk not in ordered:
                ordered.append(pk)
            if len(ordered) >= kw_limit:
                break
        for pk in strict_list:
            if len(ordered) >= kw_limit:
                break
            if pk not in ordered:
                ordered.append(pk)
        return _qs_ordered_by_ids(base, ordered, kw_limit)

    if not keyword_terms:
        return base.none()
    if hids:
        return _qs_ordered_by_ids(base, hids, kw_limit)
    q = Q()
    for term in keyword_terms:
        q |= (
            Q(first_name__icontains=term)
            | Q(last_name__icontains=term)
            | Q(phone_number__icontains=term)
            | Q(city__icontains=term)
            | Q(job__icontains=term)
            | Q(seniority__icontains=term)
        )
    return base.filter(q).distinct().order_by("last_name", "first_name")[:kw_limit]


def retrieve_contacts_queryset(user_message: str) -> tuple[QuerySet, RAGIntent]:
    from ..models import Contact

    base = Contact.objects.select_related("status")
    norm = preprocess_message(user_message)
    intent = detect_intent(norm, user_message or "")
    kw_limit = settings.RAG_MAX_CONTACTS
    page_size = settings.RAG_LIST_PAGE_SIZE

    if intent.kind == "list_all":
        intent.list_total = Contact.objects.count()
        return base.none(), intent

    if intent.kind == "phone" and intent.phone_digits:
        return (
            base.filter(phone_number__icontains=intent.phone_digits)
            .distinct()
            .order_by("last_name", "first_name")[:kw_limit],
            intent,
        )

    constraint_q: Q | None = None

    if intent.kind == "city" and intent.city_terms:
        constraint_q = _build_city_constraint_q(list(intent.city_terms))
        if constraint_q is None:
            return base.none(), intent

    if constraint_q is None:
        mono = norm.strip()
        if mono and " " not in mono:
            mono_src = _normalize_city_fragment(mono)
            key = _fold_for_alias_key(mono_src)
            if key not in _CITY_ALIASES:
                key = _fold_for_alias_key(mono)
            if key in _CITY_ALIASES:
                expanded = list(dict.fromkeys(_expand_city_terms(mono_src)))
                constraint_q = _build_city_constraint_q(expanded)

    terms = _keyword_terms(norm, user_message or "")
    meaningful = filter_meaningful_keyword_terms(terms)
    if constraint_q is None and not meaningful:
        return base.none(), intent

    qs = _retrieve_unified_search(
        base,
        user_message or "",
        constraint_q,
        meaningful if constraint_q is None else [],
    )
    return qs, intent


def _format_rag_block_from_rows(rows: list, intent: RAGIntent) -> str:
    page_size = settings.RAG_LIST_PAGE_SIZE
    if intent.kind == "list_all" and intent.list_total is not None:
        body = (
            f"В CRM всего контактов: {intent.list_total}.\n"
            f"Страница запроса «все контакты» в чате: {intent.list_page} "
            f"(по {page_size} на страницу в логике списка на сайте).\n"
            "Полный интерактивный список откройте на главной странице приложения (маршрут «/»); "
            "имена и телефоны в этот чат не выгружаются.\n"
            "Не придумывайте записи из памяти — предложите открыть список на сайте или уточнить поиск."
        )
        return _apply_rag_token_budget(body)

    if not rows:
        return _apply_rag_token_budget(
            "По этому запросу в базе не найдено подходящих контактов "
            "(или запрос слишком общий). Не придумывай данные."
        )

    lines = [f"Всего записей в фрагменте: {len(rows)}.", ""]
    for i, c in enumerate(rows, 1):
        lines.append(f"{i}. **{c.first_name} {c.last_name}**")
        lines.append(
            f"   тел.: {c.phone_number}, город: {c.city}, работа: {c.job}, seniority: {c.seniority}, статус: {c.status.name}"
        )
        lines.append("")
    return _apply_rag_token_budget("\n".join(lines).rstrip())


def resolve_entity_aware_rag(
    user_message: str,
    dialogue_state: DialogueState | None = None,
) -> EntityAwareRAGResult:
    from ..models import Contact

    state = dialogue_state or DialogueState()
    base = Contact.objects.select_related("status")
    norm = preprocess_message(user_message or "")
    attr = detect_attribute_question(norm)
    is_followup_attr = _has_followup_pronoun(norm) and attr is not None

    if is_followup_attr:
        if not state.active_contact_id:
            return EntityAwareRAGResult(
                rag_block=None,
                dialogue_state=DialogueState(),
                clarification=(
                    "Не вижу, о каком контакте речь. Укажите имя и фамилию "
                    "или номер телефона, и я продолжу."
                ),
            )
        contact = base.filter(pk=state.active_contact_id).first()
        if not contact:
            return EntityAwareRAGResult(
                rag_block=None,
                dialogue_state=DialogueState(),
                clarification=(
                    "Текущий контакт больше недоступен. Назовите имя и фамилию "
                    "или номер телефона, чтобы продолжить."
                ),
            )
        block = _format_rag_block_from_rows([contact], RAGIntent(kind="keyword"))
        return EntityAwareRAGResult(
            rag_block=block,
            dialogue_state=DialogueState(
                active_contact_id=contact.pk,
                active_contact_name=f"{contact.first_name} {contact.last_name}",
            ),
        )

    qs, intent = retrieve_contacts_queryset(user_message)
    rows = list(qs)
    explicit = _explicit_contact_from_message(base, user_message)
    if explicit is not None and intent.kind != "list_all":
        new_state = DialogueState(
            active_contact_id=explicit.pk,
            active_contact_name=f"{explicit.first_name} {explicit.last_name}",
        )
    elif len(rows) == 1 and intent.kind != "list_all":
        c = rows[0]
        new_state = DialogueState(
            active_contact_id=c.pk,
            active_contact_name=f"{c.first_name} {c.last_name}",
        )
    elif len(rows) > 1:
        # При нескольких кандидатах не фиксируем active_contact автоматически.
        new_state = DialogueState()
    else:
        new_state = state

    return EntityAwareRAGResult(
        rag_block=_format_rag_block_from_rows(rows, intent),
        dialogue_state=new_state,
    )


def _apply_rag_token_budget(text: str) -> str:
    budget = int(getattr(settings, "RAG_PROMPT_TOKEN_BUDGET", 0) or 0)
    t = (text or "").strip()
    if budget <= 0 or not t:
        return text or ""
    model = getattr(settings, "OPENAI_CHAT_MODEL", "gpt-4")
    note = "\n\n[Фрагмент сокращён: не все записи поместились в лимит токенов RAG.]"
    if estimate_tokens_chat(t, model) <= budget:
        return text
    lines = t.split("\n")
    while len(lines) > 2 and estimate_tokens_chat("\n".join(lines) + note, model) > budget:
        lines.pop()
    return "\n".join(lines).rstrip() + note


def format_rag_block(user_message: str) -> str:
    qs, intent = retrieve_contacts_queryset(user_message)
    rows = list(qs)
    return _format_rag_block_from_rows(rows, intent)


USER_RAG_ENVELOPE_PREFIX = (
    "Фрагмент базы контактов (только эти записи считаются достоверными):\n"
)
USER_RAG_ENVELOPE_SUFFIX = (
    "\n\n"
    "Если контактов несколько, верни строго нумерованный список 1., 2., 3. и т.д.\n"
    "Каждый контакт начинай с новой строки: первая строка — имя, вторая — тел./город/работа/seniority/статус.\n"
    "Между контактами оставляй пустую строку.\n\n"
    "Вопрос пользователя: "
)


def compose_user_payload_parts(
    user_message: str,
    *,
    rag_block: str | None = None,
) -> tuple[str, str, str, str]:
    block = rag_block if rag_block is not None else format_rag_block(user_message)
    u = user_message or ""
    return (USER_RAG_ENVELOPE_PREFIX, block, USER_RAG_ENVELOPE_SUFFIX, u)


def build_user_content_with_rag(user_message: str, *, rag_block: str | None = None) -> str:
    prefix, block, suffix, u = compose_user_payload_parts(user_message, rag_block=rag_block)
    return prefix + block + suffix + u


def build_user_content_without_rag(user_message: str) -> str:
    u = user_message or ""
    return (
        "Сообщение не похоже на поиск по контактам (короткое или общее).\n"
        "Фрагмент выгрузки из CRM в промпт не включён. Не выдумывайте записи; ответьте по смыслу кратко.\n\n"
        f"Вопрос пользователя: {u}"
    )
