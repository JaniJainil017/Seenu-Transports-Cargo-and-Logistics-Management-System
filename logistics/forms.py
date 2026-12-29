from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.contrib.auth.models import User
from .models import Booking, CustomerProfile, Delivery, QuoteRequest, Shipment


class RegistrationForm(UserCreationForm):
    email = forms.EmailField(required=True)
    full_name = forms.CharField(max_length=120)
    mobile_number = forms.CharField(max_length=20)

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
        fields = ("current_status", "current_location", "status_description")


class DeliveryForm(forms.ModelForm):
    class Meta:
        model = Delivery
        fields = ("delivery_status", "delivery_date", "receiver_name", "remarks")
        widgets = {"delivery_date": forms.DateInput(attrs={"type": "date"})}
