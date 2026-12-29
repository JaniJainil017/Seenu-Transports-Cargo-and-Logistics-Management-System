from django.contrib import admin
from .models import Booking, CustomerProfile, Delivery, QuoteRequest, Shipment


@admin.register(CustomerProfile)
class CustomerProfileAdmin(admin.ModelAdmin):
    list_display = ("full_name", "mobile_number", "city", "user")
    search_fields = ("full_name", "mobile_number", "user__email")


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ("id", "tracking_id", "customer", "sender_name", "receiver_name", "status", "created_at")
    list_filter = ("status", "booking_date")
    search_fields = ("tracking_id", "sender_name", "receiver_name", "customer__username")


admin.site.register(Shipment)
admin.site.register(Delivery)
admin.site.register(QuoteRequest)
