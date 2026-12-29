import logging
from decimal import Decimal
from io import BytesIO
from urllib.parse import urljoin
from xml.sax.saxutils import escape

import qrcode
from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.urls import reverse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import NotificationLog

logger = logging.getLogger(__name__)


def tracking_url(booking):
    path = f"{reverse('track')}?tracking_id={booking.tracking_id}"
    return urljoin(settings.PUBLIC_BASE_URL.rstrip("/") + "/", path.lstrip("/"))


def create_tracking_qr(shipment):
    if not shipment.booking.tracking_id:
        return ""
    image = qrcode.make(tracking_url(shipment.booking))
    output = BytesIO()
    image.save(output, format="PNG")
    filename = f"{shipment.booking.tracking_id}.png"
    shipment.qr_code.save(filename, output, save=True)
    return shipment.qr_code.name


def send_booking_notification(booking, event, event_key, subject, heading, message):
    recipient = booking.customer.email
    if not recipient:
        logger.info("Skipping %s notification for booking %s without customer email", event, booking.pk)
        return False
    try:
        log = NotificationLog.objects.create(booking=booking, event=event, event_key=str(event_key), recipient=recipient)
    except IntegrityError:
        return False
    context = {
        "customer_name": booking.customer.customer_profile.full_name if hasattr(booking.customer, "customer_profile") else booking.customer.get_username(),
        "booking": booking,
        "heading": heading,
        "message": message,
        "tracking_url": tracking_url(booking) if booking.tracking_id else "",
    }
    try:
        plain = render_to_string("emails/booking_notice.txt", context)
        html = render_to_string("emails/booking_notice.html", context)
        email = EmailMultiAlternatives(subject, plain, settings.DEFAULT_FROM_EMAIL, [recipient])
        email.attach_alternative(html, "text/html")
        email.send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Unable to send %s notification for booking %s", event, booking.pk)
        log.delete()
        return False


def make_invoice_pdf(booking):
    payments = booking.payments.all()
    paid = sum((payment.amount for payment in payments if payment.status == payment.Status.PAID), Decimal("0.00"))
    refunded = sum((payment.amount for payment in payments if payment.status == payment.Status.REFUNDED), Decimal("0.00"))
    received = paid - refunded
    due = max(booking.total_charge - received, Decimal("0.00"))
    payment_status = "Paid" if booking.total_charge > 0 and due == 0 else "Partially paid" if received > 0 else "Pending"

    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
    styles = getSampleStyleSheet()
    story = [Paragraph("SEENU TRANSPORTS", styles["Title"]), Paragraph("CARGO AND LOGISTICS MANAGEMENT", styles["Normal"]), Spacer(1, 9 * mm)]
    story.append(Paragraph(f"Invoice: {booking.invoice_number}", styles["Heading2"]))
    story.append(Paragraph(f"Invoice date: {(booking.invoice_date or booking.booking_date):%d %b %Y} &nbsp;&nbsp; Booking date: {booking.booking_date:%d %b %Y}", styles["Normal"]))
    story.append(Paragraph(f"Tracking ID: {booking.tracking_id or 'Pending'}", styles["Normal"]))
    story.append(Spacer(1, 6 * mm))
    story.append(Paragraph(f"Customer: {escape(booking.customer.get_full_name() or booking.customer.username)}", styles["Normal"]))
    story.append(Paragraph(f"Email: {escape(booking.customer.email or 'Not provided')}", styles["Normal"]))
    rows = [
        ("Shipment item", "Details"),
        ("Sender", f"{booking.sender_name} · {booking.sender_mobile}"),
        ("Pickup address", booking.pickup_address),
        ("Receiver", f"{booking.receiver_name} · {booking.receiver_mobile}"),
        ("Delivery address", booking.delivery_address),
        ("Parcel", f"{booking.parcel_type} · {booking.parcel_weight} kg"),
        ("Shipping charges", f"INR {booking.shipping_charge:.2f}"),
        ("Additional service charges", f"INR {booking.additional_service_charge:.2f}"),
        ("Total payable", f"INR {booking.total_charge:.2f}"),
        ("Amount received", f"INR {received:.2f}"),
        ("Amount due", f"INR {due:.2f}"),
        ("Payment status", payment_status),
    ]
    data = [[Paragraph(escape(str(label)), styles["Normal"]), Paragraph(escape(str(value)), styles["Normal"])] for label, value in rows]
    table = Table(data, colWidths=(47 * mm, 125 * mm), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102744")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8e0e8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([Spacer(1, 5 * mm), table, Spacer(1, 5 * mm), Paragraph("This invoice reflects the booking and payment information recorded by Seenu Transports.", styles["Italic"])])
    document.build(story)
    return buffer.getvalue()
