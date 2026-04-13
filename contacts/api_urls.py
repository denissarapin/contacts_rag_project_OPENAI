from django.urls import path
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
)
from .ai.api import ChatAPIView, ChatHistoryView, ChatNewSessionView, ChatStreamView
from .api_views import ContactDetailApiView, ContactListCreateApiView

urlpatterns = [
    path("auth/token/", TokenObtainPairView.as_view(), name="api_token_obtain_pair"),
    path("auth/token/refresh/", TokenRefreshView.as_view(), name="api_token_refresh"),
    path("chat/", ChatAPIView.as_view(), name="api_chat"),
    path("chat/history/", ChatHistoryView.as_view(), name="api_chat_history"),
    path("chat/new/", ChatNewSessionView.as_view(), name="api_chat_new"),
    path("chat/stream/", ChatStreamView.as_view(), name="api_chat_stream"),
    path("contacts/", ContactListCreateApiView.as_view(), name="api_contacts_list_create"),
    path("contacts/<int:pk>/", ContactDetailApiView.as_view(), name="api_contacts_detail"),
]