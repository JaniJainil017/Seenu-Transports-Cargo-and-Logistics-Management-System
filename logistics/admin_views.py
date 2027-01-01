"""Administrator panel views for Seenu Transports."""
import json
import shutil
import sqlite3
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.models import Group, User
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import (
    BranchForm, CityForm, CityRouteForm, DeliveryForm, ParcelTypeForm,
    PaymentForm, ShipmentForm, ShippingRateForm, SiteSettingForm,
    StaffCreateForm, WeightRateForm,
)
from .models import (
    ActivityLog, Booking, Branch, City, CityRoute, CustomerProfile, Delivery,
    Feedback, ParcelType, Payment, QuoteRequest, Shipment,
    ShipmentStatusHistory, ShippingRate, SiteSetting, StaffProfile,
    SupportTicket, WeightRate,
)
from .permissions import admin_required
from .reports import build_report_data, csv_report_response, pdf_report_response, resolve_period_dates
from .services import create_tracking_qr, log_activity, send_booking_notification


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


def _confirm_booking_helper(booking, user):
    if booking.status != Booking.Status.PENDING:
        return False
    booking.assign_tracking_id()
    booking.assign_invoice_number()
    booking.status = Booking.Status.CONFIRMED
    booking.save(update_fields=["tracking_id", "invoice_number", "invoice_date", "status"])
    shipment, _ = Shipment.objects.get_or_create(
        booking=booking,
        defaults={
            "updated_by": user,
            "current_status": Shipment.Status.CONFIRMED,
            "pickup_latitude": booking.pickup_latitude,
            "pickup_longitude": booking.pickup_longitude,
            "destination_latitude": booking.delivery_latitude,
            "destination_longitude": booking.delivery_longitude,
            "route_geometry": booking.route_geometry,
        },
    )
    Delivery.objects.get_or_create(booking=booking)
    ShipmentStatusHistory.objects.get_or_create(
        shipment=shipment,
        new_status=Shipment.Status.CONFIRMED,
        defaults={"previous_status": "", "location": booking.pickup_city, "updated_by": user, "remarks": "Booking confirmed."},
    )
    try:
        create_tracking_qr(shipment)
    except Exception:
        pass
    send_booking_notification(
        booking,
        "confirmed",
        "booking-confirmed",
        "Booking confirmed - Seenu Transports",
        "Your booking is confirmed",
        f"Your shipment is confirmed with tracking ID {booking.tracking_id}. Use the link below for updates.",
    )
    return True


@admin_required
def admin_dashboard(request):
    date_values, filter_errors = _validated_dates(request, ("from", "to"))
    start, end = date_values["from"], date_values["to"]
    booking_query = Booking.objects.all()
    shipment_query = Shipment.objects.all()
    payment_query = Payment.objects.filter(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL, Payment.Status.REFUNDED))
    if start:
        booking_query = booking_query.filter(booking_date__gte=start)
        shipment_query = shipment_query.filter(booking__booking_date__gte=start)
        payment_query = payment_query.filter(payment_date__date__gte=start)
    if end:
        booking_query = booking_query.filter(booking_date__lte=end)
        shipment_query = shipment_query.filter(booking__booking_date__lte=end)
        payment_query = payment_query.filter(payment_date__date__lte=end)

    agg = booking_query.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=Booking.Status.PENDING)),
        confirmed=Count("id", filter=Q(status=Booking.Status.CONFIRMED)),
        rejected=Count("id", filter=Q(status=Booking.Status.REJECTED)),
        cancelled=Count("id", filter=Q(status=Booking.Status.CANCELLED) | Q(shipment__current_status=Shipment.Status.CANCELLED)),
        in_transit=Count("id", filter=Q(shipment__current_status__in=(Shipment.Status.IN_TRANSIT, Shipment.Status.REACHED_BRANCH))),
        delivered=Count("id", filter=Q(shipment__current_status=Shipment.Status.DELIVERED)),
    )
    revenue = payment_query.aggregate(
        paid=Sum("amount", filter=Q(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL))),
        refunded=Sum("amount", filter=Q(status=Payment.Status.REFUNDED)),
    )
    actual_revenue = (revenue["paid"] or Decimal("0.00")) - (revenue["refunded"] or Decimal("0.00"))
    pending_payments_count = Payment.objects.filter(status__in=(Payment.Status.PENDING, Payment.Status.VERIFICATION_PENDING)).count()
    upi_pending = Payment.objects.filter(status=Payment.Status.VERIFICATION_PENDING, method=Payment.Method.UPI).count()
    cod_pending = Payment.objects.filter(status=Payment.Status.PENDING, method=Payment.Method.COD).count()

    kpi_cards = [
        {"label": "Total Customers", "value": CustomerProfile.objects.count(), "accent": "navy"},
        {"label": "Total Bookings", "value": agg["total"], "accent": "navy"},
        {"label": "Pending Bookings", "value": agg["pending"], "accent": "warning"},
        {"label": "Confirmed Bookings", "value": agg["confirmed"], "accent": "info"},
        {"label": "Total Shipments", "value": shipment_query.count(), "accent": "navy"},
        {"label": "Delivered Shipments", "value": agg["delivered"], "accent": "success"},
        {"label": "Cancelled Shipments", "value": agg["cancelled"], "accent": "danger"},
        {"label": "Total Revenue (INR)", "value": f"₹{actual_revenue:,.2f}", "accent": "success"},
        {"label": "Pending Payments", "value": pending_payments_count, "accent": "warning"},
        {"label": "UPI To Verify", "value": upi_pending, "accent": "warning"},
        {"label": "COD To Collect", "value": cod_pending, "accent": "info"},
        {"label": "Open Support Tickets", "value": SupportTicket.objects.filter(status__in=("Open", "In Progress")).count(), "accent": "danger"},
    ]

    # Backward-compatible counts dict for existing templates/tests
    counts = dict(agg)
    counts["upi_verification_pending"] = upi_pending
    counts["cod_pending_collection"] = cod_pending
    counts["actual_payment_revenue"] = actual_revenue

    month_rows = booking_query.annotate(month=TruncMonth("booking_date")).values("month").annotate(total=Count("id"))
    month_counts = {row["month"].strftime("%Y-%m"): row["total"] for row in month_rows if row["month"]}
    today = timezone.localdate()
    month_keys = []
    for offset in range(11, -1, -1):
        index = today.year * 12 + today.month - 1 - offset
        month_keys.append(date(index // 12, index % 12 + 1, 1).strftime("%Y-%m"))

    revenue_rows = payment_query.annotate(month=TruncMonth("payment_date")).values("month").annotate(
        paid=Sum("amount", filter=Q(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL))),
        refunded=Sum("amount", filter=Q(status=Payment.Status.REFUNDED)),
    )
    month_revenue = {
        row["month"].strftime("%Y-%m"): float((row["paid"] or 0) - (row["refunded"] or 0))
        for row in revenue_rows if row["month"]
    }

    status_rows = list(shipment_query.values("current_status").annotate(total=Count("id")).order_by("current_status"))
    pay_rows = list(Payment.objects.values("status").annotate(total=Count("id")).order_by("status"))
    type_rows = list(booking_query.values("parcel_type").annotate(total=Count("id")).order_by("-total")[:8])

    context = {
        "counts": counts,
        "kpi_cards": kpi_cards,
        "recent": booking_query.select_related("customer", "shipment")[:8],
        "recent_updates": ShipmentStatusHistory.objects.select_related("shipment__booking", "updated_by")[:8],
        "month_labels": json.dumps(month_keys),
        "monthly_bookings": json.dumps([month_counts.get(key, 0) for key in month_keys]),
        "monthly_revenue": json.dumps([month_revenue.get(key, 0) for key in month_keys]),
        "status_labels": json.dumps([r["current_status"] for r in status_rows]),
        "status_values": json.dumps([r["total"] for r in status_rows]),
        "payment_labels": json.dumps([r["status"] for r in pay_rows]),
        "payment_values": json.dumps([r["total"] for r in pay_rows]),
        "type_labels": json.dumps([r["parcel_type"] for r in type_rows]),
        "type_values": json.dumps([r["total"] for r in type_rows]),
        "has_shipments": bool(status_rows),
        "has_bookings": booking_query.exists(),
        "has_payments": payment_query.exists() or bool(pay_rows),
        "date_from": request.GET.get("from", ""),
        "date_to": request.GET.get("to", ""),
        "filter_errors": filter_errors,
    }
    return render(request, "admin/dashboard.html", context)


@admin_required
def customers(request):
    query = request.GET.get("q", "").strip()[:100]
    items = CustomerProfile.objects.select_related("user").annotate(booking_count=Count("user__bookings")).order_by("-registration_date")
    if query:
        items = items.filter(
            Q(full_name__icontains=query) | Q(mobile_number__icontains=query)
            | Q(city__icontains=query) | Q(user__username__icontains=query) | Q(user__email__icontains=query)
        )
    if request.method == "POST":
        user = get_object_or_404(User, pk=request.POST.get("user_id"), is_superuser=False)
        action = request.POST.get("action")
        if action == "toggle_active":
            user.is_active = not user.is_active
            user.save(update_fields=["is_active"])
            log_activity(request, "customer_status_changed", "User", user.pk, f"{user.username} active={user.is_active}")
            messages.success(request, f"Customer {user.username} is now {'active' if user.is_active else 'deactivated'}.")
        return redirect("customers")
    page = Paginator(items, 20).get_page(request.GET.get("page"))
    return render(request, "admin/customers.html", {"customers": page, "page_obj": page, "query": query})


@admin_required
def manage_staff(request):
    form = StaffCreateForm(request.POST or None)
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "toggle":
            staff_user = get_object_or_404(User, pk=request.POST.get("user_id"), is_staff=True, is_superuser=False)
            staff_user.is_active = not staff_user.is_active
            staff_user.save(update_fields=["is_active"])
            StaffProfile.objects.filter(user=staff_user).update(is_active=staff_user.is_active)
            log_activity(request, "staff_status_changed", "User", staff_user.pk, f"{staff_user.username} active={staff_user.is_active}")
            messages.success(request, f"Staff account {staff_user.username} updated.")
            return redirect("manage_staff")
        if form.is_valid():
            name_parts = form.cleaned_data["full_name"].strip().split(" ", 1)
            user = User.objects.create_user(
                username=form.cleaned_data["username"],
                email=form.cleaned_data["email"],
                password=form.cleaned_data["password"],
                first_name=name_parts[0],
                last_name=name_parts[1] if len(name_parts) > 1 else "",
                is_staff=True,
                is_superuser=False,
            )
            staff_group, _ = Group.objects.get_or_create(name="Staff")
            user.groups.add(staff_group)
            StaffProfile.objects.create(
                user=user,
                employee_code=form.cleaned_data["employee_code"].upper(),
                phone=form.cleaned_data["phone"],
                branch=form.cleaned_data["branch"],
                designation=form.cleaned_data["designation"],
            )
            log_activity(request, "staff_created", "User", user.pk, f"Created staff {user.username}")
            messages.success(request, f"Staff account '{user.username}' created successfully.")
            return redirect("manage_staff")

    staff_users = User.objects.filter(is_staff=True, is_superuser=False).select_related("staff_profile", "staff_profile__branch").annotate(assigned_count=Count("assigned_bookings")).order_by("username")
    return render(request, "admin/staff.html", {"form": form, "staff_users": staff_users})


@admin_required
def manage_bookings(request):
    items = Booking.objects.select_related("customer", "assigned_staff", "shipment").prefetch_related("payments")
    query = request.GET.get("q", "").strip()[:100]
    status = request.GET.get("status", "").strip()
    payment_status = request.GET.get("payment_status", "").strip()
    parcel_type = request.GET.get("parcel_type", "").strip()[:80]
    date_values, filter_errors = _validated_dates(request, ("from", "to", "delivery_from", "delivery_to"))
    start, end = date_values["from"], date_values["to"]
    delivery_start, delivery_end = date_values["delivery_from"], date_values["delivery_to"]

    if query:
        matches = (
            Q(tracking_id__icontains=query) | Q(sender_name__icontains=query)
            | Q(sender_mobile__icontains=query) | Q(receiver_name__icontains=query)
            | Q(receiver_mobile__icontains=query) | Q(customer__username__icontains=query)
            | Q(customer__email__icontains=query) | Q(customer__customer_profile__full_name__icontains=query)
            | Q(customer__customer_profile__mobile_number__icontains=query)
        )
        if query.isdigit():
            matches |= Q(pk=int(query))
        items = items.filter(matches)
    if status:
        if status in Booking.Status.values:
            items = items.filter(status=status)
        elif status in Shipment.Status.values:
            items = items.filter(shipment__current_status=status)
        else:
            filter_errors.append("Choose a valid booking or shipment status.")
            status = ""
    if payment_status in Payment.Status.values:
        items = items.filter(payments__status=payment_status).distinct()
    elif payment_status == "Unpaid":
        items = items.filter(payments__isnull=True)
    if parcel_type:
        items = items.filter(parcel_type__icontains=parcel_type)
    if start:
        items = items.filter(booking_date__gte=start)
    if end:
        items = items.filter(booking_date__lte=end)
    if delivery_start:
        items = items.filter(delivery__delivery_date__gte=delivery_start)
    if delivery_end:
        items = items.filter(delivery__delivery_date__lte=delivery_end)

    order = request.GET.get("order", "newest")
    ordering_map = {
        "oldest": "created_at",
        "newest": "-created_at",
        "amount_high": "-shipping_charge",
        "amount_low": "shipping_charge",
    }
    page = Paginator(items.order_by(ordering_map.get(order, "-created_at")), 15).get_page(request.GET.get("page"))

    query_params = request.GET.copy()
    query_params.pop("page", None)
    return render(request, "admin/bookings.html", {
        "bookings": page,
        "page_obj": page,
        "query": query,
        "status_filter": status,
        "payment_status_filter": payment_status,
        "parcel_type_filter": parcel_type,
        "booking_statuses": [*Booking.Status.choices, *Shipment.Status.choices],
        "payment_statuses": [("Unpaid", "Unpaid"), *Payment.Status.choices],
        "staff_members": User.objects.filter(is_staff=True, is_active=True).order_by("username"),
        "filter_errors": filter_errors,
        "querystring": query_params.urlencode(),
    })


@admin_required
def confirm_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING and (booking.payment_received or request.POST.get("force_confirm") == "1"):
            _confirm_booking_helper(booking, request.user)
            log_activity(request, "booking_confirmed", "Booking", booking.pk, f"Confirmed with tracking {booking.tracking_id}")
            messages.success(request, f"Booking confirmed. Tracking ID: {booking.tracking_id}")
        elif booking.status == Booking.Status.PENDING:
            messages.warning(request, "Booking is awaiting verified payment.")
    return redirect("manage_bookings")


@admin_required
def assign_booking_staff(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        staff_id = request.POST.get("staff_id") or None
        booking.assigned_staff = get_object_or_404(User, pk=staff_id, is_staff=True) if staff_id else None
        booking.save(update_fields=["assigned_staff"])
        log_activity(request, "staff_assigned", "Booking", booking.pk, f"Assigned to {booking.assigned_staff.username if booking.assigned_staff else 'Unassigned'}")
        messages.success(request, "Staff assignment updated.")
    return redirect("manage_bookings")


@admin_required
def set_booking_charge(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        raw_amount = request.POST.get("shipping_charge", "").strip()
        raw_extra = request.POST.get("additional_service_charge", "").strip()
        try:
            amount = Decimal(raw_amount)
            if not amount.is_finite() or amount < 0 or amount > Decimal("99999999.99"):
                raise ValueError
            extra = Decimal(raw_extra) if raw_extra != "" else booking.additional_service_charge
            if not extra.is_finite() or extra < 0 or extra > Decimal("99999999.99"):
                raise ValueError
        except (ArithmeticError, ValueError):
            messages.error(request, "Enter a valid shipping amount between INR 0 and INR 99,999,999.99.")
            return redirect("manage_bookings")
        rate = ShippingRate.current()
        booking.shipping_charge = amount.quantize(Decimal("0.01"))
        booking.additional_service_charge = extra.quantize(Decimal("0.01"))
        if rate.gst_enabled and rate.gst_percent > 0:
            booking.gst_percent = rate.gst_percent
            booking.gst_amount = ((booking.shipping_charge + booking.additional_service_charge) * rate.gst_percent / Decimal("100")).quantize(Decimal("0.01"))
        else:
            booking.gst_percent = Decimal("0.00")
            booking.gst_amount = Decimal("0.00")
        booking.save(update_fields=["shipping_charge", "additional_service_charge", "gst_percent", "gst_amount"])
        log_activity(request, "booking_charge_updated", "Booking", booking.pk, f"Total set to INR {booking.total_charge}")
        messages.success(request, f"Booking #{booking.pk} total updated to INR {booking.total_charge}.")
    return redirect("manage_bookings")


@admin_required
def reject_booking(request, pk):
    if request.method == "POST":
        booking = get_object_or_404(Booking, pk=pk)
        if booking.status == Booking.Status.PENDING:
            reason = request.POST.get("rejection_reason", "").strip()
            if not reason:
                messages.error(request, "Enter a rejection reason.")
                return redirect("manage_bookings")
            booking.status = Booking.Status.REJECTED
            booking.rejection_reason = reason
            booking.save(update_fields=["status", "rejection_reason"])
            send_booking_notification(
                booking, "rejected", "booking-rejected", "Booking update",
                "Booking request not accepted", f"Your booking request was rejected. Reason: {reason}.",
            )
            log_activity(request, "booking_rejected", "Booking", booking.pk, reason)
            messages.info(request, "Booking rejected.")
    return redirect("manage_bookings")


@admin_required
def manage_shipments(request):
    shipments = list(Shipment.objects.select_related("booking", "booking__customer", "assigned_branch").order_by("-updated_at"))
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
                history = ShipmentStatusHistory.objects.create(
                    shipment=shipment,
                    previous_status=previous_status,
                    new_status=shipment.current_status,
                    location=shipment.public_location or shipment.current_location,
                    remarks=shipment.status_description,
                    internal_notes=shipment.internal_notes,
                    updated_by=request.user,
                )
                send_booking_notification(
                    shipment.booking, "shipment", f"shipment-history-{history.pk}",
                    f"Shipment status: {shipment.current_status}",
                    "Shipment status update",
                    f"Your shipment status is now {shipment.current_status}. {shipment.status_description}".strip(),
                )
            if shipment.current_status == Shipment.Status.DELIVERED:
                delivery, _ = Delivery.objects.get_or_create(booking=shipment.booking)
                newly_delivered = delivery.delivery_status != "Delivered"
                delivery.delivery_status = "Delivered"
                delivery.delivery_date = delivery.delivery_date or timezone.localdate()
                delivery.receiver_name = delivery.receiver_name or shipment.booking.receiver_name
                delivery.delivered_by = delivery.delivered_by or request.user
                delivery.save()
                if newly_delivered:
                    send_booking_notification(
                        shipment.booking, "delivered", f"delivered-{shipment.pk}",
                        "Parcel delivered", "Delivery confirmed", "The shipment is marked as delivered.",
                    )
            log_activity(request, "shipment_updated", "Shipment", shipment.pk, f"{previous_status} -> {shipment.current_status}")
            messages.success(request, "Shipment status updated.")
            return redirect("manage_shipments")
    shipment_forms = [(s, form if selected and s.pk == selected.pk else ShipmentForm(instance=s)) for s in shipments]
    return render(request, "admin/shipments.html", {"shipment_forms": shipment_forms})


@admin_required
def manage_deliveries(request):
    deliveries = list(Delivery.objects.select_related("booking", "booking__customer", "delivered_by").order_by("delivery_status", "-id"))
    selected = None
    form = None
    if request.method == "POST":
        selected = get_object_or_404(Delivery, pk=request.POST.get("delivery_id"))
        previous_status = selected.delivery_status
        form = DeliveryForm(request.POST, request.FILES, instance=selected)
        if form.is_valid():
            item = form.save(commit=False)
            if "proof_image" in request.FILES:
                item.proof_uploaded_at = timezone.now()
            if item.delivery_status == "Delivered":
                item.delivered_by = item.delivered_by or request.user
                item.delivery_date = item.delivery_date or timezone.localdate()
                item.receiver_name = item.receiver_name or item.booking.receiver_name
            item.save()
            if item.delivery_status == "Delivered":
                shipment, _ = Shipment.objects.get_or_create(booking=item.booking)
                prev_ship_status = shipment.current_status
                shipment.current_status = Shipment.Status.DELIVERED
                shipment.updated_by = request.user
                shipment.save()
                if previous_status != "Delivered":
                    history = ShipmentStatusHistory.objects.create(
                        shipment=shipment,
                        previous_status=prev_ship_status,
                        new_status=Shipment.Status.DELIVERED,
                        location=shipment.public_location or item.booking.delivery_city,
                        remarks=f"Delivered to {item.receiver_name}.",
                        updated_by=request.user,
                    )
                    send_booking_notification(
                        item.booking, "delivered", f"delivery-{history.pk}",
                        "Parcel delivered", "Delivery confirmed", "The shipment is marked as delivered.",
                    )
            log_activity(request, "delivery_updated", "Delivery", item.pk, f"Status: {item.delivery_status}")
            messages.success(request, "Delivery record updated.")
            return redirect("manage_deliveries")
    delivery_forms = [(d, form if selected and d.pk == selected.pk else DeliveryForm(instance=d)) for d in deliveries]
    return render(request, "admin/deliveries.html", {"delivery_forms": delivery_forms})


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
        log_activity(request, "payment_recorded", "Payment", payment.pk, f"{payment.payment_reference} {payment.status} INR {payment.amount}")
        messages.success(request, f"Payment {payment.payment_reference} updated.")
        return redirect("manage_payments")
    payments = Payment.objects.select_related("booking", "booking__customer", "recorded_by")
    status_filter = request.GET.get("status", "")
    method_filter = request.GET.get("method", "")
    query = request.GET.get("q", "").strip()[:100]
    if query:
        payments = payments.filter(
            Q(payment_reference__icontains=query) | Q(transaction_reference__icontains=query)
            | Q(upi_transaction_id__icontains=query) | Q(gateway_payment_id__icontains=query)
            | Q(booking__tracking_id__icontains=query) | Q(booking__customer__username__icontains=query)
        )
    if status_filter in Payment.Status.values:
        payments = payments.filter(status=status_filter)
    if method_filter in Payment.Method.values:
        payments = payments.filter(method=method_filter)
    page = Paginator(payments, 25).get_page(request.GET.get("page"))
    return render(request, "admin/payments.html", {
        "form": form,
        "selected_booking": booking,
        "selected_payment": selected_payment,
        "payments": page,
        "page_obj": page,
        "bookings": Booking.objects.exclude(status=Booking.Status.PENDING)[:100],
        "payment_statuses": Payment.Status.choices,
        "payment_methods": Payment.Method.choices,
        "status_filter": status_filter,
        "method_filter": method_filter,
        "query": query,
    })


@admin_required
def verify_upi_payment(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            payment = get_object_or_404(Payment.objects.select_for_update().select_related("booking"), pk=pk)
            if payment.method != Payment.Method.UPI or payment.status != Payment.Status.VERIFICATION_PENDING:
                messages.error(request, "This UPI request was already processed or is not a UPI payment.")
                return redirect("manage_payments")
            payment.status = Payment.Status.SUCCESSFUL
            payment.recorded_by = request.user
            payment.save(update_fields=["status", "recorded_by", "payment_date"])
            booking = Booking.objects.select_for_update().get(pk=payment.booking_id)
            confirmed = _confirm_booking_helper(booking, request.user)
        if confirmed:
            send_booking_notification(
                booking, "paid", payment.upi_transaction_id,
                "UPI payment verified", "Payment verified",
                "Your UPI payment was verified and your booking is confirmed.",
            )
            log_activity(request, "upi_verified", "Payment", payment.pk, f"Booking #{booking.pk} confirmed")
            messages.success(request, f"UPI payment verified. Booking #{booking.pk} confirmed.")
    return redirect("manage_payments")


@admin_required
def reject_upi_payment(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            payment = get_object_or_404(Payment.objects.select_for_update().select_related("booking"), pk=pk)
            if payment.method == Payment.Method.UPI and payment.status == Payment.Status.VERIFICATION_PENDING:
                payment.status = Payment.Status.FAILED
                payment.failure_reason = request.POST.get("reason", "Verification failed").strip()[:255]
                payment.recorded_by = request.user
                payment.save(update_fields=["status", "failure_reason", "recorded_by"])
                send_booking_notification(
                    payment.booking, "payment_failed", f"upi-failed-{payment.pk}",
                    "UPI payment verification failed", "Payment not verified",
                    "Your submitted UPI transaction could not be verified. Please retry payment from your booking page.",
                )
                log_activity(request, "upi_rejected", "Payment", payment.pk, payment.failure_reason)
                messages.info(request, "UPI payment rejected. The booking remains unconfirmed.")
            else:
                messages.error(request, "This UPI request was already processed.")
    return redirect("manage_payments")


@admin_required
def collect_cod_payment(request, pk):
    if request.method == "POST":
        with transaction.atomic():
            payment = get_object_or_404(Payment.objects.select_for_update().select_related("booking"), pk=pk)
            if payment.method != Payment.Method.COD or payment.status != Payment.Status.PENDING or payment.booking.status != Booking.Status.CONFIRMED:
                messages.error(request, "This COD payment is not awaiting collection.")
                return redirect("manage_payments")
            payment.status = Payment.Status.SUCCESSFUL
            payment.recorded_by = request.user
            payment.save(update_fields=["status", "recorded_by", "payment_date"])
        send_booking_notification(
            payment.booking, "paid", payment.payment_reference,
            "COD payment collected", "Cash payment received",
            "Staff marked your Cash on Delivery payment as collected.",
        )
        log_activity(request, "cod_collected", "Payment", payment.pk, f"Booking #{payment.booking_id}")
        messages.success(request, f"COD payment for booking #{payment.booking_id} marked successful.")
    return redirect("manage_payments")


@admin_required
def reports(request):
    report_type = request.GET.get("type", "bookings")
    if report_type not in {"bookings", "revenue", "payments", "deliveries", "customers"}:
        report_type = "bookings"
    period = request.GET.get("period", "all")
    raw_from = request.GET.get("from", "").strip()
    raw_to = request.GET.get("to", "").strip()
    start_date, end_date = resolve_period_dates(period, _date_filter(raw_from), _date_filter(raw_to))

    title, headers, rows, summary = build_report_data(report_type, start_date, end_date)

    export = request.GET.get("export", "")
    if export == "csv":
        log_activity(request, "report_exported_csv", "Report", report_type, title)
        return csv_report_response(title, headers, rows)
    if export == "pdf":
        log_activity(request, "report_exported_pdf", "Report", report_type, title)
        return pdf_report_response(title, headers, rows, summary, start_date, end_date)

    counts = Booking.objects.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status="Pending")),
        confirmed=Count("id", filter=Q(status="Booking Confirmed")),
        delivered=Count("id", filter=Q(shipment__current_status="Delivered")),
        cancelled=Count("id", filter=Q(status="Cancelled") | Q(shipment__current_status="Cancelled")),
    )
    return render(request, "admin/reports.html", {
        "counts": counts,
        "bookings": Booking.objects.select_related("customer")[:50],
        "report_type": report_type,
        "period": period,
        "date_from": raw_from,
        "date_to": raw_to,
        "title": title,
        "headers": headers,
        "rows": rows[:150],
        "total_rows": len(rows),
        "summary": summary,
    })


@admin_required
def manage_pricing(request):
    rate = ShippingRate.current()
    rate_form = ShippingRateForm(instance=rate)
    city_form = CityForm()
    route_form = CityRouteForm()
    weight_form = WeightRateForm()
    parcel_type_form = ParcelTypeForm()

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "update_rate":
            rate_form = ShippingRateForm(request.POST, instance=rate)
            if rate_form.is_valid():
                rate_form.save()
                log_activity(request, "pricing_rate_updated", "ShippingRate", 1, f"GST enabled={rate.gst_enabled} ({rate.gst_percent}%)")
                messages.success(request, "Shipping pricing & GST rules saved.")
                return redirect("manage_pricing")
        elif action == "add_city":
            city_form = CityForm(request.POST)
            if city_form.is_valid():
                city = city_form.save()
                log_activity(request, "city_added", "City", city.pk, city.name)
                messages.success(request, f"City '{city.name}' added.")
                return redirect("manage_pricing")
        elif action == "add_route":
            route_form = CityRouteForm(request.POST)
            if route_form.is_valid():
                route = route_form.save()
                log_activity(request, "route_added", "CityRoute", route.pk, str(route))
                messages.success(request, f"Route saved: {route}.")
                return redirect("manage_pricing")
        elif action == "delete_route":
            route = get_object_or_404(CityRoute, pk=request.POST.get("route_id"))
            label = str(route)
            route.delete()
            log_activity(request, "route_deleted", "CityRoute", "", label)
            messages.info(request, f"Route removed: {label}.")
            return redirect("manage_pricing")
        elif action == "add_weight":
            weight_form = WeightRateForm(request.POST)
            if weight_form.is_valid():
                slab = weight_form.save()
                log_activity(request, "weight_slab_added", "WeightRate", slab.pk, str(slab))
                messages.success(request, f"Weight slab added: {slab}.")
                return redirect("manage_pricing")
        elif action == "delete_weight":
            slab = get_object_or_404(WeightRate, pk=request.POST.get("weight_id"))
            slab.delete()
            messages.info(request, "Weight slab deleted.")
            return redirect("manage_pricing")
        elif action == "add_parcel_type":
            parcel_type_form = ParcelTypeForm(request.POST)
            if parcel_type_form.is_valid():
                pt = parcel_type_form.save()
                log_activity(request, "parcel_type_added", "ParcelType", pt.pk, pt.name)
                messages.success(request, f"Parcel type '{pt.name}' saved.")
                return redirect("manage_pricing")
        elif action == "toggle_parcel_type":
            pt = get_object_or_404(ParcelType, pk=request.POST.get("parcel_type_id"))
            pt.is_active = not pt.is_active
            pt.save(update_fields=["is_active"])
            messages.success(request, f"Parcel type '{pt.name}' updated.")
            return redirect("manage_pricing")

    return render(request, "admin/pricing.html", {
        "rate_form": rate_form,
        "city_form": city_form,
        "route_form": route_form,
        "weight_form": weight_form,
        "parcel_type_form": parcel_type_form,
        "cities": City.objects.all(),
        "routes": CityRoute.objects.select_related("pickup_city", "delivery_city"),
        "weights": WeightRate.objects.all(),
        "parcel_types": ParcelType.objects.all(),
    })


@admin_required
def manage_branches(request):
    form = BranchForm(request.POST or None)
    if request.method == "POST":
        action = request.POST.get("action", "create")
        if action == "toggle":
            branch = get_object_or_404(Branch, pk=request.POST.get("branch_id"))
            branch.is_active = not branch.is_active
            branch.save(update_fields=["is_active"])
            log_activity(request, "branch_toggled", "Branch", branch.pk, f"{branch.name} active={branch.is_active}")
            messages.success(request, f"Branch '{branch.name}' updated.")
            return redirect("manage_branches")
        if form.is_valid():
            branch = form.save()
            log_activity(request, "branch_created", "Branch", branch.pk, f"{branch.name} ({branch.code})")
            messages.success(request, f"Branch '{branch.name}' created.")
            return redirect("manage_branches")
    return render(request, "admin/branches.html", {"form": form, "branches": Branch.objects.all()})


@admin_required
def manage_feedback(request):
    if request.method == "POST":
        item = get_object_or_404(Feedback, pk=request.POST.get("feedback_id"))
        action = request.POST.get("action")
        if action == "toggle_publish":
            item.is_published = not item.is_published
            item.save(update_fields=["is_published"])
            messages.success(request, "Feedback visibility updated.")
        elif action == "reply":
            item.admin_reply = request.POST.get("admin_reply", "").strip()
            item.save(update_fields=["admin_reply"])
            messages.success(request, "Reply saved.")
        log_activity(request, f"feedback_{action}", "Feedback", item.pk, item.title)
        return redirect("manage_feedback")
    items = Feedback.objects.select_related("customer", "booking")
    return render(request, "admin/feedback.html", {"feedbacks": items})


@admin_required
def manage_tickets(request):
    if request.method == "POST":
        ticket = get_object_or_404(SupportTicket, pk=request.POST.get("ticket_id"))
        new_status = request.POST.get("status", ticket.status)
        if new_status in SupportTicket.Status.values:
            ticket.status = new_status
        ticket.admin_response = request.POST.get("admin_response", ticket.admin_response).strip()
        ticket.save(update_fields=["status", "admin_response", "updated_at"])
        log_activity(request, "ticket_updated", "SupportTicket", ticket.pk, f"{ticket.ticket_number}: {ticket.status}")
        messages.success(request, f"Ticket {ticket.ticket_number} updated.")
        return redirect("manage_tickets")
    status_filter = request.GET.get("status", "")
    tickets = SupportTicket.objects.select_related("customer", "booking")
    if status_filter in SupportTicket.Status.values:
        tickets = tickets.filter(status=status_filter)
    quotes = QuoteRequest.objects.all()[:50]
    return render(request, "admin/tickets.html", {
        "tickets": tickets,
        "quotes": quotes,
        "status_filter": status_filter,
        "ticket_statuses": SupportTicket.Status.choices,
    })


@admin_required
def manage_content(request):
    instance = SiteSetting.current()
    form = SiteSettingForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_activity(request, "site_content_updated", "SiteSetting", 1, "Updated website content")
        messages.success(request, "Website content saved.")
        return redirect("manage_content")
    return render(request, "admin/content.html", {"form": form})


@admin_required
def activity_logs(request):
    query = request.GET.get("q", "").strip()[:100]
    items = ActivityLog.objects.select_related("user")
    if query:
        items = items.filter(
            Q(action__icontains=query) | Q(description__icontains=query)
            | Q(target_type__icontains=query) | Q(user__username__icontains=query)
        )
    page = Paginator(items, 30).get_page(request.GET.get("page"))
    return render(request, "admin/activity_logs.html", {"logs": page, "page_obj": page, "query": query})


@admin_required
def backup_restore(request):
    backup_dir = Path(settings.BACKUP_DIR)
    backup_dir.mkdir(parents=True, exist_ok=True)
    db_path = Path(settings.DATABASES["default"]["NAME"])

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "create_backup":
            if not db_path.exists():
                messages.error(request, "Database file is not accessible for file backup.")
                return redirect("backup_restore")
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            dest = backup_dir / f"db_backup_{stamp}.sqlite3"
            from contextlib import closing
            with closing(sqlite3.connect(db_path)) as src_conn, closing(sqlite3.connect(dest)) as dst_conn:
                src_conn.backup(dst_conn)
            log_activity(request, "db_backup_created", "Backup", dest.name, f"Size {dest.stat().st_size} bytes")
            messages.success(request, f"Database backup created: {dest.name}")
            return redirect("backup_restore")
        elif action == "restore_backup":
            filename = Path(request.POST.get("filename", "")).name
            candidate = backup_dir / filename
            if not filename.endswith(".sqlite3") or not candidate.exists():
                messages.error(request, "Invalid backup file selected.")
                return redirect("backup_restore")
            # Validate SQLite integrity before restoring
            try:
                conn = sqlite3.connect(candidate)
                result = conn.execute("PRAGMA integrity_check;").fetchone()[0]
                conn.close()
                if result != "ok":
                    raise ValueError("Integrity check failed")
            except Exception:
                messages.error(request, "Selected backup failed SQLite integrity check.")
                return redirect("backup_restore")
            safety = backup_dir / f"db_before_restore_{datetime.now().strftime('%Y%m%d_%H%M%S')}.sqlite3"
            shutil.copy2(db_path, safety)
            shutil.copy2(candidate, db_path)
            log_activity(request, "db_restored", "Backup", filename, f"Safety copy saved as {safety.name}")
            messages.success(request, f"Database restored from {filename}. Safety copy saved as {safety.name}.")
            return redirect("backup_restore")

    if request.GET.get("download"):
        filename = Path(request.GET.get("download", "")).name
        candidate = backup_dir / filename
        if filename.endswith(".sqlite3") and candidate.exists():
            return FileResponse(candidate.open("rb"), as_attachment=True, filename=filename)

    backups = sorted(backup_dir.glob("*.sqlite3"), key=lambda p: p.stat().st_mtime, reverse=True)
    backup_list = [
        {"name": p.name, "size_kb": round(p.stat().st_size / 1024, 1), "modified": datetime.fromtimestamp(p.stat().st_mtime)}
        for p in backups
    ]
    return render(request, "admin/backups.html", {"backups": backup_list})
