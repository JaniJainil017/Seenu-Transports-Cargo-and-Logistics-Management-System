from django.contrib import admin
from .models import (
    ActivityLog, Booking, Branch, City, CityRoute, CustomerProfile, Delivery,
    Feedback, NotificationLog, ParcelType, Payment, QuoteRequest, Shipment,
    ShipmentStatusHistory, ShippingRate, SiteSetting, StaffProfile,
    SupportTicket, WeightRate,
)


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("full_name", "mobile_number", "city", "user")
    search_fields = ("full_name", "mobile_number", "user__email")


@admin.register(Branch)
class BranchAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "city", "phone", "is_active")
    list_filter = ("is_active", "city")
    search_fields = ("name", "code", "city")


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = ("employee_code", "user", "branch", "designation", "is_active")
    list_filter = ("is_active", "branch")
    search_fields = ("employee_code", "user__username", "user__email")


@admin.register(ParcelType)
class ParcelTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "extra_charge", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "tracking_id", "customer", "sender_name", "receiver_name", "status", "distance_km", "shipping_charge", "gst_amount", "additional_service_charge", "created_at")
    list_editable = ("shipping_charge", "additional_service_charge")
    list_filter = ("status", "booking_date", "distance_source")
    search_fields = ("tracking_id", "sender_name", "receiver_name", "customer__username")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Shipment)
class ShipmentAdmin(admin.ModelAdmin):
    list_display = ("booking", "current_status", "current_location", "assigned_branch", "updated_at")
    list_filter = ("current_status", "assigned_branch")
    search_fields = ("booking__tracking_id", "booking__sender_name", "booking__receiver_name")


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("payment_reference", "booking", "amount", "status", "method", "gateway_payment_id", "payment_date")
    list_filter = ("status", "method", "payment_date")
    search_fields = ("payment_reference", "transaction_reference", "gateway_order_id", "gateway_payment_id", "booking__tracking_id", "booking__customer__email")
    readonly_fields = ("payment_reference", "created_at")

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(ShipmentStatusHistory)
class ShipmentStatusHistoryAdmin(admin.ModelAdmin):
    list_display = ("shipment", "previous_status", "new_status", "location", "updated_by", "created_at")
    list_filter = ("new_status", "created_at")
    readonly_fields = ("shipment", "previous_status", "new_status", "location", "remarks", "internal_notes", "updated_by", "created_at")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(Delivery)
admin.site.register(QuoteRequest)


@admin.register(City)
class CityAdmin(admin.ModelAdmin):
    search_fields = ("name",)
    list_display = ("name",)


@admin.register(CityRoute)
class CityRouteAdmin(admin.ModelAdmin):
    list_display = ("pickup_city", "delivery_city", "distance_km", "fixed_charge", "updated_at")
    list_filter = ("pickup_city", "delivery_city")
    search_fields = ("pickup_city__name", "delivery_city__name")


@admin.register(WeightRate)
class WeightRateAdmin(admin.ModelAdmin):
    list_display = ("min_weight", "max_weight", "extra_charge")


@admin.register(ShippingRate)
class ShippingRateAdmin(admin.ModelAdmin):
    list_display = ("base_charge", "per_km_rate", "per_kg_rate", "gst_enabled", "gst_percent", "updated_at")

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


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ("customer", "booking", "rating", "title", "is_published", "created_at")
    list_filter = ("rating", "is_published")
    search_fields = ("title", "comment", "customer__username")


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("ticket_number", "subject", "category", "status", "name", "email", "created_at")
    list_filter = ("status", "category")
    search_fields = ("ticket_number", "subject", "name", "email")


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "user", "action", "target_type", "target_id", "ip_address")
    list_filter = ("action", "target_type")
    readonly_fields = ("user", "action", "target_type", "target_id", "description", "ip_address", "created_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SiteSetting)
class SiteSettingAdmin(admin.ModelAdmin):
    list_display = ("company_name", "phone", "email", "updated_at")

    def has_add_permission(self, request):
        return not SiteSetting.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False
