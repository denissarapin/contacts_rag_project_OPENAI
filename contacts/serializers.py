from rest_framework import serializers
from .models import CANONICAL_STATUS_NAMES, Contact, ContactStatus

class ContactStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = ContactStatus
        fields = ["id", "name"]

class ContactSerializer(serializers.ModelSerializer):
    status = serializers.SlugRelatedField(
        slug_field="name",
        queryset=ContactStatus.objects.filter(name__in=CANONICAL_STATUS_NAMES),
    )
    phone_number = serializers.CharField(write_only=True, required=False)
    email = serializers.EmailField(write_only=True, required=False)

    class Meta:
        model = Contact
        fields = [
            "id",
            "first_name",
            "last_name",
            "city",
            "job",
            "seniority",
            "status",
            "created_at",
            "phone_number",
            "email",
        ]
        read_only_fields = ["id", "created_at"]
    
    def validate(self, data):
        if self.instance is None:
            errors = {}
            if not data.get('phone_number'):
                errors['phone_number'] = "This field is required when creating a contact."
            if not data.get('email'):
                errors['email'] = "This field is required when creating a contact."
            if errors:
                raise serializers.ValidationError(errors)
        status = data.get("status")
        if status and status.name not in CANONICAL_STATUS_NAMES:
            raise serializers.ValidationError(
                {"status": "Status must be one of: new, in progress, lost, outdated."}
            )
        return data

    def validate_job(self, value: str) -> str:
        allowed = {v for v, _ in Contact.Job.choices}
        normalized = (value or "").strip().lower()
        if normalized not in allowed:
            raise serializers.ValidationError(
                f"Job must be one of: {', '.join(sorted(allowed))}."
            )
        return normalized

    def validate_seniority(self, value: str) -> str:
        allowed = {v for v, _ in Contact.Seniority.choices}
        normalized = (value or "").strip().lower()
        if normalized not in allowed:
            raise serializers.ValidationError(
                f"Seniority must be one of: {', '.join(sorted(allowed))}."
            )
        return normalized