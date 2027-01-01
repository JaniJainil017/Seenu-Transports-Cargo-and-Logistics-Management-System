"""Dedicated Staff Panel views strictly scoped to assigned shipments."""
from django.contrib import messages
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import DeliveryForm, StaffShipmentUpdateForm
from .models import Delivery, Shipment, ShipmentStatusHistory
from .permissions import is_admin, staff_required
from .services import log_activity, send_booking_notification


def _scoped_shipments(user):
    qs = Shipment.objects.select_related("booking", "booking__customer", "booking__delivery", "assigned_branch")
    if not is_admin(user):
        qs = qs.filter(booking__assigned_staff=user)
    return qs


def _scoped_deliveries(user):
    qs = Delivery.objects.select_related("booking", "booking__customer", "booking__shipment")
    if not is_admin(user):
        qs = qs.filter(booking__assigned_staff=user)
    return qs


@staff_required
def staff_dashboard(request):
    shipments = _scoped_shipments(request.user)
    deliveries = _scoped_deliveries(request.user)
    stats = shipments.aggregate(
        total=Count("id"),
        confirmed=Count("id", filter=Q(current_status=Shipment.Status.CONFIRMED)),
        picked_up=Count("id", filter=Q(current_status=Shipment.Status.PICKED_UP)),
        in_transit=Count("id", filter=Q(current_status__in=(Shipment.Status.IN_TRANSIT, Shipment.Status.REACHED_BRANCH))),
        out_for_delivery=Count("id", filter=Q(current_status=Shipment.Status.OUT_FOR_DELIVERY)),
        delivered=Count("id", filter=Q(current_status=Shipment.Status.DELIVERED)),
    )
    pending_deliveries = deliveries.filter(delivery_status="Pending").count()
    return render(request, "staff/dashboard.html", {
        "stats": stats,
        "pending_deliveries": pending_deliveries,
        "shipments": shipments.order_by("-updated_at")[:15],
        "recent_updates": ShipmentStatusHistory.objects.filter(shipment__in=shipments).select_related("shipment__booking")[:10],
    })


@staff_required
def staff_shipments(request):
    shipments = list(_scoped_shipments(request.user).order_by("-updated_at"))
    selected = None
    active_form = None
    if request.method == "POST":
        # Strictly enforce ownership in the query itself so staff cannot alter unassigned shipments
        selected = get_object_or_404(_scoped_shipments(request.user), pk=request.POST.get("shipment_id"))
        previous_status = selected.current_status
        active_form = StaffShipmentUpdateForm(request.POST, instance=selected)
        if active_form.is_valid():
            shipment = active_form.save(commit=False)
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
                    shipment.booking,
                    "shipment",
                    f"shipment-history-{history.pk}",
                    f"Shipment update: {shipment.current_status}",
                    "Shipment status updated",
                    f"Your shipment ({shipment.booking.tracking_id}) is now {shipment.current_status}. {shipment.status_description}".strip(),
                )
            if shipment.current_status == Shipment.Status.DELIVERED:
                delivery, _ = Delivery.objects.get_or_create(booking=shipment.booking)
                newly_delivered = delivery.delivery_status != "Delivered"
                delivery.delivery_status = "Delivered"
                delivery.delivery_date = delivery.delivery_date or timezone.localdate()
                delivery.receiver_name = delivery.receiver_name or shipment.booking.receiver_name
                delivery.delivered_by = request.user
                delivery.save()
                if newly_delivered:
                    send_booking_notification(
                        shipment.booking,
                        "delivered",
                        f"delivered-{shipment.pk}",
                        "Parcel delivered successfully",
                        "Delivery confirmed",
                        "Your shipment has been delivered. Thank you for choosing Seenu Transports.",
                    )
            log_activity(
                request,
                "shipment_updated",
                "Shipment",
                shipment.pk,
                f"{shipment.booking.tracking_id or shipment.booking_id}: {previous_status} -> {shipment.current_status}",
            )
            messages.success(request, f"Shipment {shipment.booking.tracking_id or shipment.booking_id} updated.")
            return redirect("staff_shipments")

    shipment_forms = [
        (s, active_form if selected and s.pk == selected.pk else StaffShipmentUpdateForm(instance=s))
        for s in shipments
    ]
    return render(request, "staff/shipments.html", {"shipment_forms": shipment_forms})


@staff_required
def staff_deliveries(request):
    deliveries = list(_scoped_deliveries(request.user).order_by("delivery_status", "-id"))
    selected = None
    active_form = None
    if request.method == "POST":
        # Strictly scoped to assigned bookings for non-admin staff
        selected = get_object_or_404(_scoped_deliveries(request.user), pk=request.POST.get("delivery_id"))
        previous_status = selected.delivery_status
        active_form = DeliveryForm(request.POST, request.FILES, instance=selected)
        if active_form.is_valid():
            item = active_form.save(commit=False)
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
                        remarks=item.remarks or f"Delivered to {item.receiver_name}.",
                        updated_by=request.user,
                    )
                    send_booking_notification(
                        item.booking,
                        "delivered",
                        f"delivery-{history.pk}",
                        "Parcel delivered successfully",
                        "Delivery confirmed",
                        f"Your shipment was delivered to {item.receiver_name}.",
                    )
            log_activity(request, "delivery_updated", "Delivery", item.pk, f"Booking #{item.booking_id}: {item.delivery_status}")
            messages.success(request, "Delivery record updated.")
            return redirect("staff_deliveries")

    delivery_forms = [
        (d, active_form if selected and d.pk == selected.pk else DeliveryForm(instance=d))
        for d in deliveries
    ]
    return render(request, "staff/deliveries.html", {"delivery_forms": delivery_forms})
