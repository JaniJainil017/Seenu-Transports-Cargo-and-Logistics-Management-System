from django.conf import settings
from .models import SiteSetting
from .permissions import is_admin, is_staff_member


def site_context(request):
    try:
        site_settings = SiteSetting.current()
    except Exception:
        site_settings = None
    user = getattr(request, "user", None)
    return {
        "site_settings": site_settings,
        "user_is_admin": is_admin(user),
        "user_is_staff_only": is_staff_member(user),
        "razorpay_configured": bool(settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET),
    }
