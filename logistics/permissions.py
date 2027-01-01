"""Role-based access control helpers for Seenu Transports."""
from functools import wraps
from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied


def is_admin(user):
    """Full administrator: superuser or explicit Admin group."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.groups.filter(name="Admin").exists()))


def is_staff_member(user):
    """Field/operations staff: is_staff=True and not a full Admin."""
    return bool(user and user.is_authenticated and user.is_staff and not is_admin(user))


def is_ops_user(user):
    """Either Admin or Staff."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.is_staff))


def admin_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_admin(request.user):
            if is_staff_member(request.user):
                messages.warning(request, "This area requires administrator privileges.")
                raise PermissionDenied("Administrator access required.")
            return redirect_to_login(request.get_full_path())
        return view_func(request, *args, **kwargs)
    return _wrapped


def staff_required(view_func):
    @wraps(view_func)
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not is_ops_user(request.user):
            return redirect_to_login(request.get_full_path())
        return view_func(request, *args, **kwargs)
    return _wrapped
