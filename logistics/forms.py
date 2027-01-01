from django import forms
from django.contrib.auth.forms import PasswordChangeForm, PasswordResetForm, SetPasswordForm, UserCreationForm
from django.contrib.auth.models import User
from django.core.validators import RegexValidator
from django.db.models import Sum

from .models import (
    Booking, Branch, City, CityRoute, CustomerProfile, Delivery, Feedback,
    ParcelType, Payment, QuoteRequest, Shipment, ShippingRate, SiteSetting,
    StaffProfile, SupportTicket, WeightRate, mobile_validator,
)
from .services import validate_proof_image


def _apply_bootstrap(form):
    for field in form.fields.values():
        widget = field.widget
        if isinstance(widget, forms.CheckboxInput):
            widget.attrs.setdefault("class", "form-check-input")
        elif isinstance(widget, forms.Select):
            widget.attrs.setdefault("class", "form-select")
        elif isinstance(widget, forms.RadioSelect):
            pass
        else:
            widget.attrs.setdefault("class", "form-control")


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    full_name = forms.CharField(max_length=120)
    mobile_number = forms.CharField(max_length=20, validators=[mobile_validator])

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "full_name", "email", "mobile_number", "password1", "password2")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email address already exists.")
        return email


class StyledPasswordResetForm(PasswordResetForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class StyledSetPasswordForm(SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class StyledPasswordChangeForm(PasswordChangeForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class ProfileForm(forms.ModelForm):
    email = forms.EmailField(required=False, label="Email address")

    class Meta:
        model = CustomerProfile
        fields = ("full_name", "mobile_number", "address", "city")
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance and self.instance.user_id:
            self.fields["email"].initial = self.instance.user.email
        _apply_bootstrap(self)

    def clean_email(self):
        email = self.cleaned_data.get("email", "").strip().lower()
        if email and self.instance and self.instance.user_id:
            if User.objects.filter(email__iexact=email).exclude(pk=self.instance.user_id).exists():
                raise forms.ValidationError("This email address is already linked to another account.")
        return email

    def save(self, commit=True):
        profile = super().save(commit=commit)
        email = self.cleaned_data.get("email", "").strip().lower()
        if commit and email and profile.user_id and profile.user.email != email:
            profile.user.email = email
            profile.user.save(update_fields=["email"])
        return profile


class BookingForm(forms.ModelForm):
    class Meta:
        model = Booking
        fields = (
            "sender_name", "sender_mobile", "sender_address",
            "receiver_name", "receiver_mobile",
            "pickup_address", "pickup_city",
            "delivery_address", "delivery_city",
            "parcel_type", "parcel_weight", "parcel_dimensions",
            "parcel_description", "booking_date", "special_instructions",
        )
        widgets = {
            "booking_date": forms.DateInput(attrs={"type": "date"}),
            "sender_address": forms.Textarea(attrs={"rows": 2}),
            "pickup_address": forms.Textarea(attrs={"rows": 2}),
            "delivery_address": forms.Textarea(attrs={"rows": 2}),
            "parcel_description": forms.Textarea(attrs={"rows": 2}),
            "special_instructions": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Cities dropdown remains helpful, while allowing any custom city text for OSRM geocoding too
        city_names = list(City.objects.values_list("name", flat=True))
        self.fields["pickup_city"] = forms.CharField(
            max_length=80,
            required=True,
            label="Pickup city",
            widget=forms.TextInput(attrs={"list": "city-datalist", "placeholder": "e.g. Ahmedabad"}),
        )
        self.fields["delivery_city"] = forms.CharField(
            max_length=80,
            required=True,
            label="Delivery city",
            widget=forms.TextInput(attrs={"list": "city-datalist", "placeholder": "e.g. Surat"}),
        )
        self.city_suggestions = city_names
        self.fields["pickup_city"].help_text = "Configured city routes use fixed charges; other cities use free OSRM road distance."
        self.fields["delivery_city"].help_text = "Route distance, duration, and shipping price are verified on the server."

        active_types = list(ParcelType.objects.filter(is_active=True).values_list("name", flat=True))
        self.fields["parcel_type"] = forms.CharField(
            max_length=80,
            required=True,
            label="Parcel type",
            widget=forms.TextInput(attrs={"list": "parcel-type-datalist", "placeholder": "e.g. Box, Electronics, Document"}),
        )
        self.parcel_type_suggestions = active_types

        self.fields["sender_address"].required = False
        self.fields["parcel_dimensions"].widget.attrs["placeholder"] = "L x W x H cm (e.g. 30 x 20 x 15)"
        self.fields["booking_date"].label = "Pickup date"
        self.fields["parcel_weight"].label = "Parcel weight (kg)"
        self.fields["parcel_description"].widget.attrs["placeholder"] = "Brief description of contents"
        self.fields["special_instructions"].widget.attrs["placeholder"] = "Handle with care, call before arrival, etc."

        for name, field in self.fields.items():
            field.widget.attrs.setdefault("class", "form-control")
            field.widget.attrs["autocomplete"] = "off"
            if name in {"sender_mobile", "receiver_mobile"}:
                field.widget.attrs.update({"type": "tel", "inputmode": "tel", "autocomplete": "tel"})
            elif name == "parcel_weight":
                field.widget.attrs.update({"min": "0.01", "step": "0.01", "inputmode": "decimal"})


class QuoteRequestForm(forms.ModelForm):
    class Meta:
        model = QuoteRequest
        fields = ("name", "email", "phone", "service", "origin", "destination", "shipment_details")
        widgets = {"shipment_details": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class ShipmentForm(forms.ModelForm):
    class Meta:
        model = Shipment
        fields = (
            "current_status", "current_location", "public_location", "assigned_branch",
            "current_latitude", "current_longitude",
            "pickup_latitude", "pickup_longitude",
            "destination_latitude", "destination_longitude",
            "status_description", "internal_notes",
        )
        widgets = {
            "status_description": forms.Textarea(attrs={"rows": 2}),
            "internal_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)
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


class StaffShipmentUpdateForm(forms.ModelForm):
    """Focused update form for field staff working on assigned shipments."""
    class Meta:
        model = Shipment
        fields = ("current_status", "current_location", "public_location", "status_description", "internal_notes")
        widgets = {
            "status_description": forms.Textarea(attrs={"rows": 2}),
            "internal_notes": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)
        self.fields["public_location"].help_text = "City or hub name shown on public tracking."
        self.fields["status_description"].help_text = "Customer-visible remarks."
        self.fields["internal_notes"].help_text = "Internal staff remarks only."


class DeliveryForm(forms.ModelForm):
    class Meta:
        model = Delivery
        fields = ("delivery_status", "delivery_date", "receiver_name", "remarks", "proof_image")
        widgets = {
            "delivery_date": forms.DateInput(attrs={"type": "date"}),
            "remarks": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)

    def clean_proof_image(self):
        return validate_proof_image(self.cleaned_data.get("proof_image"))


class PaymentForm(forms.ModelForm):
    refund_of = forms.ModelChoiceField(queryset=Payment.objects.none(), required=False, label="Original payment to refund")

    class Meta:
        model = Payment
        fields = ("amount", "method", "status", "transaction_reference", "refund_of")

    def __init__(self, *args, **kwargs):
        self.booking = kwargs.pop("booking", None)
        super().__init__(*args, **kwargs)
        if self.booking:
            self.fields["refund_of"].queryset = self.booking.payments.filter(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL))
        _apply_bootstrap(self)

    def clean(self):
        cleaned = super().clean()
        if not self.instance.pk and cleaned.get("method") in {Payment.Method.UPI, Payment.Method.COD, Payment.Method.RAZORPAY}:
            self.add_error("method", "Customers must start UPI, Razorpay, or COD payments from the booking payment page.")
        if cleaned.get("method") in {Payment.Method.ONLINE, Payment.Method.CREDIT_CARD, Payment.Method.DEBIT_CARD, Payment.Method.NET_BANKING} and cleaned.get("status") == Payment.Status.PAID:
            self.add_error("status", "Card and online payments cannot be marked paid without verified gateway confirmation.")
        if cleaned.get("method") == Payment.Method.RAZORPAY and cleaned.get("status") in {Payment.Status.PAID, Payment.Status.SUCCESSFUL}:
            self.add_error("status", "Razorpay payments are confirmed automatically after server-side signature verification.")
        if cleaned.get("method") == Payment.Method.UPI and cleaned.get("status") in {Payment.Status.PAID, Payment.Status.SUCCESSFUL, Payment.Status.VERIFICATION_PENDING}:
            self.add_error("status", "Use the UPI verification action to approve a submitted transaction.")
        if cleaned.get("method") == Payment.Method.COD and cleaned.get("status") == Payment.Status.SUCCESSFUL:
            self.add_error("status", "Use the Collect COD action after cash is received.")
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
            paid = self.booking.payments.filter(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL)).aggregate(total=Sum("amount"))["total"] or 0
            refunded = self.booking.payments.filter(status=Payment.Status.REFUNDED).aggregate(total=Sum("amount"))["total"] or 0
            remaining = self.booking.total_charge - paid + refunded
            if cleaned.get("amount") and cleaned["amount"] > remaining:
                self.add_error("amount", "Payment amount cannot exceed the remaining booking charge.")
        return cleaned


class PaymentMethodRequestForm(forms.Form):
    method = forms.ChoiceField(
        choices=(
            (Payment.Method.RAZORPAY, "Razorpay Online (UPI / GPay / PhonePe / Cards / Net Banking)"),
            (Payment.Method.UPI, "Manual UPI QR (Google Pay, PhonePe or Paytm)"),
            (Payment.Method.COD, "Cash on Delivery"),
        ),
        label="Payment option",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["method"].widget.attrs["class"] = "form-select"


class UPITransactionForm(forms.Form):
    upi_transaction_id = forms.CharField(
        max_length=120,
        min_length=8,
        validators=[RegexValidator(r"^[A-Za-z0-9_-]+$", "Enter a valid UPI transaction ID.")],
        label="UPI transaction ID",
        help_text="Enter the transaction reference shown in your UPI app. Admin will verify it manually.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["upi_transaction_id"].widget.attrs.update({"class": "form-control", "autocomplete": "off", "placeholder": "Example: 412345678901"})


class FeedbackForm(forms.ModelForm):
    class Meta:
        model = Feedback
        fields = ("booking", "rating", "title", "comment")
        widgets = {
            "rating": forms.Select(choices=[(5, "5 – Excellent"), (4, "4 – Good"), (3, "3 – Average"), (2, "2 – Poor"), (1, "1 – Very Poor")]),
            "comment": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None:
            self.fields["booking"].queryset = Booking.objects.filter(customer=user).order_by("-created_at")
        self.fields["booking"].required = False
        _apply_bootstrap(self)


class SupportTicketForm(forms.ModelForm):
    class Meta:
        model = SupportTicket
        fields = ("category", "booking", "name", "email", "phone", "subject", "message")
        widgets = {"message": forms.Textarea(attrs={"rows": 4})}

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        if user is not None and user.is_authenticated:
            self.fields["booking"].queryset = Booking.objects.filter(customer=user).order_by("-created_at")
            self.fields["name"].initial = user.customer_profile.full_name if hasattr(user, "customer_profile") else (user.get_full_name() or user.username)
            self.fields["email"].initial = user.email
            self.fields["phone"].initial = user.customer_profile.mobile_number if hasattr(user, "customer_profile") else ""
        else:
            self.fields["booking"].queryset = Booking.objects.none()
        self.fields["booking"].required = False
        _apply_bootstrap(self)


class ShippingRateForm(forms.ModelForm):
    class Meta:
        model = ShippingRate
        fields = ("base_charge", "per_km_rate", "per_kg_rate", "use_osrm_distance_pricing", "gst_enabled", "gst_percent")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class CityForm(forms.ModelForm):
    class Meta:
        model = City
        fields = ("name",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class CityRouteForm(forms.ModelForm):
    class Meta:
        model = CityRoute
        fields = ("pickup_city", "delivery_city", "distance_km", "fixed_charge")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class WeightRateForm(forms.ModelForm):
    class Meta:
        model = WeightRate
        fields = ("min_weight", "max_weight", "extra_charge")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class ParcelTypeForm(forms.ModelForm):
    class Meta:
        model = ParcelType
        fields = ("name", "extra_charge", "description", "is_active")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class BranchForm(forms.ModelForm):
    class Meta:
        model = Branch
        fields = ("name", "code", "city", "address", "phone", "email", "opening_hours", "latitude", "longitude", "is_active")
        widgets = {"address": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class SiteSettingForm(forms.ModelForm):
    class Meta:
        model = SiteSetting
        fields = (
            "company_name", "tagline", "phone", "email", "address", "service_hours",
            "hero_title", "hero_subtitle", "about_heading", "about_body", "footer_text",
        )
        widgets = {
            "address": forms.Textarea(attrs={"rows": 2}),
            "hero_subtitle": forms.Textarea(attrs={"rows": 3}),
            "about_body": forms.Textarea(attrs={"rows": 4}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)


class StaffCreateForm(forms.Form):
    username = forms.CharField(max_length=150)
    full_name = forms.CharField(max_length=120)
    email = forms.EmailField(required=True)
    phone = forms.CharField(max_length=20, required=False, validators=[mobile_validator])
    employee_code = forms.CharField(max_length=24)
    designation = forms.CharField(max_length=80, initial="Delivery Executive")
    branch = forms.ModelChoiceField(queryset=Branch.objects.filter(is_active=True), required=False)
    password = forms.CharField(widget=forms.PasswordInput, min_length=8)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _apply_bootstrap(self)

    def clean_username(self):
        username = self.cleaned_data["username"].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("This username is already taken.")
        return username

    def clean_employee_code(self):
        code = self.cleaned_data["employee_code"].strip().upper()
        if StaffProfile.objects.filter(employee_code__iexact=code).exists():
            raise forms.ValidationError("This employee code already exists.")
        return code
