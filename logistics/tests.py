from datetime import date
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from .models import Booking, CustomerProfile, Delivery, QuoteRequest, Shipment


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

    def test_non_staff_cannot_open_staff_dashboard(self):
        self.client.force_login(self.customer)
        response = self.client.get(reverse("admin_dashboard"))
        self.assertRedirects(response, f"{reverse('login')}?next={reverse('admin_dashboard')}")

    def test_main_pages_render(self):
        for name in ("home", "about", "services", "cargo_transportation", "warehousing", "relocation", "branches", "contact", "quote_request", "track"):
            with self.subTest(page=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.client.force_login(self.staff)
        for name in ("admin_dashboard", "customers", "manage_bookings", "manage_shipments", "manage_deliveries", "reports"):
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
