import secrets
from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone

mobile_validator = RegexValidator(r"^[0-9+()\- ]{7,20}$", "Enter a valid mobile number.")


class CustomerProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="customer_profile")
    full_name = models.CharField(max_length=120)
    mobile_number = models.CharField(max_length=20, validators=[mobile_validator])
    address = models.TextField(blank=True)
    city = models.CharField(max_length=80, blank=True)
    registration_date = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.full_name


class QuoteRequest(models.Model):
    class Service(models.TextChoices):
        TRANSPORT = "transport", "Cargo transportation"
        WAREHOUSING = "warehousing", "Warehousing"
        RELOCATION = "relocation", "Relocation"

    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=20, validators=[mobile_validator])
    service = models.CharField(max_length=20, choices=Service.choices)
    origin = models.CharField(max_length=180, blank=True)
    destination = models.CharField(max_length=180, blank=True)
    shipment_details = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_service_display()} quote from {self.name}"


class Booking(models.Model):
    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        CONFIRMED = "Booking Confirmed", "Booking Confirmed"
        REJECTED = "Rejected", "Rejected"
        CANCELLED = "Cancelled", "Cancelled"

    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="bookings")
    tracking_id = models.CharField(max_length=20, unique=True, blank=True, null=True)
    sender_name = models.CharField(max_length=120)
    sender_mobile = models.CharField(max_length=20, validators=[mobile_validator])
    receiver_name = models.CharField(max_length=120)
    receiver_mobile = models.CharField(max_length=20, validators=[mobile_validator])
    pickup_address = models.TextField()
    delivery_address = models.TextField()
    parcel_type = models.CharField(max_length=80)
    parcel_weight = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(0.01)])
    booking_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.tracking_id or f"Booking #{self.pk or 'new'}"

    def assign_tracking_id(self):
        if not self.tracking_id:
            while True:
                candidate = f"ST{timezone.localdate():%Y}{secrets.randbelow(900000) + 100000}"
                if not Booking.objects.filter(tracking_id=candidate).exists():
                    self.tracking_id = candidate
                    break


class Shipment(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "Booking Confirmed", "Booking Confirmed"
        PICKED_UP = "Parcel Picked Up", "Parcel Picked Up"
        IN_TRANSIT = "In Transit", "In Transit"
        OUT_FOR_DELIVERY = "Out for Delivery", "Out for Delivery"
        DELIVERED = "Delivered", "Delivered"
        CANCELLED = "Cancelled", "Cancelled"

    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="shipment")
    current_status = models.CharField(max_length=24, choices=Status.choices, default=Status.CONFIRMED)
    current_location = models.CharField(max_length=120, blank=True)
    status_description = models.TextField(blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.booking}: {self.current_status}"


class Delivery(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="delivery")
    delivery_status = models.CharField(max_length=24, choices=[("Pending", "Pending"), ("Delivered", "Delivered")], default="Pending")
    delivery_date = models.DateField(null=True, blank=True)
    receiver_name = models.CharField(max_length=120, blank=True)
    remarks = models.TextField(blank=True)

    def __str__(self):
        return f"Delivery for {self.booking}"
