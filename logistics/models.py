import secrets
import uuid
from decimal import Decimal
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
    invoice_number = models.CharField(max_length=32, unique=True, blank=True, null=True)
    invoice_date = models.DateField(null=True, blank=True)
    sender_name = models.CharField(max_length=120)
    sender_mobile = models.CharField(max_length=20, validators=[mobile_validator])
    receiver_name = models.CharField(max_length=120)
    receiver_mobile = models.CharField(max_length=20, validators=[mobile_validator])
    pickup_address = models.TextField()
    delivery_address = models.TextField()
    parcel_type = models.CharField(max_length=80)
    parcel_weight = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(0.01)])
    distance_km = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    distance_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    weight_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    parcel_type_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    shipping_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    additional_service_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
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

    def assign_invoice_number(self):
        if not self.invoice_number and self.pk:
            self.invoice_number = f"STI-{timezone.localdate():%Y}-{self.pk:06d}"
        if not self.invoice_date:
            self.invoice_date = timezone.localdate()

    @property
    def total_charge(self):
        return self.shipping_charge + self.additional_service_charge


class ShippingRate(models.Model):
    per_km_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1.51"), validators=[MinValueValidator(0)])
    per_kg_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("20.00"), validators=[MinValueValidator(0)])
    parcel_type_rates = models.JSONField(default=dict, blank=True, help_text="Optional extra fee by parcel type, for example {\"Electronics\": 50}.")
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return None

    @classmethod
    def current(cls):
        rate, _ = cls.objects.get_or_create(pk=1)
        return rate

    def __str__(self):
        return "Shipping pricing rules"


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
    public_location = models.CharField(max_length=120, blank=True)
    internal_notes = models.TextField(blank=True)
    pickup_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    current_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    current_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    qr_code = models.ImageField(upload_to="shipment_qr/", blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.booking}: {self.current_status}"


class ShipmentStatusHistory(models.Model):
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="history")
    previous_status = models.CharField(max_length=24, blank=True)
    new_status = models.CharField(max_length=24, choices=Shipment.Status.choices)
    remarks = models.TextField(blank=True)
    internal_notes = models.TextField(blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.shipment.booking} · {self.new_status}"


def create_payment_reference():
    return f"PAY-{uuid.uuid4().hex[:14].upper()}"


class Payment(models.Model):
    class Status(models.TextChoices):
        PENDING = "Pending", "Pending"
        PAID = "Paid", "Paid"
        FAILED = "Failed", "Failed"
        REFUNDED = "Refunded", "Refunded"

    class Method(models.TextChoices):
        CASH = "Cash", "Cash"
        BANK_TRANSFER = "Bank Transfer", "Bank Transfer"
        UPI = "UPI", "UPI / Google Pay"
        CREDIT_CARD = "Credit card", "Credit card"
        DEBIT_CARD = "Debit card", "Debit card"
        ONLINE = "Online", "Online"

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    method = models.CharField(max_length=20, choices=Method.choices)
    payment_reference = models.CharField(max_length=32, unique=True, default=create_payment_reference, editable=False)
    transaction_reference = models.CharField(max_length=120, blank=True)
    refund_of = models.ForeignKey("self", on_delete=models.PROTECT, null=True, blank=True, related_name="refund_records")
    payment_date = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.payment_reference} · {self.status}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.method in {self.Method.ONLINE, self.Method.CREDIT_CARD, self.Method.DEBIT_CARD} and self.status == self.Status.PAID:
            raise ValidationError({"status": "Card and online payments require verified gateway confirmation."})
        if self.method in {self.Method.UPI, self.Method.BANK_TRANSFER} and self.status == self.Status.PAID and not self.transaction_reference:
            raise ValidationError({"transaction_reference": "Enter the verified UPI/bank transaction reference before marking this paid."})
        if self.status == self.Status.REFUNDED and not self.refund_of_id:
            raise ValidationError({"refund_of": "Choose the original paid payment being refunded."})
        if self.refund_of_id and self.booking_id and self.refund_of.booking_id != self.booking_id:
            raise ValidationError({"refund_of": "A refund must belong to the same booking as the original payment."})

    def save(self, *args, **kwargs):
        if self.status in {self.Status.PAID, self.Status.REFUNDED} and not self.payment_date:
            self.payment_date = timezone.now()
        super().save(*args, **kwargs)


class NotificationLog(models.Model):
    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="notifications")
    event = models.CharField(max_length=32)
    event_key = models.CharField(max_length=80)
    recipient = models.EmailField()
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("booking", "event", "event_key"), name="unique_booking_notification_event")]

    def __str__(self):
        return f"{self.event} for {self.booking}"


class Delivery(models.Model):
    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="delivery")
    delivery_status = models.CharField(max_length=24, choices=[("Pending", "Pending"), ("Delivered", "Delivered")], default="Pending")
    delivery_date = models.DateField(null=True, blank=True)
    receiver_name = models.CharField(max_length=120, blank=True)
    remarks = models.TextField(blank=True)

    def __str__(self):
        return f"Delivery for {self.booking}"
