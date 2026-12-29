from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from django.db.models import Sum
from .models import Booking, CustomerProfile, Delivery, Payment, QuoteRequest, Shipment, mobile_validator


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    full_name = forms.CharField(max_length=120)
    mobile_number = forms.CharField(max_length=20, validators=[mobile_validator])

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "full_name", "email", "mobile_number", "password1", "password2")


class ProfileForm(forms.ModelForm):
    class Meta:
        model = CustomerProfile
        fields = ("full_name", "mobile_number", "address", "city")


class BookingForm(forms.ModelForm):
    class Meta:
        model = Booking
        fields = ("sender_name", "sender_mobile", "receiver_name", "receiver_mobile", "pickup_address", "delivery_address", "parcel_type", "parcel_weight", "booking_date")
        widgets = {"booking_date": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            field.widget.attrs["class"] = "form-control"
            field.widget.attrs["autocomplete"] = "off"
            if name in {"sender_mobile", "receiver_mobile"}:
                field.widget.attrs.update({"type": "tel", "inputmode": "tel", "autocomplete": "tel"})
            elif name in {"pickup_address", "delivery_address"}:
                field.widget.attrs["rows"] = 3
            elif name == "parcel_weight":
                field.widget.attrs.update({"min": "0.01", "step": "0.01", "inputmode": "decimal"})


class QuoteRequestForm(forms.ModelForm):
    class Meta:
        model = QuoteRequest
        fields = ("name", "email", "phone", "service", "origin", "destination", "shipment_details")
        widgets = {"shipment_details": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css_class = "form-select" if isinstance(field.widget, forms.Select) else "form-control"
            field.widget.attrs["class"] = css_class


class ShipmentForm(forms.ModelForm):
    class Meta:
        model = Shipment
        fields = ("current_status", "current_location", "public_location", "current_latitude", "current_longitude", "pickup_latitude", "pickup_longitude", "destination_latitude", "destination_longitude", "status_description", "internal_notes")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"
        self.fields["current_location"].help_text = "Internal location detail; visible only to staff and the booking owner."
        self.fields["public_location"].help_text = "Use a city or region only. This is visible on public tracking."
        self.fields["status_description"].help_text = "Customer-visible update. Do not include street addresses or private information."
        self.fields["internal_notes"].help_text = "Staff-only notes; these are not shown on public tracking."

    def clean(self):
        cleaned = super().clean()
        for prefix in ("current", "pickup", "destination"):
            latitude, longitude = cleaned.get(f"{prefix}_latitude"), cleaned.get(f"{prefix}_longitude")
            if (latitude is None) != (longitude is None):
                self.add_error(f"{prefix}_latitude", "Enter both latitude and longitude, or leave both blank.")
            if latitude is not None and not -90 <= latitude <= 90:
                self.add_error(f"{prefix}_latitude", "Latitude must be between -90 and 90.")
            if longitude is not None and not -180 <= longitude <= 180:
                self.add_error(f"{prefix}_longitude", "Longitude must be between -180 and 180.")
        return cleaned


class PaymentForm(forms.ModelForm):
    refund_of = forms.ModelChoiceField(queryset=Payment.objects.none(), required=False, label="Original payment to refund")

    class Meta:
        model = Payment
        fields = ("amount", "method", "status", "transaction_reference", "refund_of")

    def __init__(self, *args, **kwargs):
        self.booking = kwargs.pop("booking", None)
        super().__init__(*args, **kwargs)
        if self.booking:
            self.fields["refund_of"].queryset = self.booking.payments.filter(status=Payment.Status.PAID)
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-select" if isinstance(field.widget, forms.Select) else "form-control"

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("method") in {Payment.Method.ONLINE, Payment.Method.CREDIT_CARD, Payment.Method.DEBIT_CARD} and cleaned.get("status") == Payment.Status.PAID:
            self.add_error("status", "Card and online payments cannot be marked paid without verified gateway confirmation.")
        if cleaned.get("method") in {Payment.Method.UPI, Payment.Method.BANK_TRANSFER} and cleaned.get("status") == Payment.Status.PAID and not cleaned.get("transaction_reference"):
            self.add_error("transaction_reference", "Enter the verified UPI/bank transaction reference before marking this paid.")
        if self.booking and cleaned.get("status") == Payment.Status.REFUNDED:
            refund_of = cleaned.get("refund_of")
            if not refund_of:
                self.add_error("refund_of", "Choose the original paid payment being refunded.")
            elif cleaned.get("amount"):
                refunded = refund_of.refund_records.aggregate(total=Sum("amount"))["total"] or 0
                if cleaned["amount"] > refund_of.amount - refunded:
                    self.add_error("amount", "Refund amount cannot exceed the original payment's unrefunded balance.")
        elif cleaned.get("refund_of"):
            self.add_error("refund_of", "Only refunded records can reference an original payment.")
        if self.booking and cleaned.get("status") in {Payment.Status.PENDING, Payment.Status.PAID, Payment.Status.FAILED}:
            paid = self.booking.payments.filter(status=Payment.Status.PAID).aggregate(total=Sum("amount"))["total"] or 0
            refunded = self.booking.payments.filter(status=Payment.Status.REFUNDED).aggregate(total=Sum("amount"))["total"] or 0
            remaining = self.booking.total_charge - paid + refunded
            if cleaned.get("amount") and cleaned["amount"] > remaining:
                self.add_error("amount", "Payment amount cannot exceed the remaining booking charge.")
        return cleaned


class PaymentMethodRequestForm(forms.Form):
    method = forms.ChoiceField(choices=((Payment.Method.UPI, "UPI / Google Pay"), (Payment.Method.BANK_TRANSFER, "Bank transfer"), (Payment.Method.CREDIT_CARD, "Credit card"), (Payment.Method.DEBIT_CARD, "Debit card"), (Payment.Method.CASH, "Cash")), label="Payment option")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].widget.attrs["class"] = "form-select"


class DeliveryForm(forms.ModelForm):
    class Meta:
        model = Delivery
        fields = ("delivery_status", "delivery_date", "receiver_name", "remarks")
        widgets = {"delivery_date": forms.DateInput(attrs={"type": "date"})}
