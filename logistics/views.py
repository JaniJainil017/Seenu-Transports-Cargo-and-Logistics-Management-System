from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .forms import BookingForm, DeliveryForm, ProfileForm, QuoteRequestForm, RegistrationForm, ShipmentForm
from .models import Booking, CustomerProfile, Delivery, QuoteRequest, Shipment


def is_admin(user):
    return user.is_authenticated and user.is_staff


admin_required = user_passes_test(is_admin, login_url="login")


def home(request):
    return render(request, "home.html")


def info_page(request, page):
    return render(request, f"{page}.html")


def cargo_transportation(request):
    return render(request, "services/transportation.html")


def warehousing(request):
    return render(request, "services/warehousing.html")


def relocation(request):
    return render(request, "services/relocation.html")


def branches(request):
    return render(request, "branches.html")


def request_quote(request):
    initial_service = request.GET.get("service", "")
    if initial_service not in QuoteRequest.Service.values:
        initial_service = ""
    form = QuoteRequestForm(request.POST or None, initial={"service": initial_service})
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Your quotation request has been received.")
        return redirect("quote_request")
    return render(request, "quote_request.html", {"form": form})


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        CustomerProfile.objects.create(user=user, full_name=form.cleaned_data["full_name"], mobile_number=form.cleaned_data["mobile_number"])
        login(request, user)
        messages.success(request, "Your customer account is ready.")
        return redirect("dashboard")
    return render(request, "registration/register.html", {"form": form})


@login_required
def dashboard(request):
    if request.user.is_staff:
        return redirect("admin_dashboard")
    bookings = Booking.objects.filter(customer=request.user)
    return render(request, "dashboard.html", {"bookings": bookings[:5], "total": bookings.count(), "pending": bookings.filter(status="Pending").count(), "confirmed": bookings.filter(status="Booking Confirmed").count()})


@login_required
def create_booking(request):
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        booking = form.save(commit=False)
        booking.customer = request.user
        booking.save()
        messages.success(request, "Booking submitted. An administrator will review it shortly.")
        return redirect("booking_detail", pk=booking.pk)
    return render(request, "bookings/form.html", {"form": form})


@login_required
def booking_list(request):
    items = Booking.objects.all() if request.user.is_staff else Booking.objects.filter(customer=request.user)
    return render(request, "bookings/list.html", {"bookings": items})


@login_required
def booking_detail(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    if not request.user.is_staff and booking.customer_id != request.user.id:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied
    return render(request, "bookings/detail.html", {"booking": booking})


def track(request):
    booking = None
    form_error = ""
    tracking_id = request.GET.get("tracking_id", "").strip()
    if tracking_id:
        try:
            booking = Booking.objects.select_related("shipment", "delivery").get(tracking_id__iexact=tracking_id)
        except Booking.DoesNotExist:
            form_error = "We couldn't find that tracking ID. Check it and try again."
    return render(request, "track.html", {"booking": booking, "tracking_id": tracking_id, "form_error": form_error})


@login_required
def profile(request):
    profile_obj, _ = CustomerProfile.objects.get_or_create(user=request.user, defaults={"full_name": request.user.get_full_name() or request.user.username, "mobile_number": "0000000"})
    form = ProfileForm(request.POST or None, instance=profile_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("profile")
    return render(request, "profile.html", {"form": form})


@admin_required
def admin_dashboard(request):
    counts = Booking.objects.aggregate(total=Count("id"), pending=Count("id", filter=Q(status="Pending")), confirmed=Count("id", filter=Q(status="Booking Confirmed")), delivered=Count("id", filter=Q(shipment__current_status="Delivered")), cancelled=Count("id", filter=Q(status="Cancelled") | Q(shipment__current_status="Cancelled")))
    return render(request, "admin/dashboard.html", {"counts": counts, "recent": Booking.objects.select_related("customer")[:8]})


@admin_required
def customers(request):
    return render(request, "admin/customers.html", {"customers": CustomerProfile.objects.select_related("user").order_by("full_name")})


@admin_required
def manage_bookings(request):
    return render(request, "admin/bookings.html", {"bookings": Booking.objects.select_related("customer")})


@admin_required
def confirm_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING:
            booking.assign_tracking_id()
            booking.status = Booking.Status.CONFIRMED
            booking.save()
            Shipment.objects.get_or_create(booking=booking, defaults={"updated_by": request.user, "current_status": Shipment.Status.CONFIRMED})
            Delivery.objects.get_or_create(booking=booking)
            messages.success(request, f"Booking confirmed. Tracking ID: {booking.tracking_id}")
    return redirect("manage_bookings")


@admin_required
def reject_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING:
            booking.status = Booking.Status.REJECTED
            booking.save(update_fields=["status"])
            messages.info(request, "Booking rejected.")
    return redirect("manage_bookings")


@admin_required
def manage_shipments(request):
    shipments = Shipment.objects.select_related("booking", "booking__customer")
    selected = None
    form = None
    if request.method == "POST":
        selected = get_object_or_404(Shipment, pk=request.POST.get("shipment_id"))
        form = ShipmentForm(request.POST, instance=selected)
        if form.is_valid():
            shipment = form.save(commit=False)
            shipment.updated_by = request.user
            shipment.save()
            if shipment.current_status == Shipment.Status.DELIVERED:
                delivery, _ = Delivery.objects.get_or_create(booking=shipment.booking)
                delivery.delivery_status = "Delivered"
                delivery.delivery_date = timezone.localdate()
                delivery.receiver_name = shipment.booking.receiver_name
                delivery.save()
            messages.success(request, "Shipment status updated.")
            return redirect("manage_shipments")
    return render(request, "admin/shipments.html", {"shipments": shipments, "form": form})


@admin_required
def manage_deliveries(request):
    deliveries = Delivery.objects.select_related("booking", "booking__customer")
    if request.method == "POST":
        delivery = get_object_or_404(Delivery, pk=request.POST.get("delivery_id"))
        form = DeliveryForm(request.POST, instance=delivery)
        if form.is_valid():
            item = form.save()
            if item.delivery_status == "Delivered":
                shipment, _ = Shipment.objects.get_or_create(booking=item.booking)
                shipment.current_status = Shipment.Status.DELIVERED
                shipment.updated_by = request.user
                shipment.save()
            messages.success(request, "Delivery record updated.")
            return redirect("manage_deliveries")
    return render(request, "admin/deliveries.html", {"deliveries": deliveries, "form": DeliveryForm()})


@admin_required
def reports(request):
    counts = Booking.objects.aggregate(total=Count("id"), pending=Count("id", filter=Q(status="Pending")), confirmed=Count("id", filter=Q(status="Booking Confirmed")), delivered=Count("id", filter=Q(shipment__current_status="Delivered")), cancelled=Count("id", filter=Q(status="Cancelled") | Q(shipment__current_status="Cancelled")))
    return render(request, "admin/reports.html", {"counts": counts, "bookings": Booking.objects.select_related("customer")})
