from django import forms
from .models import CANONICAL_STATUS_NAMES, Contact

class ContactForm(forms.ModelForm):
    class Meta:
        model = Contact
        fields = [
            "first_name",
            "last_name",
            "phone_number",
            "email",
            "city",
            "job",
            "seniority",
            "status",
        ]
        widgets = {
            "first_name": forms.TextInput(attrs={"class": "form-control", "required": True}),
            "last_name": forms.TextInput(attrs={"class": "form-control", "required": True}),
            "phone_number": forms.TextInput(attrs={"class": "form-control", "required": True, "placeholder": "123456789"}),
            "email": forms.EmailInput(attrs={"class": "form-control", "required": True}),
            "city": forms.TextInput(attrs={"class": "form-control", "required": True}),
            "job": forms.Select(attrs={"class": "form-select", "required": True}),
            "seniority": forms.Select(attrs={"class": "form-select", "required": True}),
            "status": forms.Select(attrs={"class": "form-select", "required": True}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        from .models import ContactStatus
        default_statuses = list(CANONICAL_STATUS_NAMES)
        for status_name in default_statuses:
            ContactStatus.objects.get_or_create(name=status_name)
        self.fields["status"].queryset = ContactStatus.objects.filter(
            name__in=default_statuses
        ).order_by("name")

    def clean(self):
        cleaned_data = super().clean()
        phone_number = cleaned_data.get("phone_number", "").strip()

        if phone_number:
            digits_only = "".join(filter(str.isdigit, phone_number))
            if len(digits_only) < 9:
                self.add_error("phone_number", "Phone number must contain at least 9 digits.")
            else:
                cleaned_data["phone_number"] = phone_number

        return cleaned_data

class CsvImportForm(forms.Form):
    file = forms.FileField(widget=forms.ClearableFileInput(attrs={"class": "form-control", "accept": ".csv"}))
