import json
import logging
from datetime import date
from decimal import Decimal
from django.conf import settings

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.models import User
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from .forms import BookingForm, DeliveryForm, PaymentForm, PaymentMethodRequestForm, ProfileForm, QuoteRequestForm, RegistrationForm, ShipmentForm
from .models import Booking, CustomerProfile, Delivery, Payment, QuoteRequest, Shipment, ShipmentStatusHistory
from .services import create_tracking_qr, make_invoice_pdf, send_booking_notification
from .pricing import RouteLookupError, calculate_route_km, price_booking

logger = logging.getLogger(__name__)


def is_admin(user):
    return user.is_authenticated and user.is_staff


admin_required = user_passes_test(is_admin, login_url="login")


def _date_filter(value):
    try:
        return date.fromisoformat(value) if value else None
    except (TypeError, ValueError):
        return None


def _validated_dates(request, field_names):
    values, errors = {}, []
    for name in field_names:
        raw = request.GET.get(name, "").strip()
        parsed = _date_filter(raw)
        values[name] = parsed
        if raw and parsed is None:
            errors.append(f"{name.replace('_', ' ').title()} must be a valid date.")
    for first, second, label in (("from", "to", "booking date"), ("delivery_from", "delivery_to", "delivery date")):
        if first in values and second in values and values[first] and values[second] and values[first] > values[second]:
            errors.append(f"The start {label} must be on or before the end {label}.")
            values[first] = values[second] = None
    return values, errors


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)


def server_error(request):
    logger.error("Unhandled server error for path %s", request.path)
    return render(request, "errors/500.html", status=500)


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
    bookings = Booking.objects.filter(customer=request.user).select_related("shipment").prefetch_related("payments")
    return render(request, "dashboard.html", {"bookings": bookings[:5], "total": bookings.count(), "pending": bookings.filter(status=Booking.Status.PENDING).count(), "confirmed": bookings.filter(status=Booking.Status.CONFIRMED).count(), "payments": Payment.objects.filter(booking__customer=request.user)[:10]})


@login_required
def create_booking(request):
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        booking = form.save(commit=False)
        booking.customer = request.user
        booking.save()
        if settings.GOOGLE_MAPS_API_KEY:
            try:
                price_booking(booking, calculate_route_km(booking.pickup_address, booking.delivery_address))
            except RouteLookupError as exc:
                booking.delete()
                form.add_error(None, str(exc))
                return render(request, "bookings/form.html", {"form": form})
        send_booking_notification(booking, "submitted", "booking-created", "Booking received", "Booking request received", "Your shipment details were submitted and are waiting for staff review.")
        messages.success(request, "Booking submitted. An administrator will review it shortly.")
        return redirect("booking_detail", pk=booking.pk)
    return render(request, "bookings/form.html", {"form": form})


@login_required
def booking_list(request):
    items = Booking.objects.select_related("customer", "shipment")
    if not request.user.is_staff:
        items = items.filter(customer=request.user)
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "").strip()
    parcel_type = request.GET.get("parcel_type", "").strip()[:80]
    date_values, filter_errors = _validated_dates(request, ("from", "to", "delivery_from", "delivery_to"))
    start, end = date_values["from"], date_values["to"]
    delivery_start, delivery_end = date_values["delivery_from"], date_values["delivery_to"]
    if query:
        conditions = Q(tracking_id__icontains=query) | Q(sender_name__icontains=query) | Q(receiver_name__icontains=query) | Q(parcel_type__icontains=query)
        if request.user.is_staff and query.isdigit():
            conditions |= Q(pk=int(query))
        if request.user.is_staff:
            conditions |= Q(customer__username__icontains=query) | Q(customer__email__icontains=query) | Q(customer__customer_profile__full_name__icontains=query)
        items = items.filter(conditions)
    if status:
        if status in Booking.Status.values:
            items = items.filter(status=status)
        elif status in Shipment.Status.values:
            items = items.filter(shipment__current_status=status)
        else:
            filter_errors.append("Choose a valid shipment status.")
            status = ""
    if parcel_type:
        items = items.filter(parcel_type__icontains=parcel_type)
    if start:
        items = items.filter(booking_date__gte=start)
    if end:
        items = items.filter(booking_date__lte=end)
    if request.user.is_staff:
        if delivery_start:
            items = items.filter(delivery__delivery_date__gte=delivery_start)
        if delivery_end:
            items = items.filter(delivery__delivery_date__lte=delivery_end)
    order = request.GET.get("order")
    if order in {"oldest", "newest"}:
        items = items.order_by("created_at" if order == "oldest" else "-created_at")
    elif request.user.is_staff and order in {"delivery_oldest", "delivery_newest"}:
        items = items.order_by("delivery__delivery_date" if order == "delivery_oldest" else "-delivery__delivery_date")
    page = Paginator(items, 15).get_page(request.GET.get("page"))
    return render(request, "bookings/list.html", {"bookings": page, "page_obj": page, "query": query, "status_filter": status, "parcel_type_filter": parcel_type, "filter_errors": filter_errors})


@login_required
def booking_detail(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("customer", "shipment").prefetch_related("payments", "shipment__history"), pk=pk)
    if not request.user.is_staff and booking.customer_id != request.user.id:
        raise PermissionDenied
    history = [{"new_status": "Booking Created", "created_at": booking.created_at, "updated_by": None, "remarks": "Shipment details submitted."}]
    if hasattr(booking, "shipment"):
        history.extend(booking.shipment.history.all())
    payments = list(booking.payments.all())
    paid = sum((payment.amount for payment in payments if payment.status == Payment.Status.PAID), Decimal("0.00"))
    refunded = sum((payment.amount for payment in payments if payment.status == Payment.Status.REFUNDED), Decimal("0.00"))
    amount_due = max(booking.total_charge - paid + refunded, Decimal("0.00"))
    return render(request, "bookings/detail.html", {"booking": booking, "history": history, "amount_due": amount_due, "payment_method_form": PaymentMethodRequestForm()})


@login_required
def request_payment_method(request, pk):
    if request.method != "POST":
        return redirect("booking_detail", pk=pk)
    booking = get_object_or_404(Booking.objects.prefetch_related("payments"), pk=pk)
    if not request.user.is_staff and booking.customer_id != request.user.id:
        raise PermissionDenied
    if booking.status != Booking.Status.CONFIRMED or booking.total_charge <= 0:
        messages.error(request, "A payment option is available after staff confirms the booking and sets its charges.")
        return redirect("booking_detail", pk=booking.pk)
    form = PaymentMethodRequestForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Choose a valid payment option.")
        return redirect("booking_detail", pk=booking.pk)
    payments = list(booking.payments.all())
    paid = sum((payment.amount for payment in payments if payment.status == Payment.Status.PAID), Decimal("0.00"))
    refunded = sum((payment.amount for payment in payments if payment.status == Payment.Status.REFUNDED), Decimal("0.00"))
    amount_due = max(booking.total_charge - paid + refunded, Decimal("0.00"))
    if amount_due <= 0:
        messages.info(request, "This booking has no remaining balance.")
        return redirect("booking_detail", pk=booking.pk)
    pending = next((payment for payment in payments if payment.status == Payment.Status.PENDING), None)
    if pending:
        pending.amount = amount_due
        pending.method = form.cleaned_data["method"]
        pending.save(update_fields=["amount", "method"])
    else:
        Payment.objects.create(booking=booking, amount=amount_due, method=form.cleaned_data["method"], status=Payment.Status.PENDING)
    messages.info(request, "Payment option saved as pending. No money was collected; an online gateway is not connected yet.")
    return redirect("booking_detail", pk=booking.pk)


@login_required
def download_qr(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("shipment"), pk=pk)
    if not request.user.is_staff and booking.customer_id != request.user.id:
        raise PermissionDenied
    if not booking.tracking_id or not hasattr(booking, "shipment"):
        raise PermissionDenied("QR code is available after booking confirmation.")
    shipment = booking.shipment
    if not shipment.qr_code:
        create_tracking_qr(shipment)
    return FileResponse(shipment.qr_code.open("rb"), as_attachment=True, filename=f"{booking.tracking_id}.png")


@login_required
def download_invoice(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("customer"), pk=pk)
    if not request.user.is_staff and booking.customer_id != request.user.id:
        raise PermissionDenied
    if not booking.tracking_id:
        raise PermissionDenied("Invoice is available after booking confirmation.")
    booking.assign_invoice_number()
    if booking.invoice_number:
        booking.save(update_fields=["invoice_number", "invoice_date"])
    pdf = make_invoice_pdf(booking)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{booking.invoice_number}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response


def scan_qr(request):
    return render(request, "scan_qr.html")


def track(request):
    booking = None
    form_error = ""
    tracking_id = request.GET.get("tracking_id", "").strip()
    if tracking_id:
        try:
            booking = Booking.objects.select_related("shipment", "delivery").prefetch_related("shipment__history").get(tracking_id__iexact=tracking_id, status=Booking.Status.CONFIRMED)
        except Booking.DoesNotExist:
            form_error = "We couldn't find that tracking ID. Check it and try again."
    history = []
    if booking:
        history = [{"new_status": "Booking Created", "created_at": booking.created_at, "updated_by": None, "remarks": "Shipment request received."}]
        if hasattr(booking, "shipment"):
            history.extend(booking.shipment.history.all())
    return render(request, "track.html", {"booking": booking, "history": history, "tracking_id": tracking_id, "form_error": form_error})


@login_required
def profile(request):
    profile_obj, _ = CustomerProfile.objects.get_or_create(user=request.user, defaults={"full_name": request.user.get_full_name() or request.user.username, "mobile_number": ""})
    form = ProfileForm(request.POST or None, instance=profile_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Profile updated.")
        return redirect("profile")
    return render(request, "profile.html", {"form": form})


@admin_required
def admin_dashboard(request):
    date_values, filter_errors = _validated_dates(request, ("from", "to"))
    start, end = date_values["from"], date_values["to"]
    booking_query = Booking.objects.all()
    payment_query = Payment.objects.filter(status__in=(Payment.Status.PAID, Payment.Status.REFUNDED))
    if start:
        booking_query = booking_query.filter(booking_date__gte=start)
        payment_query = payment_query.filter(payment_date__date__gte=start)
    if end:
        booking_query = booking_query.filter(booking_date__lte=end)
        payment_query = payment_query.filter(payment_date__date__lte=end)
    counts = booking_query.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=Booking.Status.PENDING)),
        confirmed=Count("id", filter=Q(status=Booking.Status.CONFIRMED)),
        rejected=Count("id", filter=Q(status=Booking.Status.REJECTED)),
        in_transit=Count("id", filter=Q(shipment__current_status=Shipment.Status.IN_TRANSIT)),
        delivered=Count("id", filter=Q(shipment__current_status=Shipment.Status.DELIVERED)),
    )
    revenue = payment_query.aggregate(paid=Sum("amount", filter=Q(status=Payment.Status.PAID)), refunded=Sum("amount", filter=Q(status=Payment.Status.REFUNDED)))
    counts["actual_payment_revenue"] = (revenue["paid"] or Decimal("0.00")) - (revenue["refunded"] or Decimal("0.00"))
    month_rows = booking_query.annotate(month=TruncMonth("booking_date")).values("month").annotate(total=Count("id"))
    month_counts = {row["month"].strftime("%Y-%m"): row["total"] for row in month_rows if row["month"]}
    today = timezone.localdate()
    month_keys = []
    for offset in range(11, -1, -1):
        index = today.year * 12 + today.month - 1 - offset
        month_keys.append(date(index // 12, index % 12 + 1, 1).strftime("%Y-%m"))
    revenue_rows = payment_query.annotate(month=TruncMonth("payment_date")).values("month").annotate(paid=Sum("amount", filter=Q(status=Payment.Status.PAID)), refunded=Sum("amount", filter=Q(status=Payment.Status.REFUNDED)))
    month_revenue = {row["month"].strftime("%Y-%m"): float((row["paid"] or 0) - (row["refunded"] or 0)) for row in revenue_rows if row["month"]}
    status_rows = Shipment.objects.values("current_status").annotate(total=Count("id")).order_by("current_status")
    status_labels = [row["current_status"] for row in status_rows]
    status_values = [row["total"] for row in status_rows]
    context = {
        "counts": counts,
        "recent": booking_query.select_related("customer")[:8],
        "recent_updates": ShipmentStatusHistory.objects.select_related("shipment__booking", "updated_by")[:8],
        "month_labels": json.dumps(month_keys),
        "monthly_bookings": json.dumps([month_counts.get(key, 0) for key in month_keys]),
        "monthly_revenue": json.dumps([month_revenue.get(key, 0) for key in month_keys]),
        "status_labels": json.dumps(status_labels),
        "status_values": json.dumps(status_values),
        "has_shipments": bool(status_labels),
        "has_bookings": booking_query.exists(),
        "has_payments": payment_query.exists(),
        "date_from": request.GET.get("from", ""),
        "date_to": request.GET.get("to", ""),
        "filter_errors": filter_errors,
    }
    return render(request, "admin/dashboard.html", context)


@admin_required
def customers(request):
    return render(request, "admin/customers.html", {"customers": CustomerProfile.objects.select_related("user").order_by("full_name")})


@admin_required
def manage_bookings(request):
    items = Booking.objects.select_related("customer")
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "").strip()
    date_values, filter_errors = _validated_dates(request, ("from", "to", "delivery_from", "delivery_to"))
    start, end = date_values["from"], date_values["to"]
    delivery_start, delivery_end = date_values["delivery_from"], date_values["delivery_to"]
    if query:
        matches = Q(tracking_id__icontains=query) | Q(sender_name__icontains=query) | Q(receiver_name__icontains=query) | Q(customer__username__icontains=query) | Q(customer__email__icontains=query) | Q(customer__customer_profile__full_name__icontains=query)
        if query.isdigit():
            matches |= Q(pk=int(query))
        items = items.filter(matches)
    if status in Booking.Status.values:
        items = items.filter(status=status)
    if start:
        items = items.filter(booking_date__gte=start)
    if end:
        items = items.filter(booking_date__lte=end)
    if delivery_start:
        items = items.filter(delivery__delivery_date__gte=delivery_start)
    if delivery_end:
        items = items.filter(delivery__delivery_date__lte=delivery_end)
    ordering = "created_at" if request.GET.get("order") == "oldest" else "-created_at"
    page = Paginator(items.order_by(ordering), 15).get_page(request.GET.get("page"))
    if status and status not in Booking.Status.values:
        filter_errors.append("Choose a valid booking status.")
        status = ""
    return render(request, "admin/bookings.html", {"bookings": page, "page_obj": page, "query": query, "status_filter": status, "booking_statuses": Booking.Status.choices, "filter_errors": filter_errors})


@admin_required
def confirm_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING:
            booking.assign_tracking_id()
            booking.assign_invoice_number()
            booking.status = Booking.Status.CONFIRMED
            booking.save(update_fields=["tracking_id", "invoice_number", "invoice_date", "status"])
            Shipment.objects.get_or_create(booking=booking, defaults={"updated_by": request.user, "current_status": Shipment.Status.CONFIRMED})
            Delivery.objects.get_or_create(booking=booking)
            shipment = booking.shipment
            ShipmentStatusHistory.objects.get_or_create(shipment=shipment, new_status=Shipment.Status.CONFIRMED, defaults={"previous_status": "", "updated_by": request.user, "remarks": "Booking confirmed."})
            try:
                create_tracking_qr(shipment)
            except Exception:
                logger.exception("Could not create tracking QR for booking %s", booking.pk)
            send_booking_notification(booking, "confirmed", "booking-confirmed", "Booking confirmed", "Your booking is confirmed", "Your shipment is now confirmed. Use the tracking information below for updates.")
            messages.success(request, f"Booking confirmed. Tracking ID: {booking.tracking_id}")
    return redirect("manage_bookings")


@admin_required
def reject_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING:
            booking.status = Booking.Status.REJECTED
            booking.save(update_fields=["status"])
            send_booking_notification(booking, "rejected", "booking-rejected", "Booking update", "Booking request not accepted", "Your booking request was rejected. Please contact the transport team if you need more information.")
            messages.info(request, "Booking rejected.")
    return redirect("manage_bookings")


@admin_required
def manage_shipments(request):
    shipments = list(Shipment.objects.select_related("booking", "booking__customer"))
    selected = None
    form = None
    if request.method == "POST":
        selected = get_object_or_404(Shipment, pk=request.POST.get("shipment_id"))
        previous_status = selected.current_status
        form = ShipmentForm(request.POST, instance=selected)
        if form.is_valid():
            shipment = form.save(commit=False)
            shipment.updated_by = request.user
            shipment.save()
            if shipment.current_status != previous_status:
                history = ShipmentStatusHistory.objects.create(shipment=shipment, previous_status=previous_status, new_status=shipment.current_status, remarks=shipment.status_description, internal_notes=shipment.internal_notes, updated_by=request.user)
                send_booking_notification(shipment.booking, "shipment", f"shipment-history-{history.pk}", "Shipment status updated", "Shipment status update", f"Your shipment status is now {shipment.current_status}. {shipment.status_description}")
            if shipment.current_status == Shipment.Status.DELIVERED:
                delivery, _ = Delivery.objects.get_or_create(booking=shipment.booking)
                newly_delivered = delivery.delivery_status != "Delivered"
                delivery.delivery_status = "Delivered"
                delivery.delivery_date = timezone.localdate()
                delivery.receiver_name = shipment.booking.receiver_name
                delivery.save()
                if newly_delivered:
                    send_booking_notification(shipment.booking, "delivered", f"delivered-{shipment.pk}", "Parcel delivered", "Delivery confirmed", "The shipment is marked as delivered.")
            messages.success(request, "Shipment status updated.")
            return redirect("manage_shipments")
    shipment_forms = [(shipment, form if selected and shipment.pk == selected.pk else ShipmentForm(instance=shipment)) for shipment in shipments]
    return render(request, "admin/shipments.html", {"shipment_forms": shipment_forms})


@admin_required
def manage_deliveries(request):
    deliveries = list(Delivery.objects.select_related("booking", "booking__customer"))
    selected = None
    form = None
    if request.method == "POST":
        selected = get_object_or_404(Delivery, pk=request.POST.get("delivery_id"))
        previous_status = selected.delivery_status
        form = DeliveryForm(request.POST, instance=selected)
        if form.is_valid():
            item = form.save()
            if item.delivery_status == "Delivered":
                shipment, _ = Shipment.objects.get_or_create(booking=item.booking)
                previous_shipment_status = shipment.current_status
                shipment.current_status = Shipment.Status.DELIVERED
                shipment.updated_by = request.user
                shipment.save()
                if previous_status != "Delivered":
                    history = ShipmentStatusHistory.objects.create(shipment=shipment, previous_status=previous_shipment_status, new_status=Shipment.Status.DELIVERED, remarks=f"Delivered to {item.receiver_name}.", updated_by=request.user)
                    send_booking_notification(item.booking, "delivered", f"delivery-{history.pk}", "Parcel delivered", "Delivery confirmed", "The shipment is marked as delivered.")
            messages.success(request, "Delivery record updated.")
            return redirect("manage_deliveries")
    delivery_forms = [(delivery, form if selected and delivery.pk == selected.pk else DeliveryForm(instance=delivery)) for delivery in deliveries]
    return render(request, "admin/deliveries.html", {"delivery_forms": delivery_forms})


@admin_required
def reports(request):
    counts = Booking.objects.aggregate(total=Count("id"), pending=Count("id", filter=Q(status="Pending")), confirmed=Count("id", filter=Q(status="Booking Confirmed")), delivered=Count("id", filter=Q(shipment__current_status="Delivered")), cancelled=Count("id", filter=Q(status="Cancelled") | Q(shipment__current_status="Cancelled")))
    return render(request, "admin/reports.html", {"counts": counts, "bookings": Booking.objects.select_related("customer")})


@admin_required
def manage_payments(request):
    payment_id = request.POST.get("payment_id") or request.GET.get("payment_id")
    selected_payment = get_object_or_404(Payment, pk=payment_id) if payment_id else None
    booking_id = request.POST.get("booking_id") or request.GET.get("booking_id")
    booking = selected_payment.booking if selected_payment else (get_object_or_404(Booking, pk=booking_id) if booking_id else None)
    form = PaymentForm(request.POST or None, instance=selected_payment, booking=booking)
    if request.method == "POST" and booking and form.is_valid():
        payment = form.save(commit=False)
        payment.booking = booking
        payment.recorded_by = request.user
        payment.save()
        messages.success(request, f"Payment {payment.payment_reference} updated.")
        return redirect("manage_payments")
    return render(request, "admin/payments.html", {"form": form, "selected_booking": booking, "selected_payment": selected_payment, "payments": Payment.objects.select_related("booking", "recorded_by")[:100], "bookings": Booking.objects.exclude(status=Booking.Status.PENDING)[:100]})
