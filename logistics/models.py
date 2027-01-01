import secrets
import uuid
from decimal import Decimal
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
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


class Branch(models.Model):
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=20, unique=True)
    city = models.CharField(max_length=80)
    address = models.TextField()
    phone = models.CharField(max_length=20, blank=True, validators=[mobile_validator])
    email = models.EmailField(blank=True)
    opening_hours = models.CharField(max_length=120, blank=True, default="Mon–Sat: 9:00 AM – 7:00 PM")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ("city", "name")
        verbose_name_plural = "branches"

    def __str__(self):
        return f"{self.name} ({self.code})"


class StaffProfile(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="staff_profile")
    employee_code = models.CharField(max_length=24, unique=True)
    phone = models.CharField(max_length=20, blank=True, validators=[mobile_validator])
    branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name="staff_members")
    designation = models.CharField(max_length=80, blank=True, default="Delivery Executive")
    is_active = models.BooleanField(default=True)
    joined_at = models.DateField(default=timezone.localdate)

    class Meta:
        ordering = ("user__username",)

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} ({self.employee_code})"


class ParcelType(models.Model):
    name = models.CharField(max_length=80, unique=True)
    extra_charge = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    description = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ("name",)

    def __str__(self):
        return self.name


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
    sender_address = models.TextField(blank=True)
    receiver_name = models.CharField(max_length=120)
    receiver_mobile = models.CharField(max_length=20, validators=[mobile_validator])
    pickup_address = models.TextField()
    pickup_city = models.CharField(max_length=80, blank=True)
    pickup_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    delivery_address = models.TextField()
    delivery_city = models.CharField(max_length=80, blank=True)
    delivery_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    delivery_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    parcel_type = models.CharField(max_length=80)
    parcel_description = models.TextField(blank=True)
    parcel_weight = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(0.01)])
    parcel_dimensions = models.CharField(max_length=80, blank=True, help_text="e.g. 30 x 20 x 15 cm")
    special_instructions = models.TextField(blank=True)
    distance_km = models.DecimalField(max_digits=9, decimal_places=2, null=True, blank=True)
    estimated_duration_minutes = models.PositiveIntegerField(null=True, blank=True)
    estimated_delivery_date = models.DateField(null=True, blank=True)
    route_geometry = models.TextField(blank=True)
    distance_source = models.CharField(max_length=16, blank=True)
    base_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    distance_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    weight_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    parcel_type_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    shipping_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    additional_service_charge = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    gst_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)])
    gst_amount = models.DecimalField(max_digits=10, decimal_places=2, default=0, validators=[MinValueValidator(0)])
    booking_date = models.DateField(default=timezone.localdate)
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING)
    rejection_reason = models.TextField(blank=True)
    cancellation_reason = models.TextField(blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    assigned_staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_bookings")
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
    def subtotal_charge(self):
        return self.shipping_charge + self.additional_service_charge

    @property
    def total_charge(self):
        return self.shipping_charge + self.additional_service_charge + self.gst_amount

    @property
    def payment_received(self):
        return self.payments.filter(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL)).exists() if self.pk else False

    @property
    def latest_payment_status(self):
        if not self.pk:
            return "Unpaid"
        payments = list(self.payments.all())
        if not payments:
            return "Unpaid"
        if any(p.status in (Payment.Status.PAID, Payment.Status.SUCCESSFUL) for p in payments):
            return "Paid"
        if any(p.status == Payment.Status.VERIFICATION_PENDING for p in payments):
            return "Verification Pending"
        if any(p.status == Payment.Status.PENDING for p in payments):
            return "Pending"
        return payments[0].status

    @property
    def can_customer_modify(self):
        return self.status == self.Status.PENDING and not self.payment_received

    @property
    def can_customer_cancel(self):
        if self.status == self.Status.PENDING:
            return True
        if self.status == self.Status.CONFIRMED:
            shipment = getattr(self, "shipment", None)
            if not shipment:
                return True
            return shipment.current_status == Shipment.Status.CONFIRMED
        return False

    @property
    def estimated_duration_display(self):
        if not self.estimated_duration_minutes:
            return ""
        hours, minutes = divmod(self.estimated_duration_minutes, 60)
        if hours and minutes:
            return f"{hours}h {minutes}m"
        if hours:
            return f"{hours}h"
        return f"{minutes} min"


class ShippingRate(models.Model):
    base_charge = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0)])
    per_km_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("1.51"), validators=[MinValueValidator(0)])
    per_kg_rate = models.DecimalField(max_digits=8, decimal_places=2, default=Decimal("20.00"), validators=[MinValueValidator(0)])
    parcel_type_rates = models.JSONField(default=dict, blank=True, help_text="Optional extra fee by parcel type, for example {\"Electronics\": 50}.")
    use_osrm_distance_pricing = models.BooleanField(default=True, help_text="Use free OSRM driving distance when no fixed city route matches.")
    gst_enabled = models.BooleanField(default=False, help_text="Enable GST calculation on new bookings and invoices.")
    gst_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"), validators=[MinValueValidator(0), MaxValueValidator(100)])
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


class City(models.Model):
    name = models.CharField(max_length=80, unique=True)

    class Meta:
        ordering = ("name",)
        verbose_name_plural = "cities"

    def save(self, *args, **kwargs):
        self.name = self.name.strip().title()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class CityRoute(models.Model):
    pickup_city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="outbound_routes")
    delivery_city = models.ForeignKey(City, on_delete=models.PROTECT, related_name="inbound_routes")
    distance_km = models.DecimalField(max_digits=8, decimal_places=2, validators=[MinValueValidator(0.01)])
    fixed_charge = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=("pickup_city", "delivery_city"), name="unique_city_route_direction")]
        ordering = ("pickup_city__name", "delivery_city__name")

    def save(self, *args, **kwargs):
        if self.pickup_city_id and self.delivery_city_id and self.pickup_city.name.casefold() > self.delivery_city.name.casefold():
            self.pickup_city_id, self.delivery_city_id = self.delivery_city_id, self.pickup_city_id
        super().save(*args, **kwargs)

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.pickup_city_id and self.pickup_city_id == self.delivery_city_id:
            raise ValidationError("Pickup and delivery cities must be different.")

    def __str__(self):
        return f"{self.pickup_city} – {self.delivery_city}: {self.distance_km} km / INR {self.fixed_charge}"


class WeightRate(models.Model):
    min_weight = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(0)])
    max_weight = models.DecimalField(max_digits=7, decimal_places=2, validators=[MinValueValidator(0)])
    extra_charge = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        ordering = ("min_weight",)
        constraints = [models.UniqueConstraint(fields=("min_weight", "max_weight"), name="unique_weight_rate_range")]

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.max_weight <= self.min_weight:
            raise ValidationError({"max_weight": "Maximum weight must be greater than minimum weight."})
        overlaps = WeightRate.objects.exclude(pk=self.pk).filter(min_weight__lt=self.max_weight, max_weight__gt=self.min_weight)
        if overlaps.exists():
            raise ValidationError("Weight ranges cannot overlap.")

    def __str__(self):
        return f"{self.min_weight}–{self.max_weight} kg: INR {self.extra_charge}"


class Shipment(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "Booking Confirmed", "Booking Confirmed"
        PICKED_UP = "Parcel Picked Up", "Parcel Picked Up"
        IN_TRANSIT = "In Transit", "In Transit"
        REACHED_BRANCH = "Reached Branch", "Reached Branch"
        OUT_FOR_DELIVERY = "Out for Delivery", "Out for Delivery"
        DELIVERED = "Delivered", "Delivered"
        CANCELLED = "Cancelled", "Cancelled"

    booking = models.OneToOneField(Booking, on_delete=models.CASCADE, related_name="shipment")
    current_status = models.CharField(max_length=24, choices=Status.choices, default=Status.CONFIRMED)
    current_location = models.CharField(max_length=120, blank=True)
    status_description = models.TextField(blank=True)
    public_location = models.CharField(max_length=120, blank=True)
    internal_notes = models.TextField(blank=True)
    assigned_branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name="shipments")
    pickup_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    pickup_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    destination_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    current_latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    current_longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    route_geometry = models.TextField(blank=True)
    qr_code = models.ImageField(upload_to="shipment_qr/", blank=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.booking}: {self.current_status}"


class ShipmentStatusHistory(models.Model):
    shipment = models.ForeignKey(Shipment, on_delete=models.CASCADE, related_name="history")
    previous_status = models.CharField(max_length=24, blank=True)
    new_status = models.CharField(max_length=24, choices=Shipment.Status.choices)
    location = models.CharField(max_length=120, blank=True)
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
        VERIFICATION_PENDING = "Verification Pending", "Verification Pending"
        SUCCESSFUL = "Successful", "Successful"
        PAID = "Paid", "Paid"
        FAILED = "Failed", "Failed"
        REFUNDED = "Refunded", "Refunded"

    class Method(models.TextChoices):
        CASH = "Cash", "Cash"
        COD = "Cash on Delivery", "Cash on Delivery"
        BANK_TRANSFER = "Bank Transfer", "Bank Transfer"
        UPI = "UPI", "UPI / Google Pay"
        RAZORPAY = "Razorpay", "Razorpay (UPI / Card / Net Banking)"
        NET_BANKING = "Net Banking", "Net Banking"
        CREDIT_CARD = "Credit card", "Credit card"
        DEBIT_CARD = "Debit card", "Debit card"
        ONLINE = "Online", "Online"

    booking = models.ForeignKey(Booking, on_delete=models.CASCADE, related_name="payments")
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING)
    method = models.CharField(max_length=30, choices=Method.choices)
    payment_reference = models.CharField(max_length=32, unique=True, default=create_payment_reference, editable=False)
    transaction_reference = models.CharField(max_length=120, blank=True)
    upi_transaction_id = models.CharField(max_length=120, unique=True, null=True, blank=True)
    gateway_order_id = models.CharField(max_length=120, blank=True, db_index=True)
    gateway_payment_id = models.CharField(max_length=120, blank=True, unique=True, null=True)
    gateway_signature = models.CharField(max_length=256, blank=True)
    gateway_payload = models.JSONField(default=dict, blank=True)
    failure_reason = models.CharField(max_length=255, blank=True)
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
        if self.method == self.Method.UPI and self.status == self.Status.VERIFICATION_PENDING and not self.upi_transaction_id:
            raise ValidationError({"upi_transaction_id": "Enter the UPI transaction ID before submitting for verification."})
        if self.method == self.Method.UPI and self.status == self.Status.SUCCESSFUL and not self.upi_transaction_id:
            raise ValidationError({"upi_transaction_id": "A verified UPI payment must retain its transaction ID."})
        if self.method == self.Method.COD and self.status not in {self.Status.PENDING, self.Status.SUCCESSFUL}:
            raise ValidationError({"status": "Cash on Delivery can only be pending or successful after collection."})
        if self.method in {self.Method.ONLINE, self.Method.CREDIT_CARD, self.Method.DEBIT_CARD, self.Method.NET_BANKING} and self.status == self.Status.PAID:
            raise ValidationError({"status": "Card and online payments require verified gateway confirmation."})
        if self.method == self.Method.RAZORPAY and self.status in {self.Status.PAID, self.Status.SUCCESSFUL} and not self.gateway_payment_id:
            raise ValidationError({"gateway_payment_id": "Razorpay payments require a verified gateway payment ID."})
        if self.method in {self.Method.UPI, self.Method.BANK_TRANSFER} and self.status == self.Status.PAID and not self.transaction_reference:
            raise ValidationError({"transaction_reference": "Enter the verified UPI/bank transaction reference before marking this paid."})
        if self.status == self.Status.REFUNDED and not self.refund_of_id:
            raise ValidationError({"refund_of": "Choose the original paid payment being refunded."})
        if self.refund_of_id and self.booking_id and self.refund_of.booking_id != self.booking_id:
            raise ValidationError({"refund_of": "A refund must belong to the same booking as the original payment."})

    def save(self, *args, **kwargs):
        if self.status in {self.Status.PAID, self.Status.SUCCESSFUL, self.Status.REFUNDED} and not self.payment_date:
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
    proof_image = models.ImageField(upload_to="delivery_proofs/", blank=True, null=True)
    proof_uploaded_at = models.DateTimeField(null=True, blank=True)
    delivered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="deliveries_completed")

    def __str__(self):
        return f"Delivery for {self.booking}"


class Feedback(models.Model):
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="feedbacks")
    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True, related_name="feedbacks")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    title = models.CharField(max_length=120)
    comment = models.TextField()
    is_published = models.BooleanField(default=True)
    admin_reply = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.rating}/5 by {self.customer.username} - {self.title}"


def create_ticket_number():
    return f"STKT-{timezone.localdate():%Y}-{secrets.randbelow(900000) + 100000}"


class SupportTicket(models.Model):
    class Category(models.TextChoices):
        SUPPORT = "support", "General Support"
        COMPLAINT = "complaint", "Complaint"
        DELIVERY = "delivery", "Delivery Issue"
        BILLING = "billing", "Payment / Billing"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        OPEN = "Open", "Open"
        IN_PROGRESS = "In Progress", "In Progress"
        RESOLVED = "Resolved", "Resolved"
        CLOSED = "Closed", "Closed"

    ticket_number = models.CharField(max_length=24, unique=True, default=create_ticket_number, editable=False)
    customer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="support_tickets")
    booking = models.ForeignKey(Booking, on_delete=models.SET_NULL, null=True, blank=True, related_name="support_tickets")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.SUPPORT)
    name = models.CharField(max_length=120)
    email = models.EmailField()
    phone = models.CharField(max_length=20, blank=True, validators=[mobile_validator])
    subject = models.CharField(max_length=160)
    message = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.OPEN)
    admin_response = models.TextField(blank=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_tickets")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.ticket_number} · {self.subject}"


class ActivityLog(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="activity_logs")
    action = models.CharField(max_length=100)
    target_type = models.CharField(max_length=60, blank=True)
    target_id = models.CharField(max_length=40, blank=True)
    description = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.action} ({self.created_at:%Y-%m-%d %H:%M})"


class SiteSetting(models.Model):
    company_name = models.CharField(max_length=120, default="Seenu Transports")
    tagline = models.CharField(max_length=180, default="Reliable cargo. Clear updates.")
    phone = models.CharField(max_length=40, blank=True, default="+91 98765 43210")
    email = models.EmailField(blank=True, default="support@seenutransports.example")
    address = models.TextField(blank=True, default="Ahmedabad, Gujarat, India")
    service_hours = models.CharField(max_length=120, blank=True, default="Mon–Sat: 9:00 AM – 7:00 PM")
    hero_title = models.CharField(max_length=160, default="Move your cargo with a clear plan.")
    hero_subtitle = models.TextField(default="Book parcels online, calculate OSRM road distance and charges instantly, pay securely, and track every shipment in real time.")
    about_heading = models.CharField(max_length=160, default="Built around dependable delivery.")
    about_body = models.TextField(default="Seenu Transports provides a simple way to book parcels, review shipment progress and manage delivery records. Our team keeps booking information organized so each shipment can be handled with care.")
    footer_text = models.CharField(max_length=180, default="© 2027 Seenu Transports")
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        return None

    @classmethod
    def current(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return self.company_name
