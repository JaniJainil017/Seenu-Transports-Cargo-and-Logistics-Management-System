import base64
import logging
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode, urljoin
from xml.sax.saxutils import escape

import qrcode
from PIL import Image
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError
from django.template.loader import render_to_string
from django.urls import reverse
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Image as RLImage, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import ActivityLog, NotificationLog, SiteSetting

logger = logging.getLogger(__name__)

ALLOWED_PROOF_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_PROOF_BYTES = 5 * 1024 * 1024


def get_client_ip(request):
    if not request:
        return None
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.META.get("REMOTE_ADDR")


def log_activity(request_or_user, action, target_type="", target_id="", description=""):
    """Write an audit record without interrupting the primary workflow."""
    try:
        if hasattr(request_or_user, "user"):
            user = request_or_user.user if request_or_user.user.is_authenticated else None
            ip = get_client_ip(request_or_user)
        else:
            user = request_or_user if getattr(request_or_user, "is_authenticated", False) else None
            ip = None
        ActivityLog.objects.create(
            user=user,
            action=str(action)[:100],
            target_type=str(target_type)[:60],
            target_id=str(target_id)[:40],
            description=str(description),
            ip_address=ip,
        )
    except Exception:
        logger.exception("Failed to write activity log for action %s", action)


def validate_proof_image(uploaded_file):
    """Validate uploaded delivery proof image extension, size, and integrity."""
    if not uploaded_file:
        return None
    ext = Path(uploaded_file.name).suffix.lower()
    if ext not in ALLOWED_PROOF_EXTENSIONS:
        raise ValidationError("Upload a valid image file (JPG, PNG, or WEBP).")
    if uploaded_file.size > MAX_PROOF_BYTES:
        raise ValidationError("Delivery proof image must be 5 MB or smaller.")
    try:
        uploaded_file.seek(0)
        with Image.open(uploaded_file) as img:
            img.verify()
        uploaded_file.seek(0)
    except Exception as exc:
        raise ValidationError("The uploaded file is not a valid image.") from exc
    return uploaded_file


def tracking_url(booking):
    path = f"{reverse('track')}?tracking_id={booking.tracking_id}"
    return urljoin(settings.PUBLIC_BASE_URL.rstrip("/") + "/", path.lstrip("/"))


def build_qr_png_bytes(data):
    image = qrcode.make(data)
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def create_tracking_qr(shipment):
    if not shipment.booking.tracking_id:
        return ""
    output = BytesIO(build_qr_png_bytes(tracking_url(shipment.booking)))
    filename = f"{shipment.booking.tracking_id}.png"
    shipment.qr_code.save(filename, output, save=True)
    return shipment.qr_code.name


def make_upi_qr_data_uri(vpa, payee_name, amount, booking_id):
    uri = "upi://pay?" + urlencode({
        "pa": vpa,
        "pn": payee_name,
        "am": f"{amount:.2f}",
        "cu": "INR",
        "tn": f"Seenu booking {booking_id}",
    })
    return "data:image/png;base64," + base64.b64encode(build_qr_png_bytes(uri)).decode("ascii")


def send_account_email(recipient, subject, heading, message, recipient_name="Customer", cta_url="", cta_label=""):
    """Send a branded HTML/text email without breaking the main workflow."""
    if not recipient:
        return False
    site = SiteSetting.current()
    context = {
        "site": site,
        "customer_name": recipient_name,
        "heading": heading,
        "message": message,
        "booking": None,
        "tracking_url": cta_url,
        "cta_label": cta_label or "Open Seenu Transports",
    }
    try:
        plain = render_to_string("emails/booking_notice.txt", context)
        html = render_to_string("emails/booking_notice.html", context)
        email = EmailMultiAlternatives(subject, plain, settings.DEFAULT_FROM_EMAIL, [recipient])
        email.attach_alternative(html, "text/html")
        email.send(fail_silently=False)
        return True
    except Exception:
        logger.exception("Unable to send account email '%s' to %s", subject, recipient)
        return False


def send_booking_notification(booking, event, event_key, subject, heading, message):
    recipient = booking.customer.email
    if not recipient:
        logger.info("Skipping %s notification for booking %s without customer email", event, booking.pk)
        return False
    try:
        log = NotificationLog.objects.create(booking=booking, event=event, event_key=str(event_key), recipient=recipient)
    except IntegrityError:
        return False
    site = SiteSetting.current()
    customer_name = (
        booking.customer.customer_profile.full_name
        if hasattr(booking.customer, "customer_profile")
        else booking.customer.get_username()
    )
    context = {
        "site": site,
        "customer_name": customer_name,
        "booking": booking,
        "heading": heading,
        "message": message,
        "tracking_url": tracking_url(booking) if booking.tracking_id else "",
        "cta_label": "Track your shipment",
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


def _brand_header_table(site, title_right="TAX INVOICE"):
    styles = getSampleStyleSheet()
    brand_style = ParagraphStyle("Brand", parent=styles["Heading1"], textColor=colors.white, fontSize=18, leading=21, spaceAfter=2)
    sub_style = ParagraphStyle("Sub", parent=styles["Normal"], textColor=colors.HexColor("#d6e2ef"), fontSize=8.5, leading=11)
    right_style = ParagraphStyle("Right", parent=styles["Heading2"], textColor=colors.HexColor("#f3a34e"), fontSize=13, alignment=2)
    header = Table(
        [[
            Paragraph(f"<b>{escape(site.company_name.upper())}</b>", brand_style),
            Paragraph(f"<b>{escape(title_right)}</b>", right_style),
        ], [
            Paragraph(f"{escape(site.tagline)}<br/>{escape(site.phone)} · {escape(site.email)}", sub_style),
            Paragraph(escape(site.address.replace("\n", ", ")), ParagraphStyle("Addr", parent=sub_style, alignment=2)),
        ]],
        colWidths=(110 * mm, 64 * mm),
    )
    header.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#102744")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, 0), 12),
        ("BOTTOMPADDING", (0, 0), (-1, 0), 2),
        ("TOPPADDING", (0, 1), (-1, 1), 0),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 11),
        ("LINEBELOW", (0, -1), (-1, -1), 3, colors.HexColor("#f28b27")),
    ]))
    return header


def make_invoice_pdf(booking):
    site = SiteSetting.current()
    payments = list(booking.payments.all())
    paid = sum((p.amount for p in payments if p.status in {p.Status.PAID, p.Status.SUCCESSFUL}), Decimal("0.00"))
    refunded = sum((p.amount for p in payments if p.status == p.Status.REFUNDED), Decimal("0.00"))
    received = max(paid - refunded, Decimal("0.00"))
    due = max(booking.total_charge - received, Decimal("0.00"))
    payment_status = "Paid" if booking.total_charge > 0 and due == 0 else "Partially Paid" if received > 0 else "Pending"
    payment_methods = ", ".join(dict.fromkeys(p.get_method_display() for p in payments)) or "Not selected"

    buffer = BytesIO()
    document = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=18 * mm,
        leftMargin=18 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title=f"Invoice {booking.invoice_number or booking.pk}",
    )
    styles = getSampleStyleSheet()
    label_style = ParagraphStyle("Label", parent=styles["Normal"], fontSize=8, textColor=colors.HexColor("#5e6f82"), spaceAfter=1)
    value_style = ParagraphStyle("Value", parent=styles["Normal"], fontSize=9.5, textColor=colors.HexColor("#172a40"), leading=13)
    story = [_brand_header_table(site, "SHIPPING INVOICE"), Spacer(1, 6 * mm)]

    # Metadata + QR code side by side
    meta_lines = (
        f"<b>Invoice No:</b> {escape(booking.invoice_number or f'DRAFT-{booking.pk}')}<br/>"
        f"<b>Invoice Date:</b> {(booking.invoice_date or booking.booking_date):%d %b %Y}<br/>"
        f"<b>Booking ID:</b> #{booking.pk} &nbsp;&nbsp; <b>Booking Date:</b> {booking.booking_date:%d %b %Y}<br/>"
        f"<b>Tracking ID:</b> {escape(booking.tracking_id or 'Pending')}<br/>"
        f"<b>Payment Status:</b> {escape(payment_status)}<br/>"
        f"<b>Payment Method:</b> {escape(payment_methods)}"
    )
    qr_cell = ""
    if booking.tracking_id:
        try:
            qr_bytes = build_qr_png_bytes(tracking_url(booking))
            qr_img = RLImage(BytesIO(qr_bytes), width=28 * mm, height=28 * mm)
            qr_cell = qr_img
        except Exception:
            logger.exception("Could not embed QR in PDF invoice for booking %s", booking.pk)

    meta_table = Table(
        [[Paragraph(meta_lines, value_style), qr_cell or Paragraph("QR Pending", label_style)]],
        colWidths=(136 * mm, 38 * mm),
    )
    meta_table.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("ALIGN", (1, 0), (1, 0), "CENTER"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8e0e8")),
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f7f9fc")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.extend([meta_table, Spacer(1, 5 * mm)])

    # Sender / Receiver / Customer grid
    customer_name = (
        booking.customer.customer_profile.full_name
        if hasattr(booking.customer, "customer_profile")
        else booking.customer.get_full_name() or booking.customer.username
    )
    parties = Table(
        [[
            Paragraph("<b>CUSTOMER</b>", label_style),
            Paragraph("<b>SENDER</b>", label_style),
            Paragraph("<b>RECEIVER</b>", label_style),
        ], [
            Paragraph(f"{escape(customer_name)}<br/>{escape(booking.customer.email or 'Not provided')}", value_style),
            Paragraph(
                f"{escape(booking.sender_name)}<br/>{escape(booking.sender_mobile)}"
                + (f"<br/>{escape(booking.sender_address)}" if booking.sender_address else "")
                + f"<br/>Pickup: {escape(booking.pickup_address)}",
                value_style,
            ),
            Paragraph(f"{escape(booking.receiver_name)}<br/>{escape(booking.receiver_mobile)}<br/>Delivery: {escape(booking.delivery_address)}", value_style),
        ]],
        colWidths=(48 * mm, 63 * mm, 63 * mm),
    )
    parties.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#d8e0e8")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#e6ebf0")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#eef2f7")),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([parties, Spacer(1, 5 * mm)])

    # Parcel & charge table
    parcel_info = f"{booking.parcel_type} · {booking.parcel_weight} kg"
    if booking.parcel_dimensions:
        parcel_info += f" · {booking.parcel_dimensions}"
    if booking.parcel_description:
        parcel_info += f"\n{booking.parcel_description}"

    distance_str = f"{booking.distance_km} km" if booking.distance_km else "Not recorded"
    if booking.estimated_duration_display:
        distance_str += f" (est. {booking.estimated_duration_display})"
    if booking.estimated_delivery_date:
        distance_str += f" · Est. delivery: {booking.estimated_delivery_date:%d %b %Y}"

    rows = [
        ("Description", "Amount / Detail"),
        ("Parcel details", parcel_info),
        ("Route distance", distance_str),
        ("Base charge", f"INR {booking.base_charge:.2f}"),
        ("Distance / route charge", f"INR {booking.distance_charge:.2f}"),
        ("Weight charge", f"INR {booking.weight_charge:.2f}"),
        ("Parcel type charge", f"INR {booking.parcel_type_charge:.2f}"),
        ("Additional service charges", f"INR {booking.additional_service_charge:.2f}"),
        ("Subtotal", f"INR {booking.subtotal_charge:.2f}"),
    ]
    if booking.gst_amount > 0 or booking.gst_percent > 0:
        rows.append((f"GST ({booking.gst_percent:.2f}%)", f"INR {booking.gst_amount:.2f}"))
    rows.extend([
        ("Total payable", f"INR {booking.total_charge:.2f}"),
        ("Amount received", f"INR {received:.2f}"),
        ("Balance due", f"INR {due:.2f}"),
    ])

    data = [[Paragraph(escape(str(lbl)), value_style), Paragraph(escape(str(val)).replace("\n", "<br/>"), value_style)] for lbl, val in rows]
    total_row_idx = len(rows) - 3
    table = Table(data, colWidths=(68 * mm, 106 * mm), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102744")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (0, total_row_idx), (-1, total_row_idx), colors.HexColor("#fff3e5")),
        ("FONTNAME", (0, total_row_idx), (-1, total_row_idx), "Helvetica-Bold"),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8e0e8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    # Ensure white text inside header row Paragraph cells
    table._cellvalues[0][0] = Paragraph("<font color='white'><b>Description</b></font>", value_style)
    table._cellvalues[0][1] = Paragraph("<font color='white'><b>Details / Amount</b></font>", value_style)

    story.extend([table, Spacer(1, 6 * mm)])
    story.append(Paragraph(
        f"Thank you for shipping with {escape(site.company_name)}. Scan the QR code above to track your shipment status online.",
        ParagraphStyle("Foot", parent=styles["Italic"], fontSize=8.5, textColor=colors.HexColor("#5e6f82")),
    ))
    document.build(story)
    return buffer.getvalue()


def make_payment_receipt_pdf(payment):
    site = SiteSetting.current()
    booking = payment.booking
    buffer = BytesIO()
    document = SimpleDocTemplate(buffer, pagesize=A4, rightMargin=18 * mm, leftMargin=18 * mm, topMargin=16 * mm, bottomMargin=16 * mm)
    styles = getSampleStyleSheet()
    value_style = ParagraphStyle("Val", parent=styles["Normal"], fontSize=10, leading=14, textColor=colors.HexColor("#172a40"))
    story = [_brand_header_table(site, "PAYMENT RECEIPT"), Spacer(1, 7 * mm)]
    rows = [
        ("Field", "Value"),
        ("Payment reference", payment.payment_reference),
        ("Booking ID", f"#{booking.pk}"),
        ("Tracking ID", booking.tracking_id or "Pending confirmation"),
        ("Customer", booking.customer.get_full_name() or booking.customer.username),
        ("Amount", f"INR {payment.amount:.2f}"),
        ("Payment method", payment.get_method_display()),
        ("Status", payment.status),
        ("Gateway / Transaction ID", payment.gateway_payment_id or payment.upi_transaction_id or payment.transaction_reference or "—"),
        ("Payment date", f"{payment.payment_date:%d %b %Y, %H:%M}" if payment.payment_date else "Pending"),
    ]
    data = [[Paragraph(escape(str(a)), value_style), Paragraph(escape(str(b)), value_style)] for a, b in rows]
    data[0][0] = Paragraph("<font color='white'><b>Field</b></font>", value_style)
    data[0][1] = Paragraph("<font color='white'><b>Details</b></font>", value_style)
    table = Table(data, colWidths=(62 * mm, 112 * mm))
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102744")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d8e0e8")),
        ("LEFTPADDING", (0, 0), (-1, -1), 9),
        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
        ("TOPPADDING", (0, 0), (-1, -1), 7),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
    ]))
    story.extend([table, Spacer(1, 6 * mm), Paragraph("Computer-generated payment receipt from Seenu Transports.", styles["Italic"])])
    document.build(story)
    return buffer.getvalue()
