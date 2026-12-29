from datetime import date
from decimal import Decimal
from tempfile import TemporaryDirectory
from django.contrib.auth.models import User
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from .forms import PaymentForm, ShipmentForm
from .models import Booking, CustomerProfile, Delivery, NotificationLog, Payment, QuoteRequest, Shipment, ShipmentStatusHistory, ShippingRate
from .pricing import price_booking


@override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class ParcelWorkflowTests(TestCase):
    def setUp(self):
        self.customer = User.objects.create_user(username="rahul", password="SafePass123!", email="rahul@example.com")
        CustomerProfile.objects.create(user=self.customer, full_name="Rahul Patel", mobile_number="9876543210")
        self.other_customer = User.objects.create_user(username="amit", password="SafePass123!")
        self.staff = User.objects.create_user(username="operator", password="SafePass123!", is_staff=True)

    def create_booking(self):
        return Booking.objects.create(customer=self.customer, sender_name="Rahul Patel", sender_mobile="9876543210", receiver_name="Amit Shah", receiver_mobile="9876543211", pickup_address="Ahmedabad", delivery_address="Surat", parcel_type="Box", parcel_weight="5.00", booking_date=date.today())

    def test_registration_creates_customer_profile_and_logs_in(self):
        response = self.client.post(reverse("register"), {"username": "newuser", "full_name": "New User", "email": "new@example.com", "mobile_number": "9876543212", "password1": "A-strong-password-927", "password2": "A-strong-password-927"})
        self.assertRedirects(response, reverse("dashboard"))
        self.assertTrue(User.objects.filter(username="newuser").exists())
        self.assertTrue(CustomerProfile.objects.filter(user__username="newuser").exists())

    def test_customer_can_submit_booking_and_logout(self):
        self.client.force_login(self.customer)
        response = self.client.post(reverse("create_booking"), {"sender_name": "Rahul Patel", "sender_mobile": "9876543210", "receiver_name": "Amit Shah", "receiver_mobile": "9876543211", "pickup_address": "Ahmedabad", "delivery_address": "Surat", "parcel_type": "Box", "parcel_weight": "5.00", "booking_date": date.today().isoformat()})
        self.assertEqual(response.status_code, 302)
        booking = Booking.objects.get(customer=self.customer)
        self.assertEqual(booking.status, Booking.Status.PENDING)
        self.assertEqual(NotificationLog.objects.filter(booking=booking, event="submitted").count(), 1)
        self.assertTrue(mail.outbox)
        self.assertEqual(mail.outbox[-1].to, [self.customer.email])
        self.assertIn("booking request received", mail.outbox[-1].body.lower())
        self.assertContains(self.client.get(reverse("booking_detail", args=[booking.pk])), "Booking history")
        self.assertRedirects(self.client.post(reverse("logout")), reverse("home"))

    def test_customer_cannot_open_another_customers_booking(self):
        booking = Booking.objects.create(customer=self.other_customer, sender_name="Amit", sender_mobile="9876543211", receiver_name="Friend", receiver_mobile="9876543212", pickup_address="Surat", delivery_address="Vadodara", parcel_type="Parcel", parcel_weight="1.00")
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("booking_detail", args=[booking.pk])).status_code, 403)

    def test_staff_confirmation_generates_tracking_and_tracking_page_shows_status(self):
        booking = self.create_booking()
        self.client.force_login(self.staff)
        response = self.client.post(reverse("confirm_booking", args=[booking.pk]))
        self.assertRedirects(response, reverse("manage_bookings"))
        booking.refresh_from_db()
        self.assertEqual(booking.status, Booking.Status.CONFIRMED)
        self.assertRegex(booking.tracking_id, r"^ST\d{10}$")
        self.assertTrue(Shipment.objects.filter(booking=booking).exists())
        self.assertTrue(Delivery.objects.filter(booking=booking).exists())
        response = self.client.get(reverse("track"), {"tracking_id": booking.tracking_id})
        self.assertContains(response, booking.tracking_id)
        self.assertContains(response, "Booking Confirmed")

    def test_staff_can_update_shipment_and_delivery(self):
        booking = self.create_booking()
        booking.assign_tracking_id()
        booking.status = Booking.Status.CONFIRMED
        booking.save()
        shipment = Shipment.objects.create(booking=booking)
        delivery = Delivery.objects.create(booking=booking)
        self.client.force_login(self.staff)
        response = self.client.post(reverse("manage_shipments"), {"shipment_id": shipment.pk, "current_status": Shipment.Status.DELIVERED, "current_location": "Surat", "status_description": "Delivered to recipient."})
        self.assertRedirects(response, reverse("manage_shipments"))
        shipment.refresh_from_db()
        self.assertEqual(shipment.current_status, Shipment.Status.DELIVERED)
        delivery.refresh_from_db()
        self.assertEqual(delivery.delivery_status, "Delivered")
        self.assertEqual(delivery.receiver_name, booking.receiver_name)
        self.assertTrue(ShipmentStatusHistory.objects.filter(shipment__booking=booking, new_status=Shipment.Status.DELIVERED).exists())
        self.assertTrue(NotificationLog.objects.filter(booking=booking, event="delivered").exists())

    def test_non_staff_cannot_open_staff_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('admin_dashboard')}")

    def test_main_pages_render(self):
        for name in ("home", "about", "services", "cargo_transportation", "warehousing", "relocation", "branches", "contact", "quote_request", "scan_qr", "track"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(reverse("dashboard")).status_code, 200)
        self.assertEqual(self.client.get(reverse("profile")).status_code, 200)
        self.client.force_login(self.staff)
        for name in ("admin_dashboard", "customers", "manage_bookings", "manage_shipments", "manage_deliveries", "manage_payments", "reports"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_public_quote_request_accepts_valid_data_and_prefills_service(self):
        response = self.client.get(reverse("quote_request"), {"service": "warehousing"})
        self.assertContains(response, 'value="warehousing" selected')
        response = self.client.post(reverse("quote_request"), {"name": "Asha Patel", "email": "asha@example.com", "phone": "9876543210", "service": "transport", "origin": "City A", "destination": "City B", "shipment_details": "Two cartons, about 10 kg"})
        self.assertRedirects(response, reverse("quote_request"))
        self.assertEqual(QuoteRequest.objects.count(), 1)
        self.assertEqual(QuoteRequest.objects.get().service, QuoteRequest.Service.TRANSPORT)

    def test_public_quote_request_rejects_missing_or_invalid_data(self):
        response = self.client.post(reverse("quote_request"), {"name": "", "email": "not-an-email", "phone": "bad", "service": "other", "shipment_details": ""})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(QuoteRequest.objects.count(), 0)
        self.assertContains(response, "This field is required", status_code=200)

    def test_guest_can_view_quote_form_but_booking_requires_login(self):
        self.assertEqual(self.client.get(reverse("quote_request")).status_code, 200)
        response = self.client.get(reverse("create_booking"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('create_booking')}")

    def test_invalid_booking_weight_is_rejected_and_csrf_is_required(self):
        self.client.force_login(self.customer)
        response = self.client.post(reverse("create_booking"), {"sender_name": "Rahul", "sender_mobile": "9876543210", "receiver_name": "Amit", "receiver_mobile": "9876543211", "pickup_address": "A", "delivery_address": "B", "parcel_type": "Box", "parcel_weight": "0", "booking_date": date.today().isoformat()})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(Booking.objects.count(), 0)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.customer)
        self.assertEqual(csrf_client.post(reverse("create_booking"), {}).status_code, 403)

    def test_booking_form_shows_all_fields_and_rejects_missing_or_invalid_mobile(self):
        self.client.force_login(self.customer)
        page = self.client.get(reverse("create_booking"))
        for label in ("Sender name", "Sender mobile", "Receiver name", "Receiver mobile", "Pickup address", "Delivery address", "Parcel type", "Parcel weight", "Booking date"):
            with self.subTest(label=label):
                self.assertContains(page, label)
        response = self.client.post(reverse("create_booking"), {"sender_name": "Rahul", "sender_mobile": "abc", "receiver_name": "Amit", "receiver_mobile": "9876543211", "pickup_address": "A", "delivery_address": "B", "parcel_type": "Box", "parcel_weight": "1", "booking_date": date.today().isoformat()})
        self.assertContains(response, "Enter a valid mobile number.")
        response = self.client.post(reverse("create_booking"), {"sender_name": "", "sender_mobile": "9876543210", "receiver_name": "Amit", "receiver_mobile": "9876543211", "pickup_address": "A", "delivery_address": "B", "parcel_type": "Box", "parcel_weight": "1", "booking_date": date.today().isoformat()})
        self.assertContains(response, "This field is required.")
        self.assertFalse(Booking.objects.filter(customer=self.customer).exists())

    def test_rejection_sends_notification_once(self):
        booking = self.create_booking()
        self.client.force_login(self.staff)
        self.assertRedirects(self.client.post(reverse("reject_booking", args=[booking.pk])), reverse("manage_bookings"))
        self.assertEqual(NotificationLog.objects.filter(booking=booking, event="rejected").count(), 1)
        self.client.post(reverse("reject_booking", args=[booking.pk]))
        self.assertEqual(NotificationLog.objects.filter(booking=booking, event="rejected").count(), 1)

    def confirm(self, booking):
        self.client.force_login(self.staff)
        self.client.post(reverse("confirm_booking", args=[booking.pk]))
        booking.refresh_from_db()
        return booking

    def test_confirmation_creates_tracking_qr_invoice_and_one_email(self):
        booking = self.create_booking()
        with TemporaryDirectory() as media_dir, override_settings(MEDIA_ROOT=media_dir):
            self.confirm(booking)
            booking.refresh_from_db()
            booking.shipment.refresh_from_db()
            self.assertTrue(booking.invoice_number)
            self.assertTrue(booking.invoice_date)
            self.assertTrue(booking.shipment.qr_code)
            self.assertTrue(booking.shipment.qr_code.storage.exists(booking.shipment.qr_code.name))
            self.assertEqual(NotificationLog.objects.filter(booking=booking, event="confirmed").count(), 1)
            self.client.force_login(self.customer)
            self.assertContains(self.client.get(reverse("booking_detail", args=[booking.pk])), "Scan to track")
            self.client.force_login(self.staff)
            self.client.post(reverse("confirm_booking", args=[booking.pk]))
            self.assertEqual(NotificationLog.objects.filter(booking=booking, event="confirmed").count(), 1)
            response = self.client.get(reverse("download_qr", args=[booking.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            response.close()
            response = self.client.get(reverse("download_invoice", args=[booking.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.content.startswith(b"%PDF"))
            self.assertIn(booking.invoice_number.encode(), response["Content-Disposition"].encode())

    def test_invoice_and_qr_are_restricted_to_booking_owner_or_staff(self):
        booking = self.create_booking()
        self.confirm(booking)
        self.client.force_login(self.other_customer)
        self.assertEqual(self.client.get(reverse("download_qr", args=[booking.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("download_invoice", args=[booking.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse("booking_detail", args=[booking.pk])).status_code, 403)

    def test_shipment_status_updates_record_history_and_public_tracking_hides_addresses(self):
        booking = self.create_booking()
        booking.pickup_address = "12 Private Road, Ahmedabad"
        booking.save(update_fields=["pickup_address"])
        booking = self.confirm(booking)
        shipment = booking.shipment
        starting_history = shipment.history.count()
        response = self.client.post(reverse("manage_shipments"), {"shipment_id": shipment.pk, "current_status": Shipment.Status.IN_TRANSIT, "current_location": "Private street 12", "public_location": "Ahmedabad", "current_latitude": "23.022500", "current_longitude": "72.571400", "pickup_latitude": "23.022500", "pickup_longitude": "72.571400", "destination_latitude": "21.170200", "destination_longitude": "72.831100", "status_description": "The parcel is in transit.", "internal_notes": "Staff-only note"})
        self.assertRedirects(response, reverse("manage_shipments"))
        shipment.refresh_from_db()
        self.assertEqual(shipment.current_status, Shipment.Status.IN_TRANSIT)
        self.assertEqual(shipment.history.count(), starting_history + 1)
        entry = shipment.history.latest("created_at")
        self.assertEqual(entry.previous_status, Shipment.Status.CONFIRMED)
        self.assertEqual(entry.new_status, Shipment.Status.IN_TRANSIT)
        self.assertEqual(entry.updated_by, self.staff)
        response = self.client.get(reverse("track"), {"tracking_id": booking.tracking_id})
        self.assertContains(response, "Ahmedabad")
        self.assertContains(response, "The parcel is in transit.")
        self.assertNotContains(response, "Private street 12")
        self.assertNotContains(response, booking.pickup_address)
        self.assertNotContains(response, "Staff-only note")

    def test_invalid_map_coordinates_are_rejected_without_update(self):
        booking = self.confirm(self.create_booking())
        shipment = booking.shipment
        response = self.client.post(reverse("manage_shipments"), {"shipment_id": shipment.pk, "current_status": Shipment.Status.IN_TRANSIT, "current_latitude": "91", "current_longitude": "10", "status_description": "Moving"})
        self.assertEqual(response.status_code, 200)
        shipment.refresh_from_db()
        self.assertEqual(shipment.current_status, Shipment.Status.CONFIRMED)

    def test_staff_operation_forms_are_prefilled_per_shipment(self):
        booking = self.confirm(self.create_booking())
        response = self.client.get(reverse("manage_shipments"))
        self.assertContains(response, 'option value="Booking Confirmed" selected')
        response = self.client.get(reverse("manage_deliveries"))
        self.assertContains(response, 'option value="Pending" selected')

    def test_payment_records_validate_online_and_refunds_and_revenue_is_actual(self):
        booking = self.confirm(self.create_booking())
        booking.shipping_charge = Decimal("500.00")
        booking.save(update_fields=["shipping_charge"])
        paid_payment = Payment.objects.create(booking=booking, amount=Decimal("400.00"), method=Payment.Method.UPI, status=Payment.Status.PAID, transaction_reference="upi-verified")
        Payment.objects.create(booking=booking, amount=Decimal("50.00"), method=Payment.Method.BANK_TRANSFER, status=Payment.Status.REFUNDED, transaction_reference="refund", refund_of=paid_payment)
        invalid_online = PaymentForm({"amount": "20", "method": Payment.Method.ONLINE, "status": Payment.Status.PAID}, booking=booking)
        self.assertFalse(invalid_online.is_valid())
        invalid_refund = PaymentForm({"amount": "400", "method": Payment.Method.CASH, "status": Payment.Status.REFUNDED, "refund_of": paid_payment.pk}, booking=booking)
        self.assertFalse(invalid_refund.is_valid())
        valid_refund = PaymentForm({"amount": "100", "method": Payment.Method.CASH, "status": Payment.Status.REFUNDED, "refund_of": paid_payment.pk}, booking=booking)
        self.assertTrue(valid_refund.is_valid(), valid_refund.errors)
        self.client.force_login(self.staff)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertEqual(response.context["counts"]["actual_payment_revenue"], Decimal("350.00"))
        invoice = self.client.get(reverse("download_invoice", args=[booking.pk]))
        self.assertEqual(invoice.status_code, 200)

    def test_customer_can_request_payment_option_and_staff_can_verify_upi(self):
        booking = self.confirm(self.create_booking())
        booking.shipping_charge = Decimal("500.00")
        booking.save(update_fields=["shipping_charge"])
        self.client.force_login(self.customer)
        detail = self.client.get(reverse("booking_detail", args=[booking.pk]))
        self.assertContains(detail, "UPI / Google Pay")
        response = self.client.post(reverse("request_payment_method", args=[booking.pk]), {"method": Payment.Method.UPI})
        self.assertRedirects(response, reverse("booking_detail", args=[booking.pk]))
        payment = Payment.objects.get(booking=booking)
        self.assertEqual(payment.amount, Decimal("500.00"))
        self.assertEqual(payment.status, Payment.Status.PENDING)
        self.assertEqual(payment.method, Payment.Method.UPI)
        self.client.post(reverse("request_payment_method", args=[booking.pk]), {"method": Payment.Method.BANK_TRANSFER})
        self.assertEqual(Payment.objects.filter(booking=booking).count(), 1)
        payment.refresh_from_db()
        self.assertEqual(payment.method, Payment.Method.BANK_TRANSFER)
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("manage_payments"), {"payment_id": payment.pk}), "Review payment")
        response = self.client.post(reverse("manage_payments"), {"payment_id": payment.pk, "booking_id": booking.pk, "amount": "500.00", "method": Payment.Method.BANK_TRANSFER, "status": Payment.Status.PAID, "transaction_reference": "bank-verified", "refund_of": ""})
        self.assertRedirects(response, reverse("manage_payments"))
        payment.refresh_from_db()
        self.assertEqual(payment.status, Payment.Status.PAID)
        self.assertEqual(payment.transaction_reference, "bank-verified")

    def test_customer_cannot_request_payment_for_another_customer_booking(self):
        booking = self.confirm(Booking.objects.create(customer=self.other_customer, sender_name="Amit", sender_mobile="9876543211", receiver_name="Friend", receiver_mobile="9876543212", pickup_address="Surat", delivery_address="Vadodara", parcel_type="Parcel", parcel_weight="1.00"))
        self.client.force_login(self.customer)
        response = self.client.post(reverse("request_payment_method", args=[booking.pk]), {"method": Payment.Method.UPI})
        self.assertEqual(response.status_code, 403)
        self.assertFalse(Payment.objects.filter(booking=booking).exists())

    def test_confirmed_booking_with_zero_charge_explains_payment_is_waiting_for_charge(self):
        booking = self.confirm(self.create_booking())
        self.client.force_login(self.customer)
        response = self.client.get(reverse("booking_detail", args=[booking.pk]))
        self.assertContains(response, "Payment is pending the shipping charge.")
        self.assertNotContains(response, "Request payment")

    def test_configurable_distance_weight_and_parcel_type_rates_calculate_total(self):
        booking = self.create_booking()
        rate = ShippingRate.current()
        rate.parcel_type_rates = {"Box": "25.00"}
        rate.save()
        price_booking(booking, Decimal("265.00"))
        booking.refresh_from_db()
        self.assertEqual(booking.distance_charge, Decimal("400.15"))
        self.assertEqual(booking.weight_charge, Decimal("100.00"))
        self.assertEqual(booking.parcel_type_charge, Decimal("25.00"))
        self.assertEqual(booking.shipping_charge, Decimal("525.15"))

    def test_customer_search_is_scoped_and_admin_search_finds_customer_email(self):
        own = self.create_booking()
        other = Booking.objects.create(customer=self.other_customer, sender_name="Other Sender", sender_mobile="9876543211", receiver_name="Friend", receiver_mobile="9876543212", pickup_address="Other private address", delivery_address="Other destination", parcel_type="Crate", parcel_weight="4.00")
        self.client.force_login(self.customer)
        response = self.client.get(reverse("booking_list"), {"q": "Rahul"})
        self.assertContains(response, f"#{own.pk}")
        self.assertNotContains(response, f"#{other.pk}")
        self.client.force_login(self.staff)
        response = self.client.get(reverse("manage_bookings"), {"q": self.other_customer.username})
        self.assertContains(response, f"#{other.pk}")
        response = self.client.get(reverse("manage_bookings"), {"q": self.other_customer.email})
        self.assertContains(response, f"#{other.pk}")
        Delivery.objects.create(booking=other, delivery_date=date.today())
        response = self.client.get(reverse("booking_list"), {"delivery_from": date.today().isoformat(), "delivery_to": date.today().isoformat()})
        self.assertContains(response, f"#{other.pk}")

    def test_invalid_date_filters_show_validation_message(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("booking_list"), {"from": "not-a-date", "to": date.today().isoformat()})
        self.assertContains(response, "From must be a valid date.")

    def test_404_uses_custom_page_in_production_mode(self):
        with override_settings(DEBUG=False, SECRET_KEY="test-production-secret", ALLOWED_HOSTS=["testserver"], SECURE_SSL_REDIRECT=False):
            response = self.client.get("/this-page-does-not-exist/")
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Page not found", status_code=404)
