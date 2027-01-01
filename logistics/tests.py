import hashlib
import hmac
import json
from datetime import date
from decimal import Decimal
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image
from django.contrib.auth.models import User
from django.core import mail
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from .forms import PaymentForm
from .models import (
    ActivityLog, Booking, Branch, CityRoute, CustomerProfile, Delivery,
    Feedback, NotificationLog, ParcelType, Payment, QuoteRequest, Shipment,
    ShipmentStatusHistory, ShippingRate, SiteSetting, StaffProfile, SupportTicket,
)
from .pricing import price_booking


def _make_png_file(name="proof.png"):
    buf = BytesIO()
    Image.new("RGB", (20, 20), color=(20, 120, 80)).save(buf, format="PNG")
    buf.seek(0)
    return SimpleUploadedFile(name, buf.read(), content_type="image/png")


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class SeenuTransportsTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username="rahul", password="SafePass123!", email="rahul@example.com")
        CustomerProfile.objects.create(user=self.customer, full_name="Rahul Patel", mobile_number="9876543210")
        self.other_customer = User.objects.create_user(username="amit", password="SafePass123!", email="amit@example.com")
        self.admin = User.objects.create_superuser(username="adminuser", password="SafePass123!", email="admin@example.com")
        self.staff = User.objects.create_user(username="operator", password="SafePass123!", email="staff@example.com", is_staff=True)
        StaffProfile.objects.create(user=self.staff, employee_code="EMP001", designation="Delivery Executive")

    def create_booking(self, customer=None, weight="5.00", city_a="Ahmedabad", city_b="Surat"):
        booking = Booking.objects.create(
            customer=customer or self.customer,
            sender_name="Rahul Patel",
            sender_mobile="9876543210",
            sender_address="SG Highway, Ahmedabad",
            receiver_name="Amit Shah",
            receiver_mobile="9876543211",
            pickup_address="Ahmedabad Hub",
            pickup_city=city_a,
            delivery_address="Surat Center",
            delivery_city=city_b,
            parcel_type="Box",
            parcel_weight=weight,
            parcel_dimensions="30 x 20 x 15 cm",
            parcel_description="Books and files",
            booking_date=date.today(),
        )
        route = CityRoute.objects.filter(pickup_city__name=city_a, delivery_city__name=city_b).first()
        if route:
            price_booking(booking, city_route=route)
        return booking

    def confirm(self, booking):
        if booking.total_charge > 0 and not booking.payment_received:
            Payment.objects.create(
                booking=booking, amount=booking.total_charge,
                method=Payment.Method.CASH, status=Payment.Status.SUCCESSFUL,
                transaction_reference=f"offline-{booking.pk}",
            )
        self.client.force_login(self.admin)
        self.client.post(reverse("confirm_booking", args=[booking.pk]))
        booking.refresh_from_db()
        return booking

    # --- Auth & Registration ---
    def test_registration_creates_profile_and_sends_welcome_email(self):
        response = self.client.post(reverse("register"), {
            "username": "newuser",
            "full_name": "New User",
            "email": "new@example.com",
            "mobile_number": "9876543212",
            "password1": "A-strong-password-927",
            "password2": "A-strong-password-927",
        })
        self.assertRedirects(response, reverse("dashboard"))
        self.assertTrue(CustomerProfile.objects.filter(user__username="newuser").exists())
        self.assertTrue(any("welcome" in m.subject.lower() for m in mail.outbox))

    def test_password_reset_and_change_pages_render(self):
        for name in ("password_reset", "password_reset_done", "password_reset_complete"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("password_change")).status_code, 200)

    # --- Public & Dashboard Pages ---
    def test_all_main_pages_render_for_correct_roles(self):
        for name in ("home", "about", "services", "cargo_transportation", "warehousing", "relocation", "branches", "contact", "quote_request", "support", "scan_qr", "track"):
            with self.subTest(public=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

        self.client.force_login(self.customer)
        for name in ("dashboard", "profile", "booking_list", "customer_shipments", "create_booking", "feedback", "support"):
            with self.subTest(customer=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

        self.client.force_login(self.staff)
        for name in ("staff_dashboard", "staff_shipments", "staff_deliveries"):
            with self.subTest(staff=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

        self.client.force_login(self.admin)
        for name in ("admin_dashboard", "customers", "manage_staff", "manage_bookings", "manage_shipments", "manage_deliveries", "manage_payments", "manage_pricing", "manage_branches", "manage_feedback", "manage_tickets", "manage_content", "activity_logs", "backup_restore", "reports"):
            with self.subTest(admin=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    # --- RBAC & Security ---
    def test_customer_and_staff_cannot_access_admin_panel(self):
        self.client.force_login(self.customer)
        resp = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(resp.status_code, 302)

        self.client.force_login(self.staff)
        for name in ("admin_dashboard", "manage_pricing", "manage_staff", "manage_payments", "backup_restore", "manage_content"):
            with self.subTest(blocked_for_staff=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 403)

    def test_staff_cannot_update_unassigned_shipment_or_delivery(self):
        booking = self.confirm(self.create_booking())
        shipment = booking.shipment
        delivery = booking.delivery
        self.client.force_login(self.staff)

        # POST to unassigned shipment should 404
        resp = self.client.post(reverse("staff_shipments"), {
            "shipment_id": shipment.pk,
            "current_status": Shipment.Status.IN_TRANSIT,
            "current_location": "Unauthorized",
            "public_location": "Nowhere",
            "status_description": "Attempt",
        })
        self.assertEqual(resp.status_code, 404)
        shipment.refresh_from_db()
        self.assertEqual(shipment.current_status, Shipment.Status.CONFIRMED)

        # POST to unassigned delivery should 404
        resp = self.client.post(reverse("staff_deliveries"), {
            "delivery_id": delivery.pk,
            "delivery_status": "Delivered",
            "receiver_name": "Wrong",
        })
        self.assertEqual(resp.status_code, 404)
        delivery.refresh_from_db()
        self.assertEqual(delivery.delivery_status, "Pending")

    def test_assigned_staff_can_update_shipment_and_upload_delivery_proof(self):
        booking = self.confirm(self.create_booking())
        booking.assigned_staff = self.staff
        booking.save(update_fields=["assigned_staff"])
        shipment = booking.shipment
        delivery = booking.delivery
        self.client.force_login(self.staff)

        resp = self.client.post(reverse("staff_shipments"), {
            "shipment_id": shipment.pk,
            "current_status": Shipment.Status.REACHED_BRANCH,
            "current_location": "Surat Branch Hub",
            "public_location": "Surat",
            "status_description": "Arrived at destination branch.",
        })
        self.assertRedirects(resp, reverse("staff_shipments"))
        shipment.refresh_from_db()
        self.assertEqual(shipment.current_status, Shipment.Status.REACHED_BRANCH)

        with TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            # Reject invalid non-image upload
            bad = SimpleUploadedFile("bad.txt", b"not an image", content_type="text/plain")
            resp_bad = self.client.post(reverse("staff_deliveries"), {
                "delivery_id": delivery.pk,
                "delivery_status": "Delivered",
                "receiver_name": "Amit Shah",
                "proof_image": bad,
            })
            self.assertEqual(resp_bad.status_code, 200)
            delivery.refresh_from_db()
            self.assertEqual(delivery.delivery_status, "Pending")

            # Accept valid PNG image
            resp_ok = self.client.post(reverse("staff_deliveries"), {
                "delivery_id": delivery.pk,
                "delivery_status": "Delivered",
                "receiver_name": "Amit Shah",
                "remarks": "Signed at reception.",
                "proof_image": _make_png_file(),
            })
            self.assertRedirects(resp_ok, reverse("staff_deliveries"))
            delivery.refresh_from_db()
            shipment.refresh_from_db()
            self.assertEqual(delivery.delivery_status, "Delivered")
            self.assertTrue(bool(delivery.proof_image))
            self.assertEqual(shipment.current_status, Shipment.Status.DELIVERED)

    def test_customer_isolation_on_bookings_qr_invoice_receipt(self):
        booking = self.confirm(self.create_booking())
        payment = booking.payments.first()
        self.client.force_login(self.other_customer)
        self.assertEqual(self.client.get(reverse("booking_detail", args=[booking.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("download_qr", args=[booking.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("download_invoice", args=[booking.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("download_payment_receipt", args=[payment.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("payment_page", args=[booking.pk])).status_code, 403)

    # --- Booking, Modify, Cancel, Pricing, GST ---
    def test_booking_gst_disabled_by_default_and_configurable_by_admin(self):
        rate = ShippingRate.current()
        self.assertFalse(rate.gst_enabled)
        self.assertEqual(rate.gst_percent, Decimal("0.00"))

        booking = self.create_booking()
        self.assertEqual(booking.gst_amount, Decimal("0.00"))
        self.assertEqual(booking.shipping_charge, Decimal("500.00"))

        # Admin enables GST 18% and base charge ₹20
        self.client.force_login(self.admin)
        self.client.post(reverse("manage_pricing"), {
            "action": "update_rate",
            "base_charge": "20.00",
            "per_km_rate": "2.00",
            "per_kg_rate": "20.00",
            "use_osrm_distance_pricing": "on",
            "gst_enabled": "on",
            "gst_percent": "18.00",
        })
        rate.refresh_from_db()
        self.assertTrue(rate.gst_enabled)
        self.assertEqual(rate.gst_percent, Decimal("18.00"))

        booking2 = self.create_booking()
        # 20 base + 400 route + 100 weight = 520; 18% GST = 93.60; total = 613.60
        self.assertEqual(booking2.shipping_charge, Decimal("520.00"))
        self.assertEqual(booking2.gst_amount, Decimal("93.60"))
        self.assertEqual(booking2.total_charge, Decimal("613.60"))

    def test_booking_edit_and_cancel_workflow(self):
        booking = self.create_booking()
        self.client.force_login(self.customer)
        resp = self.client.post(reverse("edit_booking", args=[booking.pk]), {
            "sender_name": "Rahul Updated",
            "sender_mobile": "9876543210",
            "sender_address": "New sender addr",
            "receiver_name": "Amit Shah",
            "receiver_mobile": "9876543211",
            "pickup_address": "Ahmedabad Hub",
            "pickup_city": "Ahmedabad",
            "delivery_address": "Surat Center",
            "delivery_city": "Surat",
            "parcel_type": "Box",
            "parcel_weight": "5.00",
            "parcel_dimensions": "40x20x20",
            "parcel_description": "Updated desc",
            "booking_date": date.today().isoformat(),
            "special_instructions": "Call before pickup",
        })
        self.assertRedirects(resp, reverse("booking_detail", args=[booking.pk]))
        booking.refresh_from_db()
        self.assertEqual(booking.sender_name, "Rahul Updated")

        cancel_resp = self.client.post(reverse("cancel_booking", args=[booking.pk]), {"cancellation_reason": "Plan changed"})
        self.assertRedirects(cancel_resp, reverse("booking_detail", args=[booking.pk]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CANCELLED)
        self.assertTrue(NotificationLog.objects.filter(booking=booking, event="cancelled").exists())

    # --- OSRM Routing & Estimate API ---
    @patch("logistics.views.calculate_osrm_route")
    @patch("logistics.views.geocode_address")
    def test_osrm_estimate_api_and_booking_fallback(self, mock_geo, mock_osrm):
        mock_geo.side_effect = [
            {"lat": Decimal("23.022500"), "lng": Decimal("72.571400"), "display_name": "Ahmedabad"},
            {"lat": Decimal("19.076000"), "lng": Decimal("72.877700"), "display_name": "Mumbai"},
        ]
        mock_osrm.return_value = {
            "distance_km": Decimal("524.00"),
            "duration_minutes": 480,
            "geometry": [[23.0225, 72.5714], [21.1702, 72.8311], [19.0760, 72.8777]],
            "pickup_lat": Decimal("23.022500"),
            "pickup_lng": Decimal("72.571400"),
            "delivery_lat": Decimal("19.076000"),
            "delivery_lng": Decimal("72.877700"),
        }
        self.client.force_login(self.customer)
        resp = self.client.post(reverse("estimate_route_api"), {
            "pickup_address": "CG Road",
            "pickup_city": "Ahmedabad",
            "delivery_address": "Andheri",
            "delivery_city": "Mumbai",
            "parcel_type": "Box",
            "parcel_weight": "5.00",
        })
        self.assertEqual(resp.status_code, 200)
        data = resp.json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["distance_km"], "524.00")
        self.assertEqual(data["distance_source"], "osrm")
        self.assertIsNotNone(data["route"])

    # --- Razorpay Payment Verification & Webhook ---
    @override_settings(RAZORPAY_KEY_ID="rzp_test_123", RAZORPAY_KEY_SECRET="test_secret_xyz", RAZORPAY_WEBHOOK_SECRET="whsec_abc")
    @patch("logistics.views.create_razorpay_order")
    def test_razorpay_order_verify_and_duplicate_guard(self, mock_order):
        mock_order.return_value = {"id": "order_test_001", "amount": 50000, "currency": "INR"}
        booking = self.create_booking()
        self.client.force_login(self.customer)

        resp = self.client.post(reverse("payment_page", args=[booking.pk]), {"method": Payment.Method.RAZORPAY})
        self.assertContains(resp, "order_test_001")
        payment = Payment.objects.get(booking=booking, gateway_order_id="order_test_001")
        self.assertEqual(payment.status, Payment.Status.PENDING)

        # Invalid signature rejected
        bad_resp = self.client.post(reverse("razorpay_verify", args=[booking.pk]), {
            "razorpay_order_id": "order_test_001",
            "razorpay_payment_id": "pay_bad_001",
            "razorpay_signature": "invalid_sig",
        })
        self.assertEqual(bad_resp.status_code, 400)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.PENDING)

        # Valid HMAC signature confirms booking
        sig = hmac.new(b"test_secret_xyz", b"order_test_001|pay_good_001", hashlib.sha256).hexdigest()
        ok_resp = self.client.post(reverse("razorpay_verify", args=[booking.pk]), {
            "razorpay_order_id": "order_test_001",
            "razorpay_payment_id": "pay_good_001",
            "razorpay_signature": sig,
        })
        self.assertEqual(ok_resp.status_code, 200)
        self.assertTrue(ok_resp.json()["ok"])
        payment.refresh_from_db()
        booking.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.SUCCESSFUL)
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertTrue(booking.tracking_id)

        # Duplicate verification returns OK without error or second booking confirmation
        dup_resp = self.client.post(reverse("razorpay_verify", args=[booking.pk]), {
            "razorpay_order_id": "order_test_001",
            "razorpay_payment_id": "pay_good_001",
            "razorpay_signature": sig,
        })
        self.assertEqual(dup_resp.status_code, 200)
        self.assertEqual(NotificationLog.objects.filter(booking=booking, event="confirmed").count(), 1)

    @override_settings(RAZORPAY_WEBHOOK_SECRET="whsec_abc")
    def test_razorpay_webhook_verifies_hmac_and_confirms(self):
        booking = self.create_booking()
        Payment.objects.create(booking=booking, amount=booking.total_charge, method=Payment.Method.RAZORPAY, status=Payment.Status.PENDING, gateway_order_id="order_wh_001")
        body = json.dumps({
            "event": "payment.captured",
            "payload": {"payment": {"entity": {"order_id": "order_wh_001", "id": "pay_wh_001"}}},
        }).encode("utf-8")

        # Bad signature rejected
        self.assertEqual(self.client.post(reverse("razorpay_webhook"), body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE="bad").status_code, 400)

        sig = hmac.new(b"whsec_abc", body, hashlib.sha256).hexdigest()
        resp = self.client.post(reverse("razorpay_webhook"), body, content_type="application/json", HTTP_X_RAZORPAY_SIGNATURE=sig)
        self.assertEqual(resp.status_code, 200)
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)

    # --- Manual UPI & COD Preserved ---
    def test_manual_upi_and_cod_workflows_preserved(self):
        booking = self.create_booking()
        self.client.force_login(self.customer)
        with override_settings(UPI_VPA="seenu@upi"):
            self.client.post(reverse("payment_page", args=[booking.pk]), {"method": Payment.Method.UPI})
            self.client.post(reverse("payment_page", args=[booking.pk]), {"action": "submit_upi", "upi_transaction_id": "UPI123456789"})
        payment = Payment.objects.get(booking=booking)
        self.client.force_login(self.admin)
        self.client.post(reverse("verify_upi_payment", args=[payment.pk]))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)

        # COD flow
        cod_booking = self.create_booking()
        self.client.force_login(self.customer)
        self.client.post(reverse("payment_page", args=[cod_booking.pk]), {"method": Payment.Method.COD})
        cod_booking.refresh_from_db()
        self.assertEqual(cod_booking.status, Booking.Status.CONFIRMED)
        cod_pay = Payment.objects.get(booking=cod_booking, method=Payment.Method.COD)
        self.client.force_login(self.admin)
        self.client.post(reverse("collect_cod_payment", args=[cod_pay.pk]))
        cod_pay.refresh_from_db()
        self.assertEqual(cod_pay.status, Payment.Status.SUCCESSFUL)

    # --- PDF Invoice, Receipt & QR ---
    def test_pdf_invoice_and_payment_receipt_and_qr_download(self):
        booking = self.create_booking()
        with TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            self.confirm(booking)
            payment = booking.payments.first()
            self.client.force_login(self.customer)

            inv = self.client.get(reverse("download_invoice", args=[booking.pk]))
            self.assertEqual(inv.status_code, 200)
            self.assertTrue(inv.content.startswith(b"%PDF"))

            rec = self.client.get(reverse("download_payment_receipt", args=[payment.pk]))
            self.assertEqual(rec.status_code, 200)
            self.assertTrue(rec.content.startswith(b"%PDF"))

            qr = self.client.get(reverse("download_qr", args=[booking.pk]))
            self.assertEqual(qr.status_code, 200)
            self.assertEqual(qr["Content-Type"], "image/png")
            qr.close()

    # --- Feedback, Support, Branches, CMS, Staff Creation, Reports, Backups ---
    def test_feedback_support_branches_cms_and_staff_management(self):
        self.client.force_login(self.customer)
        self.client.post(reverse("feedback"), {"rating": 5, "title": "Fast Service", "comment": "Very happy!"})
        self.assertEqual(Feedback.objects.count(), 1)
        self.assertContains(self.client.get(reverse("home")), "Fast Service")

        self.client.post(reverse("support"), {"category": "complaint", "name": "Rahul", "email": "rahul@example.com", "subject": "Delay inquiry", "message": "Checking status"})
        self.assertEqual(SupportTicket.objects.count(), 1)

        self.client.force_login(self.admin)
        self.client.post(reverse("manage_branches"), {
            "name": "Ahmedabad Main",
            "code": "AMD01",
            "city": "Ahmedabad",
            "address": "Ashram Road",
            "phone": "9876543210",
            "email": "amd@example.com",
            "opening_hours": "9-7",
            "is_active": "on",
        })
        self.assertEqual(Branch.objects.count(), 1)
        self.assertContains(self.client.get(reverse("branches")), "Ahmedabad Main")

        self.client.post(reverse("manage_content"), {
            "company_name": "Seenu Transports",
            "tagline": "Swift and Safe",
            "phone": "+91 90000 11111",
            "email": "hello@seenutransports.example",
            "address": "Ahmedabad, Gujarat",
            "service_hours": "Mon-Sat 9-7",
            "hero_title": "Ship Faster Today",
            "hero_subtitle": "Best cargo system.",
            "about_heading": "Trusted Logistics",
            "about_body": "About body.",
            "footer_text": "© 2027 Seenu Transports",
        })
        self.assertContains(self.client.get(reverse("home")), "Ship Faster Today")

        self.client.post(reverse("manage_staff"), {
            "action": "create",
            "username": "driver2",
            "full_name": "Driver Two",
            "email": "driver2@example.com",
            "phone": "9876543299",
            "employee_code": "EMP002",
            "designation": "Driver",
            "password": "StrongPassword123!",
        })
        self.assertTrue(User.objects.filter(username="driver2", is_staff=True, is_superuser=False).exists())
        self.assertTrue(ActivityLog.objects.exists())

    def test_reports_csv_and_pdf_exports_and_backup_creation(self):
        self.confirm(self.create_booking())
        self.client.force_login(self.admin)
        for rtype in ("bookings", "revenue", "payments", "deliveries", "customers"):
            csv_resp = self.client.get(reverse("reports"), {"type": rtype, "period": "monthly", "export": "csv"})
            self.assertEqual(csv_resp.status_code, 200)
            self.assertIn("text/csv", csv_resp["Content-Type"])
            pdf_resp = self.client.get(reverse("reports"), {"type": rtype, "period": "yearly", "export": "pdf"})
            self.assertEqual(pdf_resp.status_code, 200)
            self.assertTrue(pdf_resp.content.startswith(b"%PDF"))

        with TemporaryDirectory() as tmp_backup:
            import sqlite3
            from contextlib import closing
            from pathlib import Path
            fake_db = Path(tmp_backup) / "source.sqlite3"
            with closing(sqlite3.connect(fake_db)) as conn:
                conn.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT)")
                conn.execute("INSERT INTO sample (name) VALUES ('ok')")
                conn.commit()
            with override_settings(
                BACKUP_DIR=tmp_backup,
                DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(fake_db)}},
            ):
                resp = self.client.post(reverse("backup_restore"), {"action": "create_backup"})
                self.assertRedirects(resp, reverse("backup_restore"))
                page = self.client.get(reverse("backup_restore"))
                self.assertContains(page, "db_backup_")

    def test_public_tracking_shows_stepper_and_hides_private_addresses(self):
        booking = self.confirm(self.create_booking())
        shipment = booking.shipment
        shipment.current_status = Shipment.Status.REACHED_BRANCH
        shipment.public_location = "Surat Hub"
        shipment.current_location = "Private Warehouse Gate 9"
        shipment.internal_notes = "Secret internal note"
        shipment.save()
        resp = self.client.get(reverse("track"), {"tracking_id": booking.tracking_id})
        self.assertContains(resp, "Reached Branch")
        self.assertContains(resp, "Surat Hub")
        self.assertNotContains(resp, "Private Warehouse Gate 9")
        self.assertNotContains(resp, "Secret internal note")

    def test_admin_can_reject_unpaid_pending_booking(self):
        booking = self.create_booking()
        self.client.force_login(self.admin)
        resp = self.client.post(reverse("reject_booking", args=[booking.pk]), {"rejection_reason": "Area not serviceable"})
        self.assertRedirects(resp, reverse("manage_bookings"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.REJECTED)

    def test_404_custom_page(self):
        with override_settings(DEBUG=False, SECRET_KEY="x" * 60, ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False):
            response = self.client.get("/does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)

    def test_csrf_enforced_on_booking(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.customer)
        self.assertEqual(csrf_client.post(reverse("create_booking"), {}).status_code, 403)
