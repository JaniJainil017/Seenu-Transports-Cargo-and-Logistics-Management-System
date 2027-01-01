"""Razorpay Payment Gateway integration (server-side order, signature & webhook verification)."""
import hashlib
import hmac
import logging
from decimal import Decimal

from django.conf import settings

logger = logging.getLogger(__name__)


class RazorpayError(Exception):
    """Raised when Razorpay is unconfigured or rejects a request."""


def is_razorpay_configured():
    return bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET)


def get_client():
    if not is_razorpay_configured():
        raise RazorpayError("Razorpay credentials are not configured. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env.")
    try:
        import razorpay
    except ImportError as exc:
        raise RazorpayError("The razorpay Python package is not installed.") from exc
    return razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))


def create_razorpay_order(booking, amount_inr):
    """Create a Razorpay Order in INR paise strictly from backend amount."""
    amount_paise = int((Decimal(str(amount_inr)) * Decimal("100")).quantize(Decimal("1")))
    if amount_paise < 100:
        raise RazorpayError("Minimum payable amount for Razorpay is INR 1.00.")
    client = get_client()
    payload = {
        "amount": amount_paise,
        "currency": "INR",
        "receipt": f"ST-BK-{booking.pk}",
        "payment_capture": 1,
        "notes": {
            "booking_id": str(booking.pk),
            "customer": booking.customer.username,
        },
    }
    try:
        order = client.order.create(data=payload)
    except Exception as exc:
        logger.exception("Razorpay order creation failed for booking %s", booking.pk)
        raise RazorpayError("Could not initialize Razorpay checkout. Please try again or use UPI/COD.") from exc
    return order


def verify_razorpay_signature(order_id, payment_id, signature):
    """Verify Razorpay Checkout payment signature using constant-time HMAC-SHA256."""
    if not settings.RAZORPAY_KEY_SECRET or not (order_id and payment_id and signature):
        return False
    message = f"{order_id}|{payment_id}".encode("utf-8")
    expected = hmac.new(settings.RAZORPAY_KEY_SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).strip())


def verify_webhook_signature(raw_body, signature):
    """Verify Razorpay Webhook X-Razorpay-Signature header."""
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    if not secret or not raw_body or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, str(signature).strip())
