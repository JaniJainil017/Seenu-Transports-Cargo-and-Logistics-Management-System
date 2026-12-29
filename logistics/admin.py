from django.contrib import admin
from .models import Booking, CustomerProfile, Delivery, NotificationLog, Payment, QuoteRequest, Shipment, ShipmentStatusHistory, ShippingRate


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("full_name", "mobile_number", "city", "user")
    search_fields = ("full_name", "mobile_number", "user__email")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "tracking_id", "customer", "sender_name", "receiver_name", "status", "distance_km", "shipping_charge", "additional_service_charge", "created_at")
    list_editable = ("shipping_charge", "additional_service_charge")
    list_filter = ("status", "booking_date")
    search_fields = ("tracking_id", "sender_name", "receiver_name", "customer__username")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("booking", "current_status", "current_location", "updated_at")
    list_filter = ("current_status",)
    search_fields = ("booking__tracking_id", "booking__sender_name", "booking__receiver_name")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("payment_reference", "booking", "amount", "status", "method", "payment_date")
    list_filter = ("status", "method", "payment_date")
    search_fields = ("payment_reference", "transaction_reference", "booking__tracking_id", "booking__customer__email")
    readonly_fields = ("payment_reference", "created_at")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ShipmentStatusHistory)
class ShipmentStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("shipment", "previous_status", "new_status", "updated_by", "created_at")
    list_filter = ("new_status", "created_at")
    readonly_fields = ("shipment", "previous_status", "new_status", "remarks", "internal_notes", "updated_by", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Delivery)
admin.site.register(QuoteRequest)


@admin.register(ShippingRate)
class ShippingRateAdmin(admin.ModelAdmin):
    list_display = ("per_km_rate", "per_kg_rate", "updated_at")

    def has_add_permission(self, request):
        return not ShippingRate.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(NotificationLog)
class NotificationLogAdmin(admin.ModelAdmin):
    list_display = ("booking", "event", "recipient", "sent_at")
    readonly_fields = ("booking", "event", "event_key", "recipient", "sent_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
