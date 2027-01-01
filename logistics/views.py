import json
import logging
from decimal import Decimal

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import FileResponse, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .admin_views import _confirm_booking_helper, _validated_dates
from .forms import (
    BookingForm, FeedbackForm, PaymentMethodRequestForm, ProfileForm,
    QuoteRequestForm, RegistrationForm, SupportTicketForm, UPITransactionForm,
)
from .models import (
    Booking, Branch, CustomerProfile, Feedback, Payment, QuoteRequest,
    Shipment, ShipmentStatusHistory, ShippingRate, SupportTicket,
)
from .permissions import is_admin, is_ops_user, is_staff_member
from .pricing import (
    RouteLookupError, calculate_osrm_route, compute_price_breakdown,
    geocode_address, lookup_city_route, price_booking,
)
from .razorpay_service import (
    RazorpayError, create_razorpay_order, is_razorpay_configured,
    verify_razorpay_signature, verify_webhook_signature,
)
from .services import (
    create_tracking_qr, log_activity, make_invoice_pdf,
    make_payment_receipt_pdf, make_upi_qr_data_uri, send_account_email,
    send_booking_notification,
)

logger = logging.getLogger(__name__)


def permission_denied(request, exception=None):
    return render(request, "errors/403.html", status=403)


def page_not_found(request, exception=None):
    return render(request, "errors/404.html", status=404)


def server_error(request):
    logger.error("Unhandled server error for path %s", request.path)
    return render(request, "errors/500.html", status=500)


def home(request):
    reviews = Feedback.objects.filter(is_published=True).select_related("customer")[:6]
    return render(request, "home.html", {"reviews": reviews})


def info_page(request, page):
    context = {}
    if page == "contact":
        context["ticket_form"] = SupportTicketForm(user=request.user if request.user.is_authenticated else None)
    return render(request, f"{page}.html", context)


def cargo_transportation(request):
    return render(request, "services/transportation.html")


def warehousing(request):
    return render(request, "services/warehousing.html")


def relocation(request):
    return render(request, "services/relocation.html")


def branches(request):
    active_branches = Branch.objects.filter(is_active=True)
    return render(request, "branches.html", {"branches": active_branches})


def request_quote(request):
    initial_service = request.GET.get("service", "")
    if initial_service not in QuoteRequest.Service.values:
        initial_service = ""
    form = QuoteRequestForm(request.POST or None, initial={"service": initial_service})
    if request.method == "POST" and form.is_valid():
        quote = form.save()
        log_activity(request, "quote_requested", "QuoteRequest", quote.pk, f"{quote.service} by {quote.name}")
        messages.success(request, "Your quotation request has been received.")
        return redirect("quote_request")
    return render(request, "quote_request.html", {"form": form})


def register(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    form = RegistrationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        full_name = form.cleaned_data["full_name"].strip()
        parts = full_name.split(" ", 1)
        user.first_name = parts[0]
        user.last_name = parts[1] if len(parts) > 1 else ""
        user.email = form.cleaned_data["email"].strip().lower()
        user.save(update_fields=["first_name", "last_name", "email"])
        CustomerProfile.objects.create(
            user=user,
            full_name=full_name,
            mobile_number=form.cleaned_data["mobile_number"],
        )
        send_account_email(
            recipient=user.email,
            subject="Welcome to Seenu Transports",
            heading="Your account is ready",
            message="Thank you for registering with Seenu Transports. You can now book parcels online, calculate shipping charges, make secure payments, and track every shipment.",
            recipient_name=full_name,
            cta_url=settings.PUBLIC_BASE_URL.rstrip("/") + "/dashboard/",
            cta_label="Open your dashboard",
        )
        log_activity(user, "customer_registered", "User", user.pk, user.username)
        login(request, user)
        messages.success(request, "Your customer account is ready.")
        return redirect("dashboard")
    return render(request, "registration/register.html", {"form": form})


@login_required
def dashboard(request):
    if is_admin(request.user):
        return redirect("admin_dashboard")
    if is_staff_member(request.user):
        return redirect("staff_dashboard")
    bookings = Booking.objects.filter(customer=request.user).select_related("shipment").prefetch_related("payments")
    shipments = Shipment.objects.filter(booking__customer=request.user).select_related("booking")
    return render(request, "dashboard.html", {
        "bookings": bookings[:6],
        "total": bookings.count(),
        "pending": bookings.filter(status=Booking.Status.PENDING).count(),
        "confirmed": bookings.filter(status=Booking.Status.CONFIRMED).count(),
        "delivered": shipments.filter(current_status=Shipment.Status.DELIVERED).count(),
        "payments": Payment.objects.filter(booking__customer=request.user).select_related("booking")[:10],
        "tickets": SupportTicket.objects.filter(customer=request.user)[:5],
    })


@login_required
def customer_shipments(request):
    shipments = Shipment.objects.filter(booking__customer=request.user).select_related("booking", "booking__delivery").order_by("-updated_at")
    page = Paginator(shipments, 15).get_page(request.GET.get("page"))
    return render(request, "bookings/shipment_history.html", {"shipments": page, "page_obj": page})


def _resolve_osrm_for_booking(pickup_address, pickup_city, delivery_address, delivery_city):
    """Best-effort free Nominatim + OSRM lookup without breaking fixed city routes."""
    try:
        origin = geocode_address(pickup_address, pickup_city)
        dest = geocode_address(delivery_address, delivery_city)
        return calculate_osrm_route(origin["lat"], origin["lng"], dest["lat"], dest["lng"])
    except RouteLookupError as exc:
        logger.info("OSRM lookup skipped/failed (%s -> %s): %s", pickup_city, delivery_city, exc)
        return None


@login_required
@require_POST
def estimate_route_api(request):
    """JSON endpoint returning OSRM distance, route geometry, and server-validated charge breakdown."""
    pickup_address = request.POST.get("pickup_address", "").strip()
    pickup_city = request.POST.get("pickup_city", "").strip()
    delivery_address = request.POST.get("delivery_address", "").strip()
    delivery_city = request.POST.get("delivery_city", "").strip()
    parcel_type = request.POST.get("parcel_type", "Box").strip()
    raw_weight = request.POST.get("parcel_weight", "1").strip()

    try:
        weight = Decimal(raw_weight)
        if not weight.is_finite() or weight <= 0:
            raise ValueError
    except (ArithmeticError, ValueError):
        return JsonResponse({"ok": False, "error": "Enter a valid parcel weight greater than 0 kg."}, status=400)

    if not pickup_city or not delivery_city:
        return JsonResponse({"ok": False, "error": "Enter both pickup and delivery cities to calculate distance."}, status=400)

    city_route = lookup_city_route(pickup_city, delivery_city)
    osrm_route = None
    osrm_error = ""
    if pickup_address or delivery_address or not city_route:
        try:
            origin = geocode_address(pickup_address, pickup_city)
            dest = geocode_address(delivery_address, delivery_city)
            osrm_route = calculate_osrm_route(origin["lat"], origin["lng"], dest["lat"], dest["lng"])
        except RouteLookupError as exc:
            osrm_error = str(exc)

    if not city_route and not osrm_route:
        return JsonResponse({"ok": False, "error": osrm_error or "Could not calculate route distance. Please check addresses."}, status=400)

    try:
        breakdown = compute_price_breakdown(weight, parcel_type, city_route=city_route, osrm_route=osrm_route)
    except RouteLookupError as exc:
        return JsonResponse({"ok": False, "error": str(exc)}, status=400)

    data = {
        "ok": True,
        "distance_km": str(breakdown["distance_km"]),
        "distance_source": breakdown["distance_source"],
        "duration_minutes": breakdown["duration_minutes"],
        "base_charge": f"{breakdown['base_charge']:.2f}",
        "distance_charge": f"{breakdown['distance_charge']:.2f}",
        "weight_charge": f"{breakdown['weight_charge']:.2f}",
        "parcel_type_charge": f"{breakdown['parcel_type_charge']:.2f}",
        "shipping_charge": f"{breakdown['shipping_charge']:.2f}",
        "gst_enabled": breakdown["gst_enabled"],
        "gst_percent": f"{breakdown['gst_percent']:.2f}",
        "gst_amount": f"{breakdown['gst_amount']:.2f}",
        "total_charge": f"{breakdown['total_charge']:.2f}",
        "estimated_delivery_date": breakdown["estimated_delivery_date"].strftime("%d %b %Y"),
        "route": None,
        "warning": osrm_error if city_route and osrm_error else "",
    }
    if osrm_route:
        data["route"] = {
            "pickup": [float(osrm_route["pickup_lat"]), float(osrm_route["pickup_lng"])],
            "delivery": [float(osrm_route["delivery_lat"]), float(osrm_route["delivery_lng"])],
            "geometry": osrm_route["geometry"],
        }
    return JsonResponse(data)


@login_required
def create_booking(request):
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        booking = form.save(commit=False)
        booking.customer = request.user

        city_route = lookup_city_route(booking.pickup_city, booking.delivery_city)
        osrm_route = None
        rate = ShippingRate.current()
        if not city_route and rate.use_osrm_distance_pricing:
            osrm_route = _resolve_osrm_for_booking(
                booking.pickup_address, booking.pickup_city,
                booking.delivery_address, booking.delivery_city,
            )

        if city_route or osrm_route:
            try:
                price_booking(booking, city_route=city_route, osrm_route=osrm_route)
            except RouteLookupError as exc:
                form.add_error(None, str(exc))
                return render(request, "bookings/form.html", {"form": form})

        booking.save()
        # Attach optional OSRM map coordinates for city routes when available
        if city_route and not booking.pickup_latitude and request.POST.get("pickup_lat") and request.POST.get("delivery_lat"):
            try:
                booking.pickup_latitude = Decimal(request.POST["pickup_lat"]).quantize(Decimal("0.000001"))
                booking.pickup_longitude = Decimal(request.POST["pickup_lng"]).quantize(Decimal("0.000001"))
                booking.delivery_latitude = Decimal(request.POST["delivery_lat"]).quantize(Decimal("0.000001"))
                booking.delivery_longitude = Decimal(request.POST["delivery_lng"]).quantize(Decimal("0.000001"))
                if request.POST.get("duration_minutes"):
                    booking.estimated_duration_minutes = int(request.POST["duration_minutes"])
                if request.POST.get("route_geometry"):
                    pts = json.loads(request.POST["route_geometry"])
                    if isinstance(pts, list):
                        booking.route_geometry = json.dumps(pts[:150])
                booking.save(update_fields=[
                    "pickup_latitude", "pickup_longitude", "delivery_latitude",
                    "delivery_longitude", "estimated_duration_minutes", "route_geometry",
                ])
            except Exception:
                pass

        send_booking_notification(
            booking, "submitted", "booking-created",
            "Booking received - Seenu Transports",
            "Booking request received",
            "Your shipment details were submitted and are ready for payment or staff review.",
        )
        log_activity(request, "booking_created", "Booking", booking.pk, f"{booking.pickup_city} -> {booking.delivery_city}")
        messages.success(request, "Booking submitted successfully.")
        return redirect("booking_detail", pk=booking.pk)
    return render(request, "bookings/form.html", {"form": form})


@login_required
def edit_booking(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    if not is_admin(request.user) and booking.customer_id != request.user.id:
        raise PermissionDenied
    if not booking.can_customer_modify and not is_admin(request.user):
        messages.error(request, "This booking can no longer be modified after confirmation or payment.")
        return redirect("booking_detail", pk=pk)

    form = BookingForm(request.POST or None, instance=booking)
    if request.method == "POST" and form.is_valid():
        updated = form.save(commit=False)
        city_route = lookup_city_route(updated.pickup_city, updated.delivery_city)
        osrm_route = None
        if not city_route and ShippingRate.current().use_osrm_distance_pricing:
            osrm_route = _resolve_osrm_for_booking(
                updated.pickup_address, updated.pickup_city,
                updated.delivery_address, updated.delivery_city,
            )
        if city_route or osrm_route:
            try:
                price_booking(updated, city_route=city_route, osrm_route=osrm_route)
            except RouteLookupError as exc:
                form.add_error(None, str(exc))
                return render(request, "bookings/form.html", {"form": form, "editing": True, "booking": booking})
        updated.save()
        log_activity(request, "booking_modified", "Booking", updated.pk, "Booking details updated")
        messages.success(request, "Booking details updated.")
        return redirect("booking_detail", pk=updated.pk)
    return render(request, "bookings/form.html", {"form": form, "editing": True, "booking": booking})


@login_required
@require_POST
def cancel_booking(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("shipment"), pk=pk)
    if not is_admin(request.user) and booking.customer_id != request.user.id:
        raise PermissionDenied
    if not is_admin(request.user) and not booking.can_customer_cancel:
        messages.error(request, "This shipment has already been picked up and cannot be cancelled online.")
        return redirect("booking_detail", pk=pk)
    if booking.status == Booking.Status.CANCELLED:
        messages.info(request, "This booking is already cancelled.")
        return redirect("booking_detail", pk=pk)

    reason = request.POST.get("cancellation_reason", "").strip() or "Cancelled by customer."
    with transaction.atomic():
        booking.status = Booking.Status.CANCELLED
        booking.cancellation_reason = reason
        booking.cancelled_at = timezone.now()
        booking.save(update_fields=["status", "cancellation_reason", "cancelled_at"])
        if hasattr(booking, "shipment"):
            shipment = booking.shipment
            prev_status = shipment.current_status
            shipment.current_status = Shipment.Status.CANCELLED
            shipment.status_description = reason
            shipment.updated_by = request.user
            shipment.save(update_fields=["current_status", "status_description", "updated_by", "updated_at"])
            ShipmentStatusHistory.objects.create(
                shipment=shipment,
                previous_status=prev_status,
                new_status=Shipment.Status.CANCELLED,
                location=shipment.public_location or booking.pickup_city,
                remarks=reason,
                updated_by=request.user,
            )
    send_booking_notification(
        booking, "cancelled", f"cancelled-{booking.pk}",
        "Booking cancelled - Seenu Transports",
        "Your booking has been cancelled",
        f"Booking #{booking.pk} has been cancelled. Reason: {reason}",
    )
    log_activity(request, "booking_cancelled", "Booking", booking.pk, reason)
    messages.info(request, f"Booking #{booking.pk} has been cancelled.")
    return redirect("booking_detail", pk=pk)


@login_required
def booking_list(request):
    items = Booking.objects.select_related("customer", "shipment").prefetch_related("payments")
    if is_admin(request.user):
        pass
    elif is_staff_member(request.user):
        items = items.filter(assigned_staff=request.user)
    else:
        items = items.filter(customer=request.user)

    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "").strip()
    payment_status = request.GET.get("payment_status", "").strip()
    parcel_type = request.GET.get("parcel_type", "").strip()[:80]
    date_values, filter_errors = _validated_dates(request, ("from", "to", "delivery_from", "delivery_to"))
    start, end = date_values["from"], date_values["to"]
    delivery_start, delivery_end = date_values["delivery_from"], date_values["delivery_to"]

    if query:
        conditions = (
            Q(tracking_id__icontains=query) | Q(sender_name__icontains=query)
            | Q(sender_mobile__icontains=query) | Q(receiver_name__icontains=query)
            | Q(receiver_mobile__icontains=query) | Q(parcel_type__icontains=query)
        )
        if query.isdigit():
            conditions |= Q(pk=int(query))
        if is_ops_user(request.user):
            conditions |= (
                Q(customer__username__icontains=query) | Q(customer__email__icontains=query)
                | Q(customer__customer_profile__full_name__icontains=query)
                | Q(customer__customer_profile__mobile_number__icontains=query)
            )
        items = items.filter(conditions)
    if status:
        if status in Booking.Status.values:
            items = items.filter(status=status)
        elif status in Shipment.Status.values:
            items = items.filter(shipment__current_status=status)
        else:
            filter_errors.append("Choose a valid shipment status.")
            status = ""
    if payment_status in Payment.Status.values:
        items = items.filter(payments__status=payment_status).distinct()
    if parcel_type:
        items = items.filter(parcel_type__icontains=parcel_type)
    if start:
        items = items.filter(booking_date__gte=start)
    if end:
        items = items.filter(booking_date__lte=end)
    if is_ops_user(request.user):
        if delivery_start:
            items = items.filter(delivery__delivery_date__gte=delivery_start)
        if delivery_end:
            items = items.filter(delivery__delivery_date__lte=delivery_end)

    order = request.GET.get("order")
    if order in {"oldest", "newest"}:
        items = items.order_by("created_at" if order == "oldest" else "-created_at")
    elif is_ops_user(request.user) and order in {"delivery_oldest", "delivery_newest"}:
        items = items.order_by("delivery__delivery_date" if order == "delivery_oldest" else "-delivery__delivery_date")

    page = Paginator(items, 15).get_page(request.GET.get("page"))
    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "bookings/list.html", {
        "bookings": page,
        "page_obj": page,
        "query": query,
        "status_filter": status,
        "payment_status_filter": payment_status,
        "parcel_type_filter": parcel_type,
        "filter_errors": filter_errors,
        "querystring": query_params.urlencode(),
    })


@login_required
def booking_detail(request, pk):
    booking = get_object_or_404(
        Booking.objects.select_related("customer", "shipment", "delivery", "assigned_staff").prefetch_related("payments", "shipment__history"),
        pk=pk,
    )
    allowed = (
        is_admin(request.user)
        or booking.customer_id == request.user.id
        or (is_staff_member(request.user) and booking.assigned_staff_id == request.user.id)
    )
    if not allowed:
        raise PermissionDenied
    history = [{"new_status": "Booking Created", "created_at": booking.created_at, "updated_by": None, "remarks": "Shipment details submitted.", "location": booking.pickup_city}]
    if hasattr(booking, "shipment"):
        history.extend(booking.shipment.history.all())
    payments = list(booking.payments.all())
    paid = sum((p.amount for p in payments if p.status in {Payment.Status.PAID, Payment.Status.SUCCESSFUL}), Decimal("0.00"))
    refunded = sum((p.amount for p in payments if p.status == Payment.Status.REFUNDED), Decimal("0.00"))
    amount_due = max(booking.total_charge - paid + refunded, Decimal("0.00"))
    pending_upi = next((p for p in payments if p.method == Payment.Method.UPI and p.status == Payment.Status.VERIFICATION_PENDING), None)
    cod_payment_pending = any(p.method == Payment.Method.COD and p.status == Payment.Status.PENDING for p in payments)
    return render(request, "bookings/detail.html", {
        "booking": booking,
        "history": history,
        "amount_due": amount_due,
        "pending_upi": pending_upi,
        "cod_payment_pending": cod_payment_pending,
        "route_geometry": (booking.shipment.route_geometry if hasattr(booking, "shipment") and booking.shipment.route_geometry else booking.route_geometry),
    })


@login_required
def payment_page(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    if not is_admin(request.user) and booking.customer_id != request.user.id:
        raise PermissionDenied
    if booking.total_charge <= 0:
        messages.error(request, "The final shipping amount must be set before payment.")
        return redirect("booking_detail", pk=pk)
    if booking.status != Booking.Status.PENDING:
        messages.info(request, "This booking is not waiting for payment selection.")
        return redirect("booking_detail", pk=pk)

    selection_form = PaymentMethodRequestForm()
    upi_form = UPITransactionForm()
    show_upi = request.method == "POST" and (request.POST.get("method") == Payment.Method.UPI or request.POST.get("action") == "submit_upi")
    razorpay_order = None
    razorpay_error = ""

    if request.method == "POST" and request.POST.get("action") == "submit_upi":
        upi_form = UPITransactionForm(request.POST)
        if not settings.UPI_VPA:
            messages.error(request, "UPI payment is not configured. Ask the transport administrator to set the UPI ID.")
        elif upi_form.is_valid():
            transaction_id = upi_form.cleaned_data["upi_transaction_id"].strip()
            with transaction.atomic():
                locked_qs = Booking.objects.select_for_update().filter(pk=pk)
                if not is_admin(request.user):
                    locked_qs = locked_qs.filter(customer=request.user)
                locked_booking = get_object_or_404(locked_qs)
                already_pending = locked_booking.payments.filter(method=Payment.Method.UPI, status=Payment.Status.VERIFICATION_PENDING).exists()
                if locked_booking.status != Booking.Status.PENDING or already_pending:
                    messages.info(request, "A UPI verification request already exists or this booking is no longer awaiting payment.")
                    return redirect("booking_detail", pk=pk)
                try:
                    Payment.objects.create(
                        booking=locked_booking,
                        amount=locked_booking.total_charge,
                        method=Payment.Method.UPI,
                        status=Payment.Status.VERIFICATION_PENDING,
                        transaction_reference=transaction_id,
                        upi_transaction_id=transaction_id,
                    )
                except IntegrityError:
                    upi_form.add_error("upi_transaction_id", "This UPI transaction ID has already been submitted.")
                else:
                    log_activity(request, "upi_submitted", "Booking", locked_booking.pk, transaction_id)
                    messages.success(request, "UPI transaction submitted for admin verification. Booking is not confirmed yet.")
                    return redirect("booking_detail", pk=pk)
            show_upi = True

    if request.method == "POST" and request.POST.get("action") != "submit_upi":
        selection_form = PaymentMethodRequestForm(request.POST)
        if selection_form.is_valid():
            selected_method = selection_form.cleaned_data["method"]
            if selected_method == Payment.Method.RAZORPAY:
                if not is_razorpay_configured():
                    razorpay_error = "Razorpay Test Mode keys are not configured yet. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env, or choose UPI / Cash on Delivery."
                elif booking.payment_received:
                    messages.info(request, "Payment has already been received for this booking.")
                    return redirect("booking_detail", pk=pk)
                else:
                    try:
                        order = create_razorpay_order(booking, booking.total_charge)
                        Payment.objects.create(
                            booking=booking,
                            amount=booking.total_charge,
                            method=Payment.Method.RAZORPAY,
                            status=Payment.Status.PENDING,
                            gateway_order_id=order["id"],
                        )
                        razorpay_order = order
                    except RazorpayError as exc:
                        razorpay_error = str(exc)
            elif selected_method == Payment.Method.UPI:
                if not settings.UPI_VPA:
                    messages.error(request, "UPI payment is not configured yet. Ask the transport administrator to set the UPI ID.")
                else:
                    show_upi = True
            elif selected_method == Payment.Method.COD:
                with transaction.atomic():
                    locked_qs = Booking.objects.select_for_update().filter(pk=pk)
                    if not is_admin(request.user):
                        locked_qs = locked_qs.filter(customer=request.user)
                    locked_booking = get_object_or_404(locked_qs)
                    if locked_booking.status != Booking.Status.PENDING:
                        messages.info(request, "This booking has already been processed.")
                        return redirect("booking_detail", pk=pk)
                    if locked_booking.payments.filter(method=Payment.Method.UPI, status=Payment.Status.VERIFICATION_PENDING).exists():
                        messages.error(request, "A UPI payment is already waiting for admin verification.")
                        return redirect("booking_detail", pk=pk)
                    if locked_booking.payments.filter(method=Payment.Method.COD).exists():
                        messages.error(request, "Cash on Delivery was already selected for this booking.")
                        return redirect("booking_detail", pk=pk)
                    locked_booking.payments.filter(status=Payment.Status.PENDING).exclude(method=Payment.Method.COD).update(status=Payment.Status.FAILED)
                    Payment.objects.create(booking=locked_booking, amount=locked_booking.total_charge, method=Payment.Method.COD, status=Payment.Status.PENDING)
                    confirmed = _confirm_booking_helper(locked_booking, None)
                if confirmed:
                    log_activity(request, "cod_selected", "Booking", locked_booking.pk, f"INR {locked_booking.total_charge}")
                    messages.success(request, "Cash on Delivery selected. Booking confirmed; staff will collect payment at delivery.")
                return redirect("booking_detail", pk=pk)

    pending_upi = booking.payments.filter(method=Payment.Method.UPI, status=Payment.Status.VERIFICATION_PENDING).first()
    qr_data_uri = ""
    if show_upi and settings.UPI_VPA:
        qr_data_uri = make_upi_qr_data_uri(settings.UPI_VPA, settings.UPI_PAYEE_NAME, booking.total_charge, booking.pk)
    return render(request, "bookings/payment.html", {
        "booking": booking,
        "selection_form": selection_form,
        "upi_form": upi_form,
        "show_upi": show_upi,
        "upi_qr_data_uri": qr_data_uri,
        "upi_vpa": settings.UPI_VPA,
        "upi_payee_name": settings.UPI_PAYEE_NAME,
        "pending_upi": pending_upi,
        "razorpay_order": razorpay_order,
        "razorpay_key_id": settings.RAZORPAY_KEY_ID,
        "razorpay_error": razorpay_error,
        "razorpay_enabled": is_razorpay_configured(),
    })


@login_required
@require_POST
def razorpay_verify(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    if not is_admin(request.user) and booking.customer_id != request.user.id:
        raise PermissionDenied

    order_id = request.POST.get("razorpay_order_id", "").strip()
    payment_id = request.POST.get("razorpay_payment_id", "").strip()
    signature = request.POST.get("razorpay_signature", "").strip()

    if not verify_razorpay_signature(order_id, payment_id, signature):
        Payment.objects.filter(booking=booking, gateway_order_id=order_id, status=Payment.Status.PENDING).update(
            status=Payment.Status.FAILED,
            failure_reason="Invalid Razorpay signature.",
        )
        send_booking_notification(
            booking, "payment_failed", f"rzp-sig-fail-{order_id}",
            "Payment verification failed", "Payment could not be verified",
            "We could not verify your online payment signature. No confirmation was issued. Please try again.",
        )
        log_activity(request, "razorpay_sig_failed", "Booking", booking.pk, order_id)
        return JsonResponse({"ok": False, "error": "Payment signature verification failed."}, status=400)

    with transaction.atomic():
        locked_booking = Booking.objects.select_for_update().get(pk=booking.pk)
        payment = Payment.objects.select_for_update().filter(booking=locked_booking, gateway_order_id=order_id).first()
        if not payment:
            return JsonResponse({"ok": False, "error": "Matching payment order not found."}, status=404)
        # Prevent duplicate processing
        if payment.status in (Payment.Status.PAID, Payment.Status.SUCCESSFUL):
            return JsonResponse({"ok": True, "redirect_url": f"/bookings/{locked_booking.pk}/"})
        payment.gateway_payment_id = payment_id
        payment.gateway_signature = signature
        payment.transaction_reference = payment_id
        payment.status = Payment.Status.SUCCESSFUL
        payment.payment_date = timezone.now()
        try:
            payment.save(update_fields=["gateway_payment_id", "gateway_signature", "transaction_reference", "status", "payment_date"])
        except IntegrityError:
            return JsonResponse({"ok": False, "error": "This payment ID was already processed."}, status=409)
        _confirm_booking_helper(locked_booking, None)

    send_booking_notification(
        booking, "paid", payment_id,
        "Payment confirmed - Seenu Transports",
        "Online payment received",
        f"Your Razorpay payment ({payment_id}) of INR {payment.amount:.2f} was verified and your booking is confirmed.",
    )
    log_activity(request, "razorpay_verified", "Payment", payment.pk, f"Booking #{booking.pk} · {payment_id}")
    messages.success(request, f"Payment verified! Booking #{booking.pk} is confirmed.")
    return JsonResponse({"ok": True, "redirect_url": f"/bookings/{booking.pk}/"})


@login_required
@require_POST
def razorpay_failed(request, pk):
    booking = get_object_or_404(Booking, pk=pk)
    if not is_admin(request.user) and booking.customer_id != request.user.id:
        raise PermissionDenied
    order_id = request.POST.get("razorpay_order_id", "").strip()
    reason = request.POST.get("reason", "Payment cancelled or failed").strip()[:255]
    updated = Payment.objects.filter(booking=booking, gateway_order_id=order_id, status=Payment.Status.PENDING).update(
        status=Payment.Status.FAILED,
        failure_reason=reason,
    )
    if updated:
        send_booking_notification(
            booking, "payment_failed", f"rzp-fail-{order_id}",
            "Payment failed - Seenu Transports",
            "Payment was not completed",
            f"Your Razorpay payment attempt did not succeed ({reason}). You can retry from your booking page.",
        )
        log_activity(request, "razorpay_failed", "Booking", booking.pk, reason)
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    """Server-to-server Razorpay webhook verified via HMAC-SHA256."""
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not verify_webhook_signature(request.body, signature):
        return HttpResponse("Invalid signature", status=400)
    try:
        payload = json.loads(request.body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return HttpResponse("Invalid JSON", status=400)

    event = payload.get("event", "")
    entity = ((payload.get("payload") or {}).get("payment") or {}).get("entity") or {}
    order_id = entity.get("order_id", "")
    payment_id = entity.get("id", "")

    if event in {"payment.captured", "order.paid"} and order_id and payment_id:
        with transaction.atomic():
            payment = Payment.objects.select_for_update().select_related("booking").filter(gateway_order_id=order_id).first()
            if payment and payment.status not in (Payment.Status.PAID, Payment.Status.SUCCESSFUL):
                payment.status = Payment.Status.SUCCESSFUL
                payment.gateway_payment_id = payment_id
                payment.transaction_reference = payment_id
                payment.gateway_payload = payload
                payment.payment_date = timezone.now()
                payment.save(update_fields=["status", "gateway_payment_id", "transaction_reference", "gateway_payload", "payment_date"])
                _confirm_booking_helper(payment.booking, None)
                send_booking_notification(
                    payment.booking, "paid", payment_id,
                    "Payment confirmed - Seenu Transports",
                    "Online payment received",
                    f"Your payment ({payment_id}) has been verified and confirmed.",
                )
    elif event == "payment.failed" and order_id:
        Payment.objects.filter(gateway_order_id=order_id, status=Payment.Status.PENDING).update(
            status=Payment.Status.FAILED,
            failure_reason=str(entity.get("error_description") or "Payment failed")[:255],
            gateway_payload=payload,
        )
    return HttpResponse("OK", status=200)


@login_required
def download_qr(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("shipment"), pk=pk)
    allowed = (
        is_admin(request.user)
        or booking.customer_id == request.user.id
        or (is_staff_member(request.user) and booking.assigned_staff_id == request.user.id)
    )
    if not allowed:
        raise PermissionDenied
    if not booking.tracking_id or not hasattr(booking, "shipment"):
        raise PermissionDenied("QR code is available after booking confirmation.")
    shipment = booking.shipment
    if not shipment.qr_code:
        create_tracking_qr(shipment)
    return FileResponse(shipment.qr_code.open("rb"), as_attachment=True, filename=f"{booking.tracking_id}.png")


@login_required
def download_invoice(request, pk):
    booking = get_object_or_404(Booking.objects.select_related("customer", "shipment"), pk=pk)
    allowed = (
        is_admin(request.user)
        or booking.customer_id == request.user.id
        or (is_staff_member(request.user) and booking.assigned_staff_id == request.user.id)
    )
    if not allowed:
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


@login_required
def download_payment_receipt(request, pk):
    payment = get_object_or_404(Payment.objects.select_related("booking", "booking__customer"), pk=pk)
    if not is_admin(request.user) and payment.booking.customer_id != request.user.id:
        raise PermissionDenied
    pdf = make_payment_receipt_pdf(payment)
    response = HttpResponse(pdf, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{payment.payment_reference}.pdf"'
    response["Cache-Control"] = "private, no-store"
    return response


def scan_qr(request):
    return render(request, "scan_qr.html")


TRACKING_STEPS = [
    Shipment.Status.CONFIRMED,
    Shipment.Status.PICKED_UP,
    Shipment.Status.IN_TRANSIT,
    Shipment.Status.REACHED_BRANCH,
    Shipment.Status.OUT_FOR_DELIVERY,
    Shipment.Status.DELIVERED,
]


def track(request):
    booking = None
    form_error = ""
    current_step_index = -1
    tracking_id = request.GET.get("tracking_id", "").strip()
    if tracking_id:
        try:
            booking = Booking.objects.select_related("shipment", "delivery").prefetch_related("shipment__history").get(
                tracking_id__iexact=tracking_id
            )
            if booking.status == Booking.Status.PENDING:
                booking = None
                form_error = "That booking is still pending confirmation."
        except Booking.DoesNotExist:
            form_error = "We couldn't find that tracking ID. Check it and try again."
    history = []
    if booking:
        history = [{"new_status": "Booking Created", "created_at": booking.created_at, "updated_by": None, "remarks": "Shipment request received.", "location": ""}]
        if hasattr(booking, "shipment"):
            history.extend(booking.shipment.history.all())
            try:
                current_step_index = TRACKING_STEPS.index(booking.shipment.current_status)
            except ValueError:
                current_step_index = -1
    return render(request, "track.html", {
        "booking": booking,
        "history": history,
        "tracking_id": tracking_id,
        "form_error": form_error,
        "tracking_steps": TRACKING_STEPS,
        "current_step_index": current_step_index,
        "route_geometry": (booking.shipment.route_geometry if booking and hasattr(booking, "shipment") and booking.shipment.route_geometry else (booking.route_geometry if booking else "")),
    })


@login_required
def profile(request):
    profile_obj, _ = CustomerProfile.objects.get_or_create(
        user=request.user,
        defaults={"full_name": request.user.get_full_name() or request.user.username, "mobile_number": ""},
    )
    form = ProfileForm(request.POST or None, instance=profile_obj)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request, "profile_updated", "CustomerProfile", profile_obj.pk, request.user.username)
        messages.success(request, "Profile updated.")
        return redirect("profile")
    return render(request, "profile.html", {"form": form})


@login_required
def submit_feedback(request):
    form = FeedbackForm(request.POST or None, user=request.user)
    if request.method == "POST" and form.is_valid():
        fb = form.save(commit=False)
        fb.customer = request.user
        fb.save()
        log_activity(request, "feedback_submitted", "Feedback", fb.pk, f"{fb.rating}/5 - {fb.title}")
        messages.success(request, "Thank you for your feedback!")
        return redirect("feedback")
    my_feedback = Feedback.objects.filter(customer=request.user).select_related("booking")
    return render(request, "feedback.html", {"form": form, "my_feedback": my_feedback})


def support(request):
    form = SupportTicketForm(request.POST or None, user=request.user if request.user.is_authenticated else None)
    if request.method == "POST" and form.is_valid():
        ticket = form.save(commit=False)
        if request.user.is_authenticated:
            ticket.customer = request.user
        ticket.save()
        send_account_email(
            recipient=ticket.email,
            subject=f"Support Ticket {ticket.ticket_number} Received",
            heading=f"Ticket {ticket.ticket_number} created",
            message=f"We received your {ticket.get_category_display().lower()} regarding '{ticket.subject}'. Our team will respond shortly.",
            recipient_name=ticket.name,
        )
        log_activity(request, "ticket_created", "SupportTicket", ticket.pk, ticket.ticket_number)
        messages.success(request, f"Your support request has been logged as {ticket.ticket_number}.")
        return redirect("support")
    my_tickets = SupportTicket.objects.filter(customer=request.user) if request.user.is_authenticated else []
    return render(request, "support.html", {"form": form, "my_tickets": my_tickets})
