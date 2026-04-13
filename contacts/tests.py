import json
from unittest.mock import patch

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import AnonymousUser
from django.contrib.sessions.middleware import SessionMiddleware
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import HttpResponse
from django.test import Client, RequestFactory, SimpleTestCase, TestCase, override_settings
from rest_framework.test import APITestCase, force_authenticate
from .models import Contact, ContactStatus, OpenAIUsageRecord
from .serializers import ContactSerializer


@override_settings(RAG_INDEX_EMBEDDINGS=False)
class ContactModelTest(TestCase):
    def setUp(self):
        self.status, _ = ContactStatus.objects.get_or_create(name="new")

    def test_contact_creation(self):
        contact = Contact.objects.create(
            first_name="John",
            last_name="Doe",
            phone_number="+48123456789",
            email="john.doe@example.com",
            city="Warsaw",
            status=self.status
        )
        
        self.assertEqual(contact.first_name, "John")
        self.assertEqual(contact.last_name, "Doe")
        self.assertEqual(contact.phone_number, "+48123456789")
        self.assertEqual(contact.email, "john.doe@example.com")
        self.assertEqual(contact.city, "Warsaw")
        self.assertEqual(contact.status, self.status)
        self.assertIsNotNone(contact.created_at)

    def test_contact_str_representation(self):
        contact = Contact.objects.create(
            first_name="Jane",
            last_name="Smith",
            phone_number="+48987654321",
            email="jane.smith@example.com",
            city="Krakow",
            status=self.status
        )
        
        self.assertEqual(str(contact), "Jane Smith")

    def test_contact_phone_number_unique(self):
        Contact.objects.create(
            first_name="John",
            last_name="Doe",
            phone_number="+48123456789",
            email="john.doe@example.com",
            city="Warsaw",
            status=self.status
        )
        with self.assertRaises(Exception):
            Contact.objects.create(
                first_name="Jane",
                last_name="Doe",
                phone_number="+48123456789",
                email="jane.doe@example.com",
                city="Warsaw",
                status=self.status
            )


@override_settings(RAG_INDEX_EMBEDDINGS=False)
class ContactSerializerTest(APITestCase):
    def setUp(self):
        self.status, _ = ContactStatus.objects.get_or_create(name="new")

    def test_serializer_requires_phone_and_email_on_create(self):
        serializer = ContactSerializer(data={
            "first_name": "John",
            "last_name": "Doe",
            "city": "Warsaw",
            "status": "new"
        })
        
        self.assertFalse(serializer.is_valid())
        self.assertIn("phone_number", serializer.errors)
        self.assertIn("email", serializer.errors)

    def test_serializer_allows_phone_and_email_optional_on_update(self):
        contact = Contact.objects.create(
            first_name="John",
            last_name="Doe",
            phone_number="+48123456789",
            email="john.doe@example.com",
            city="Warsaw",
            status=self.status
        )
        
        serializer = ContactSerializer(
            instance=contact,
            data={
                "first_name": "Jane",
                "last_name": "Smith",
                "city": "Krakow",
                "status": "new"
            },
            partial=True
        )
        
        self.assertTrue(serializer.is_valid(), serializer.errors)

    def test_serializer_validates_successfully_with_all_fields(self):
        serializer = ContactSerializer(data={
            "first_name": "John",
            "last_name": "Doe",
            "phone_number": "+48123456789",
            "email": "john.doe@example.com",
            "city": "Warsaw",
            "status": "new"
        })
        
        self.assertTrue(serializer.is_valid(), serializer.errors)
        contact = serializer.save()
        self.assertEqual(contact.first_name, "John")
        self.assertEqual(contact.email, "john.doe@example.com")


@override_settings(RAG_INDEX_EMBEDDINGS=False)
class CsvImportTest(TestCase):

    def setUp(self):
        self.default_status, _ = ContactStatus.objects.get_or_create(name="new")
        User = get_user_model()
        self.user = User.objects.create_user(
            username="csv-user",
            password="csv-pass-123",
        )

    def _auth_client(self):
        client = Client()
        client.force_login(self.user)
        return client

    def test_csv_import_creates_contacts(self):
        from django.test import Client
        csv_content = "first_name,last_name,phone_number,email,city,status\n"
        csv_content += "John,Doe,+48123456789,john.doe@example.com,Warsaw,new\n"
        
        csv_file = SimpleUploadedFile(
            "test.csv",
            csv_content.encode('utf-8'),
            content_type="text/csv"
        )
        
        client = self._auth_client()
        response = client.post('/import/', {'file': csv_file})
        self.assertEqual(Contact.objects.count(), 1)
        contact = Contact.objects.first()
        self.assertEqual(contact.first_name, "John")
        self.assertEqual(contact.last_name, "Doe")
        self.assertEqual(contact.status.name, "new")

    def test_csv_import_normalizes_polish_status_to_english(self):
        from django.test import Client
        from .views import STATUS_NAME_MAPPING
        csv_content = "first_name,last_name,phone_number,email,city,status\n"
        csv_content += "Jan,Kowalski,+48111111111,jan.kowalski@example.com,Warsaw,nowy\n"
        
        csv_file = SimpleUploadedFile(
            "test.csv",
            csv_content.encode('utf-8'),
            content_type="text/csv"
        )
        
        client = self._auth_client()
        response = client.post('/import/', {'file': csv_file})
        contact = Contact.objects.first()
        self.assertEqual(contact.status.name, "new")
        polish_status = ContactStatus.objects.filter(name="nowy").first()
        self.assertIsNone(polish_status, "Polish status 'nowy' should not be created")

    def test_csv_import_skips_incomplete_rows(self):
        from django.test import Client
        csv_content = "first_name,last_name,phone_number,email,city,status\n"
        csv_content += "John,Doe,+48123456789,john.doe@example.com,Warsaw,new\n"
        csv_content += "Jane,,+48987654321,jane@example.com,Warsaw,new\n"
        
        csv_file = SimpleUploadedFile(
            "test.csv",
            csv_content.encode('utf-8'),
            content_type="text/csv"
        )
        
        client = self._auth_client()
        response = client.post('/import/', {'file': csv_file})
        self.assertEqual(Contact.objects.count(), 1)
        contact = Contact.objects.first()
        self.assertEqual(contact.first_name, "John")


class RagCityNormalizeTest(SimpleTestCase):
    def test_city_intent_locative_warsaw_expands(self):
        from contacts.ai.rag import detect_intent, preprocess_message

        orig = "кто в городе варшаве?"
        intent = detect_intent(preprocess_message(orig), orig)
        self.assertEqual(intent.kind, "city")
        self.assertIsNotNone(intent.city_terms)
        flat = " ".join(intent.city_terms).lower()
        self.assertIn("warszawa", flat)


class RagUserPayloadComposeTest(TestCase):
    """Сборка user-сообщения для чата: одна выборка RAG, согласованные части."""

    @override_settings(RAG_INDEX_EMBEDDINGS=False)
    def test_compose_parts_concat_equals_build_user_content(self):
        from contacts.ai.rag import build_user_content_with_rag, compose_user_payload_parts

        status, _ = ContactStatus.objects.get_or_create(name="new")
        Contact.objects.create(
            first_name="A",
            last_name="B",
            phone_number="+48112233445",
            email="ab@example.com",
            city="Warszawa",
            status=status,
        )
        msg = "кто в варшаве?"
        p, b, s, u = compose_user_payload_parts(msg)
        self.assertEqual(p + b + s + u, build_user_content_with_rag(msg))
        self.assertEqual(u, msg)


@override_settings(RAG_USE_HYBRID=False, RAG_INDEX_EMBEDDINGS=False)
class RagUnifiedRetrieveTest(TestCase):
    def setUp(self):
        self.status, _ = ContactStatus.objects.get_or_create(name="new")

    def test_locative_city_query_finds_warszawa(self):
        from contacts.ai.rag import retrieve_contacts_queryset

        Contact.objects.create(
            first_name="Z",
            last_name="Test",
            phone_number="+48119998877",
            email="z.test.unified@example.com",
            city="Warszawa",
            status=self.status,
        )
        qs, intent = retrieve_contacts_queryset("кто в городе варшаве?")
        self.assertEqual(intent.kind, "city")
        self.assertEqual(qs.count(), 1)
        self.assertEqual(qs.first().city, "Warszawa")


class RagGateSkipRagTest(SimpleTestCase):
    def test_skip_small_talk(self):
        from contacts.ai.rag_gate import should_skip_rag_entirely

        self.assertTrue(should_skip_rag_entirely("привет"))
        self.assertTrue(should_skip_rag_entirely("привет спасибо"))
        self.assertTrue(should_skip_rag_entirely(""))  # пустое сообщение — RAG не нужен

    def test_do_not_skip_when_name_like_token(self):
        from contacts.ai.rag_gate import should_skip_rag_entirely

        self.assertFalse(should_skip_rag_entirely("найди ivan"))
        self.assertFalse(should_skip_rag_entirely("48123456789"))

    def test_long_message_never_skipped_by_length_gate(self):
        from contacts.ai.rag_gate import should_skip_rag_entirely

        long_msg = "привет " * 40
        self.assertFalse(should_skip_rag_entirely(long_msg))


@override_settings(RAG_USE_HYBRID=False, RAG_INDEX_EMBEDDINGS=False)
class RagRetrieveEdgeCasesTest(TestCase):
    def setUp(self):
        self.status, _ = ContactStatus.objects.get_or_create(name="new")

    def test_list_all_empty_queryset_with_total(self):
        from contacts.ai.rag import retrieve_contacts_queryset

        Contact.objects.create(
            first_name="X",
            last_name="Y",
            phone_number="+48112233440",
            email="xy@example.com",
            city="Warszawa",
            status=self.status,
        )
        qs, intent = retrieve_contacts_queryset("покажи всех")
        self.assertEqual(intent.kind, "list_all")
        self.assertGreaterEqual(intent.list_total or 0, 1)
        self.assertEqual(qs.count(), 0)

    def test_stopword_only_keyword_returns_empty(self):
        from contacts.ai.rag import retrieve_contacts_queryset

        Contact.objects.create(
            first_name="Z",
            last_name="Test",
            phone_number="+48119998870",
            email="z.onlystop@example.com",
            city="Warszawa",
            status=self.status,
        )
        qs, intent = retrieve_contacts_queryset("привет спасибо как дела")
        self.assertEqual(intent.kind, "keyword")
        self.assertEqual(qs.count(), 0)


@override_settings(RAG_USE_HYBRID=False, RAG_INDEX_EMBEDDINGS=False)
class EntityAwareDialogueStateTest(TestCase):
    def setUp(self):
        self.status_new, _ = ContactStatus.objects.get_or_create(name="new")
        self.status_lost, _ = ContactStatus.objects.get_or_create(name="lost")

    def test_unique_lookup_sets_active_contact(self):
        from contacts.ai.rag import DialogueState, resolve_entity_aware_rag

        jan = Contact.objects.create(
            first_name="Jan",
            last_name="Dudek",
            phone_number="+48110000001",
            email="jan.dudek@example.com",
            city="Częstochowa",
            status=self.status_new,
        )
        out = resolve_entity_aware_rag("в каком городе живет Jan Dudek", DialogueState())
        self.assertEqual(out.dialogue_state.active_contact_id, jan.pk)
        self.assertIn("Jan Dudek", out.rag_block or "")

    def test_followup_pronoun_without_active_contact_requires_clarification(self):
        from contacts.ai.rag import DialogueState, resolve_entity_aware_rag

        out = resolve_entity_aware_rag("какой у него статус?", DialogueState())
        self.assertIsNotNone(out.clarification)
        self.assertIsNone(out.rag_block)
        self.assertIsNone(out.dialogue_state.active_contact_id)

    def test_followup_pronoun_uses_active_contact_only(self):
        from contacts.ai.rag import DialogueState, resolve_entity_aware_rag

        jan = Contact.objects.create(
            first_name="Jan",
            last_name="Dudek",
            phone_number="+48110000002",
            email="jan2.dudek@example.com",
            city="Częstochowa",
            status=self.status_new,
        )
        Contact.objects.create(
            first_name="Jan",
            last_name="Krawczyk",
            phone_number="+48110000003",
            email="jan.krawczyk@example.com",
            city="Świdwin",
            status=self.status_lost,
        )
        out = resolve_entity_aware_rag(
            "какой у него статус?",
            DialogueState(active_contact_id=jan.pk, active_contact_name="Jan Dudek"),
        )
        self.assertIsNone(out.clarification)
        body = out.rag_block or ""
        self.assertIn("Jan Dudek", body)
        self.assertNotIn("Jan Krawczyk", body)

    def test_ambiguous_lookup_does_not_set_active_contact(self):
        from contacts.ai.rag import DialogueState, resolve_entity_aware_rag

        Contact.objects.create(
            first_name="Jan",
            last_name="Dudek",
            phone_number="+48110000004",
            email="jan4.dudek@example.com",
            city="Częstochowa",
            status=self.status_new,
        )
        Contact.objects.create(
            first_name="Jan",
            last_name="Krawczyk",
            phone_number="+48110000005",
            email="jan5.krawczyk@example.com",
            city="Świdwin",
            status=self.status_lost,
        )
        out = resolve_entity_aware_rag("найди Jan", DialogueState())
        self.assertIsNone(out.dialogue_state.active_contact_id)

    def test_explicit_full_name_keeps_correct_active_contact(self):
        from contacts.ai.rag import DialogueState, resolve_entity_aware_rag

        jan_dudek = Contact.objects.create(
            first_name="Jan",
            last_name="Dudek",
            phone_number="+48110000006",
            email="jan6.dudek@example.com",
            city="Częstochowa",
            status=self.status_new,
        )
        Contact.objects.create(
            first_name="Jan",
            last_name="Krawczyk",
            phone_number="+48110000007",
            email="jan7.krawczyk@example.com",
            city="Świdwin",
            status=self.status_lost,
        )
        out = resolve_entity_aware_rag("в каком городе живет Jan Dudek?", DialogueState())
        self.assertEqual(out.dialogue_state.active_contact_id, jan_dudek.pk)
        follow = resolve_entity_aware_rag(
            "какой у него статус?",
            out.dialogue_state,
        )
        body = follow.rag_block or ""
        self.assertIn("Jan Dudek", body)
        self.assertNotIn("Jan Krawczyk", body)


def _request_with_session(method, path, *, user=None, **session_keys):
    """Один запрос с заполненной сессией (обход особенностей cookie в Client)."""
    rf = RequestFactory()
    if method == "get":
        request = rf.get(path)
    else:
        request = rf.post(path, data="{}", content_type="application/json")
    middleware = SessionMiddleware(lambda req: HttpResponse())
    middleware.process_request(request)
    request.user = user or AnonymousUser()
    if user is not None:
        force_authenticate(request, user=user)
    request.session.save()
    for k, v in session_keys.items():
        request.session[k] = v
    request.session.save()
    return request


class ChatHistoryApiTest(TestCase):
    """Восстановление истории из Redis и сброс через «новый чат»."""
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(
            username="chat-user",
            password="chat-pass-123",
        )

    def test_history_empty_when_no_chat_id(self):
        from contacts.ai.api import ChatHistoryView

        req = _request_with_session("get", "/api/chat/history/", user=self.user)
        resp = ChatHistoryView.as_view()(req)
        resp.render()
        self.assertEqual(resp.status_code, 200)
        data = json.loads(resp.content.decode())
        self.assertEqual(data["messages"], [])

    def test_history_returns_stored_messages(self):
        from contacts.ai.api import ChatHistoryView
        from contacts.ai.chat_service import _get_redis

        cid = "test-session-chat-xyz"
        key = f"{settings.CHAT_REDIS_KEY_PREFIX}{cid}"
        payload = [
            {"role": "user", "content": "ping"},
            {"role": "assistant", "content": "pong"},
        ]
        _get_redis().setex(key, 3600, json.dumps(payload, ensure_ascii=False))
        try:
            req = _request_with_session(
                "get",
                "/api/chat/history/",
                user=self.user,
                chat_id=cid,
            )
            resp = ChatHistoryView.as_view()(req)
            resp.render()
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.content.decode())
            self.assertEqual(data["messages"], payload)
        finally:
            _get_redis().delete(key)

    def test_new_chat_post_deletes_old_redis_and_clears_history(self):
        from contacts.ai.api import ChatHistoryView, ChatNewSessionView
        from contacts.ai.chat_service import _get_redis

        old = "test-old-chat-id"
        key = f"{settings.CHAT_REDIS_KEY_PREFIX}{old}"
        _get_redis().setex(key, 3600, json.dumps([{"role": "user", "content": "x"}], ensure_ascii=False))
        new_id = None
        try:
            req = _request_with_session(
                "post",
                "/api/chat/new/",
                user=self.user,
                chat_id=old,
            )
            resp = ChatNewSessionView.as_view()(req)
            resp.render()
            self.assertEqual(resp.status_code, 200)
            data = json.loads(resp.content.decode())
            new_id = data["chat_id"]
            self.assertNotEqual(new_id, old)
            self.assertFalse(_get_redis().exists(key))
            req2 = _request_with_session(
                "get",
                "/api/chat/history/",
                user=self.user,
                chat_id=new_id,
            )
            resp2 = ChatHistoryView.as_view()(req2)
            resp2.render()
            self.assertEqual(json.loads(resp2.content.decode())["messages"], [])
        finally:
            if new_id:
                _get_redis().delete(f"{settings.CHAT_REDIS_KEY_PREFIX}{new_id}")


class RollingSummaryChatTest(SimpleTestCase):
    @override_settings(
        CHAT_ROLLING_SUMMARY_ENABLED=True,
        CHAT_ROLLING_SUMMARY_TRIGGER_MESSAGES=6,
        CHAT_ROLLING_SUMMARY_KEEP_MESSAGES=4,
    )
    def test_apply_compresses_oldest_messages(self):
        from contacts.ai import chat_service as cs
        from contacts.ai.prompts import CHAT_HISTORY_SUMMARY_MARKER

        msgs = []
        for i in range(4):
            msgs.append({"role": "user", "content": f"u{i}"})
            msgs.append({"role": "assistant", "content": f"a{i}"})
        with patch.object(cs, "_summarize_transcript", return_value="Кратко: всё важное."):
            out = cs._apply_rolling_summary(msgs)
        self.assertEqual(len(out), 6)
        self.assertIn(CHAT_HISTORY_SUMMARY_MARKER, out[0]["content"])
        self.assertIn("Кратко", out[0]["content"])
        self.assertEqual(out[1].get("role"), "assistant")
        self.assertEqual(out[-4]["content"], "u2")
        self.assertEqual(out[-3]["content"], "a2")
        self.assertEqual(out[-2]["content"], "u3")
        self.assertEqual(out[-1]["content"], "a3")

    @override_settings(
        CHAT_ROLLING_SUMMARY_ENABLED=True,
        CHAT_ROLLING_SUMMARY_TRIGGER_MESSAGES=20,
        CHAT_ROLLING_SUMMARY_KEEP_MESSAGES=4,
    )
    def test_below_trigger_returns_same_list(self):
        from contacts.ai import chat_service as cs

        msgs = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}]
        self.assertEqual(cs._apply_rolling_summary(msgs), msgs)

    @override_settings(CHAT_ROLLING_SUMMARY_ENABLED=False)
    def test_disabled_returns_same_list(self):
        from contacts.ai import chat_service as cs

        msgs = [{"role": "user", "content": f"u{i}"} for i in range(10)]
        self.assertEqual(cs._apply_rolling_summary(msgs), msgs)


class EstChatLastRequestTest(TestCase):
    """Правая колонка /statistics/: последний chat, не сумма за день."""

    def test_empty_returns_zeros(self):
        from contacts.views import _est_chat_last_request

        d, at = _est_chat_last_request(OpenAIUsageRecord.objects.all())
        self.assertIsNone(at)
        self.assertEqual(d["est_history"], 0)

    def test_picks_latest_chat_by_created_at(self):
        from contacts.views import _est_chat_last_request

        OpenAIUsageRecord.objects.create(
            operation=OpenAIUsageRecord.Operation.CHAT,
            model="gpt-4",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            est_tokens_history=999,
            est_tokens_rag_context=1,
        )
        OpenAIUsageRecord.objects.create(
            operation=OpenAIUsageRecord.Operation.CHAT,
            model="gpt-4",
            prompt_tokens=1,
            completion_tokens=1,
            total_tokens=2,
            est_tokens_history=3,
            est_tokens_rag_context=2,
        )
        d, at = _est_chat_last_request(OpenAIUsageRecord.objects.all())
        self.assertEqual(d["est_history"], 3)
        self.assertEqual(d["est_rag"], 2)
        self.assertIsNotNone(at)


class RagFormatListAllTest(TestCase):
    def setUp(self):
        self.status, _ = ContactStatus.objects.get_or_create(name="new")

    def test_list_all_block_no_per_contact_dump(self):
        from contacts.ai.rag import format_rag_block

        Contact.objects.create(
            first_name="Secret",
            last_name="User",
            phone_number="+48119998871",
            email="secret@example.com",
            city="Warszawa",
            status=self.status,
        )
        block = format_rag_block("покажи всех")
        self.assertIn("всего контактов", block.lower())
        self.assertIn("/", block)
        self.assertNotIn("+48119998871", block)
        self.assertNotIn("Secret", block)
