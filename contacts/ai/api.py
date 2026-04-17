import uuid
import logging
from django.conf import settings
from django.http import StreamingHttpResponse
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from .chat_service import delete_chat_history, get_ai_reply, get_chat_messages_for_client
from .query_canonicalizer import canonicalize_query, english_only_error_message
from .rag import DialogueState

_ACTIVE_CONTACT_ID_KEY = "chat_active_contact_id"
_ACTIVE_CONTACT_NAME_KEY = "chat_active_contact_name"

logger = logging.getLogger(__name__)


def _debug_log_state(event: str, chat_id: str | None, state: DialogueState) -> None:
    if not getattr(settings, "CHAT_DEBUG_STATE", False):
        return
    logger.warning(
        "chat_state_debug event=%s chat_id=%s active_contact_id=%s active_contact_name=%s",
        event,
        chat_id,
        state.active_contact_id,
        state.active_contact_name,
    )


def _session_chat_id(request):
    cid = request.session.get("chat_id")
    if not cid:
        cid = str(uuid.uuid4())
        request.session["chat_id"] = cid
    request.session.modified = True
    return cid


def _session_chat_id_existing_only(request):
    return request.session.get("chat_id")


def _load_dialogue_state(request) -> DialogueState:
    raw_id = request.session.get(_ACTIVE_CONTACT_ID_KEY)
    try:
        active_id = int(raw_id) if raw_id is not None else None
    except (TypeError, ValueError):
        active_id = None
    name = request.session.get(_ACTIVE_CONTACT_NAME_KEY)
    return DialogueState(active_contact_id=active_id, active_contact_name=name)


def _save_dialogue_state_to_session(session, state: DialogueState) -> None:
    if state.active_contact_id:
        session[_ACTIVE_CONTACT_ID_KEY] = int(state.active_contact_id)
    else:
        session.pop(_ACTIVE_CONTACT_ID_KEY, None)
    if state.active_contact_name:
        session[_ACTIVE_CONTACT_NAME_KEY] = state.active_contact_name
    else:
        session.pop(_ACTIVE_CONTACT_NAME_KEY, None)
    session.modified = True


def _save_dialogue_state(request, state: DialogueState) -> None:
    _save_dialogue_state_to_session(request.session, state)


class ChatHistoryView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "chat_api"

    def get(self, request):
        cid = _session_chat_id_existing_only(request)
        if not cid:
            return Response({"messages": []})
        return Response({"messages": get_chat_messages_for_client(cid)})


class ChatNewSessionView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "chat_api"

    def post(self, request):
        old = request.session.get("chat_id")
        new_cid = str(uuid.uuid4())
        request.session["chat_id"] = new_cid
        request.session.pop(_ACTIVE_CONTACT_ID_KEY, None)
        request.session.pop(_ACTIVE_CONTACT_NAME_KEY, None)
        request.session.modified = True
        if old:
            delete_chat_history(old)
        return Response({"chat_id": new_cid})


class ChatAPIView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "chat_api"

    def post(self, request):
        message = request.data.get("message")

        if not message:
            return Response(
                {"error": "Message is required"},
                status=status.HTTP_400_BAD_REQUEST,
            )
        cq = canonicalize_query(message)
        if not cq.is_english:
            return Response(
                {"error": english_only_error_message()},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            chat_id = _session_chat_id(request)
            state = _load_dialogue_state(request)
            _debug_log_state("api_sync_state_before", chat_id, state)
            reply, new_state = get_ai_reply(
                message,
                chat_id=chat_id,
                dialogue_state=state,
            )
            _save_dialogue_state(request, new_state)
            _debug_log_state("api_sync_state_after", chat_id, new_state)
            return Response({"reply": reply})
        except Exception:
            logger.exception("ChatAPIView failed")
            return Response(
                {"error": "Internal server error."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )


class ChatStreamView(APIView):
    permission_classes = [IsAuthenticated]
    throttle_scope = "chat_stream_api"

    def post(self, request):
        message = (request.data.get("message") or "").strip()

        if not message:
            return Response({"error": "Message is required"}, status=400)
        cq = canonicalize_query(message)
        if not cq.is_english:
            return Response({"error": english_only_error_message()}, status=400)

        try:
            chat_id = _session_chat_id(request)
            state = _load_dialogue_state(request)
            _debug_log_state("api_stream_state_before", chat_id, state)
            reply_stream, new_state = get_ai_reply(
                message,
                stream=True,
                chat_id=chat_id,
                dialogue_state=state,
            )
            session = request.session
            _save_dialogue_state_to_session(session, new_state)
            _debug_log_state("api_stream_state_after", chat_id, new_state)
        except Exception:
            logger.exception("ChatStreamView failed before streaming")
            return Response({"error": "Internal server error."}, status=500)

        def event_stream():
            try:
                for chunk in reply_stream:
                    if chunk:
                        yield chunk
            except Exception:
                logger.exception("Chat streaming generator failed")
                yield "\n[Stream interrupted. Please retry.]"

        response = StreamingHttpResponse(
            event_stream(),
            content_type="text/plain; charset=utf-8",
        )
        response["Cache-Control"] = "no-cache"
        response["X-Accel-Buffering"] = "no"
        return response
