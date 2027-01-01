"""CSV and PDF business report generation for Seenu Transports."""
import csv
from datetime import timedelta
from decimal import Decimal
from io import BytesIO, StringIO
from xml.sax.saxutils import escape

from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .models import Booking, CustomerProfile, Delivery, Payment, SiteSetting


def resolve_period_dates(period, start_date=None, end_date=None):
    today = timezone.localdate()
    if start_date or end_date:
        return start_date, end_date
    if period == "daily":
        return today, today
    if period == "weekly":
        return today - timedelta(days=6), today
    if period == "monthly":
        return today.replace(day=1), today
    if period == "yearly":
        return today.replace(month=1, day=1), today
    return None, None


def build_report_data(report_type, start_date=None, end_date=None):
    """Return (title, headers, rows, summary_dict) from actual SQLite records."""
    if report_type == "revenue":
        qs = Payment.objects.select_related("booking", "booking__customer")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        paid_qs = qs.filter(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL))
        refund_qs = qs.filter(status=Payment.Status.REFUNDED)
        paid_total = paid_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        refund_total = refund_qs.aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
        net = paid_total - refund_total
        headers = ["Reference", "Booking", "Customer", "Method", "Status", "Amount (INR)", "Date"]
        rows = [
            [
                p.payment_reference,
                p.booking.tracking_id or f"#{p.booking_id}",
                p.booking.customer.username,
                p.get_method_display(),
                p.status,
                f"{p.amount:.2f}",
                (p.payment_date or p.created_at).strftime("%Y-%m-%d %H:%M"),
            ]
            for p in qs.order_by("-created_at")[:1000]
        ]
        summary = {"Gross Paid (INR)": f"{paid_total:.2f}", "Refunded (INR)": f"{refund_total:.2f}", "Net Revenue (INR)": f"{net:.2f}", "Transactions": qs.count()}
        return "Revenue Report", headers, rows, summary

    if report_type == "payments":
        qs = Payment.objects.select_related("booking", "booking__customer")
        if start_date:
            qs = qs.filter(created_at__date__gte=start_date)
        if end_date:
            qs = qs.filter(created_at__date__lte=end_date)
        counts = qs.aggregate(
            total=Count("id"),
            paid=Count("id", filter=Q(status__in=(Payment.Status.PAID, Payment.Status.SUCCESSFUL))),
            pending=Count("id", filter=Q(status__in=(Payment.Status.PENDING, Payment.Status.VERIFICATION_PENDING))),
            failed=Count("id", filter=Q(status=Payment.Status.FAILED)),
        )
        headers = ["Reference", "Booking", "Customer", "Method", "Transaction / Gateway ID", "Status", "Amount (INR)", "Date"]
        rows = [
            [
                p.payment_reference,
                p.booking.tracking_id or f"#{p.booking_id}",
                p.booking.customer.username,
                p.get_method_display(),
                p.gateway_payment_id or p.upi_transaction_id or p.transaction_reference or "-",
                p.status,
                f"{p.amount:.2f}",
                (p.payment_date or p.created_at).strftime("%Y-%m-%d %H:%M"),
            ]
            for p in qs.order_by("-created_at")[:1000]
        ]
        return "Payment Report", headers, rows, counts

    if report_type == "deliveries":
        qs = Delivery.objects.select_related("booking", "booking__customer", "delivered_by")
        if start_date:
            qs = qs.filter(Q(delivery_date__gte=start_date) | Q(delivery_date__isnull=True, booking__booking_date__gte=start_date))
        if end_date:
            qs = qs.filter(Q(delivery_date__lte=end_date) | Q(delivery_date__isnull=True, booking__booking_date__lte=end_date))
        delivered = qs.filter(delivery_status="Delivered").count()
        pending = qs.filter(delivery_status="Pending").count()
        headers = ["Tracking ID", "Receiver", "City", "Delivery Status", "Delivery Date", "Delivered By", "Remarks"]
        rows = [
            [
                d.booking.tracking_id or f"#{d.booking_id}",
                d.receiver_name or d.booking.receiver_name,
                d.booking.delivery_city or "-",
                d.delivery_status,
                d.delivery_date.strftime("%Y-%m-%d") if d.delivery_date else "-",
                d.delivered_by.username if d.delivered_by else "-",
                d.remarks[:80] if d.remarks else "-",
            ]
            for d in qs.order_by("-delivery_date", "-id")[:1000]
        ]
        return "Delivery Report", headers, rows, {"Total Deliveries": qs.count(), "Delivered": delivered, "Pending": pending}

    if report_type == "customers":
        qs = CustomerProfile.objects.select_related("user").annotate(booking_count=Count("user__bookings"))
        if start_date:
            qs = qs.filter(registration_date__date__gte=start_date)
        if end_date:
            qs = qs.filter(registration_date__date__lte=end_date)
        headers = ["Name", "Username", "Email", "Mobile", "City", "Total Bookings", "Joined"]
        rows = [
            [
                c.full_name,
                c.user.username,
                c.user.email or "-",
                c.mobile_number or "-",
                c.city or "-",
                c.booking_count,
                c.registration_date.strftime("%Y-%m-%d"),
            ]
            for c in qs.order_by("-registration_date")[:1000]
        ]
        return "Customer Report", headers, rows, {"Total Customers": qs.count()}

    # Default: bookings report
    qs = Booking.objects.select_related("customer", "shipment")
    if start_date:
        qs = qs.filter(booking_date__gte=start_date)
    if end_date:
        qs = qs.filter(booking_date__lte=end_date)
    counts = qs.aggregate(
        total=Count("id"),
        pending=Count("id", filter=Q(status=Booking.Status.PENDING)),
        confirmed=Count("id", filter=Q(status=Booking.Status.CONFIRMED)),
        delivered=Count("id", filter=Q(shipment__current_status="Delivered")),
        cancelled=Count("id", filter=Q(status=Booking.Status.CANCELLED) | Q(shipment__current_status="Cancelled")),
    )
    headers = ["Booking ID", "Tracking ID", "Customer", "Route", "Parcel Type", "Weight (kg)", "Total (INR)", "Status", "Date"]
    rows = [
        [
            f"#{b.pk}",
            b.tracking_id or "-",
            b.customer.username,
            f"{b.pickup_city or b.pickup_address[:15]} -> {b.delivery_city or b.delivery_address[:15]}",
            b.parcel_type,
            f"{b.parcel_weight:.2f}",
            f"{b.total_charge:.2f}",
            b.shipment.current_status if hasattr(b, "shipment") else b.status,
            b.booking_date.strftime("%Y-%m-%d"),
        ]
        for b in qs.order_by("-booking_date", "-id")[:1000]
    ]
    return "Bookings Report", headers, rows, counts


def csv_report_response(title, headers, rows):
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    filename = title.lower().replace(" ", "_") + ".csv"
    response = HttpResponse(buffer.getvalue(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


def pdf_report_response(title, headers, rows, summary, start_date=None, end_date=None):
    site = SiteSetting.current()
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=12 * mm, leftMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm)
    styles = getSampleStyleSheet()
    cell_style = ParagraphStyle("Cell", parent=styles["Normal"], fontSize=7.5, leading=9.5)
    head_style = ParagraphStyle("Head", parent=styles["Normal"], fontSize=7.5, leading=9.5, textColor=colors.white)
    period_label = ""
    if start_date and end_date:
        period_label = f"Period: {start_date:%d %b %Y} to {end_date:%d %b %Y}"
    elif start_date:
        period_label = f"From: {start_date:%d %b %Y}"
    elif end_date:
        period_label = f"Until: {end_date:%d %b %Y}"
    else:
        period_label = "Period: All recorded dates"

    story = [
        Paragraph(f"<b>{escape(site.company_name)}</b> — {escape(title)}", styles["Title"]),
        Paragraph(f"{escape(period_label)} &nbsp;|&nbsp; Generated: {timezone.localtime():%d %b %Y, %H:%M}", styles["Normal"]),
        Spacer(1, 4 * mm),
    ]
    if summary:
        summary_text = " &nbsp;&nbsp;•&nbsp;&nbsp; ".join(f"<b>{escape(str(k).replace('_', ' ').title())}:</b> {escape(str(v))}" for k, v in summary.items())
        story.extend([Paragraph(summary_text, styles["Normal"]), Spacer(1, 4 * mm)])

    data = [[Paragraph(f"<b>{escape(str(h))}</b>", head_style) for h in headers]]
    for row in rows[:500]:
        data.append([Paragraph(escape(str(c)), cell_style) for c in row])
    if len(data) == 1:
        data.append([Paragraph("No records found for this filter.", cell_style)] + [Paragraph("", cell_style)] * (len(headers) - 1))

    total_width = 273 * mm
    col_width = total_width / max(len(headers), 1)
    table = Table(data, colWidths=[col_width] * len(headers), repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#102744")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f7f9fc")]),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d8e0e8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(table)
    doc.build(story)
    filename = title.lower().replace(" ", "_") + ".pdf"
    response = HttpResponse(buffer.getvalue(), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response
