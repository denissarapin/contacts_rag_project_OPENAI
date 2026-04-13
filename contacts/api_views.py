from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from .models import Contact
from .serializers import ContactSerializer


class ContactListCreateApiView(generics.ListCreateAPIView):
    queryset = Contact.objects.select_related("status").all().order_by("id")
    serializer_class = ContactSerializer
    permission_classes = [IsAuthenticated]
    throttle_scope = "contacts_api"


class ContactDetailApiView(generics.RetrieveUpdateDestroyAPIView):
    queryset = Contact.objects.select_related("status").all()
    serializer_class = ContactSerializer
    permission_classes = [IsAuthenticated]
    throttle_scope = "contacts_api"
