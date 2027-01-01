from django.contrib.auth import views as auth_views
from django.urls import path

from . import admin_views, staff_views, views
from .forms import StyledPasswordChangeForm, StyledPasswordResetForm, StyledSetPasswordForm

urlpatterns = [
    # Public website
    path("", views.home, name="home"),
    path("about/", views.info_page, {"page": "about"}, name="about"),
    path("services/", views.info_page, {"page": "services"}, name="services"),
    path("contact/", views.info_page, {"page": "contact"}, name="contact"),
    path("services/cargo-transportation/", views.cargo_transportation, name="cargo_transportation"),
    path("services/warehousing/", views.warehousing, name="warehousing"),
    path("services/relocation/", views.relocation, name="relocation"),
    path("branches/", views.branches, name="branches"),
    path("quote/", views.request_quote, name="quote_request"),
    path("support/", views.support, name="support"),
    path("scan/", views.scan_qr, name="scan_qr"),
    path("track/", views.track, name="track"),

    # Authentication & password management
    path("register/", views.register, name="register"),
    path("login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password-change/", auth_views.PasswordChangeView.as_view(
        form_class=StyledPasswordChangeForm,
        template_name="registration/password_change.html",
        success_url="/password-change/done/",
    ), name="password_change"),
    path("password-change/done/", auth_views.PasswordChangeDoneView.as_view(
        template_name="registration/password_change_done.html",
    ), name="password_change_done"),
    path("password-reset/", auth_views.PasswordResetView.as_view(
        form_class=StyledPasswordResetForm,
        template_name="registration/password_reset.html",
        email_template_name="registration/password_reset_email.txt",
        subject_template_name="registration/password_reset_subject.txt",
    ), name="password_reset"),
    path("password-reset/done/", auth_views.PasswordResetDoneView.as_view(
        template_name="registration/password_reset_done.html",
    ), name="password_reset_done"),
    path("reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(
        form_class=StyledSetPasswordForm,
        template_name="registration/password_reset_confirm.html",
    ), name="password_reset_confirm"),
    path("reset/done/", auth_views.PasswordResetCompleteView.as_view(
        template_name="registration/password_reset_complete.html",
    ), name="password_reset_complete"),

    # Customer panel
    path("dashboard/", views.dashboard, name="dashboard"),
    path("profile/", views.profile, name="profile"),
    path("shipments/", views.customer_shipments, name="customer_shipments"),
    path("feedback/", views.submit_feedback, name="feedback"),
    path("bookings/new/", views.create_booking, name="create_booking"),
    path("bookings/estimate/", views.estimate_route_api, name="estimate_route_api"),
    path("bookings/", views.booking_list, name="booking_list"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"),
    path("bookings/<int:pk>/edit/", views.edit_booking, name="edit_booking"),
    path("bookings/<int:pk>/cancel/", views.cancel_booking, name="cancel_booking"),
    path("bookings/<int:pk>/payment/", views.payment_page, name="payment_page"),
    path("bookings/<int:pk>/payment/razorpay-verify/", views.razorpay_verify, name="razorpay_verify"),
    path("bookings/<int:pk>/payment/razorpay-failed/", views.razorpay_failed, name="razorpay_failed"),
    path("payments/razorpay/webhook/", views.razorpay_webhook, name="razorpay_webhook"),
    path("payments/<int:pk>/receipt/", views.download_payment_receipt, name="download_payment_receipt"),
    path("bookings/<int:pk>/qr/", views.download_qr, name="download_qr"),
    path("bookings/<int:pk>/invoice/", views.download_invoice, name="download_invoice"),

    # Dedicated Staff Panel (scoped to assigned shipments)
    path("staff-panel/", staff_views.staff_dashboard, name="staff_dashboard"),
    path("staff-panel/shipments/", staff_views.staff_shipments, name="staff_shipments"),
    path("staff-panel/deliveries/", staff_views.staff_deliveries, name="staff_deliveries"),

    # Administrator Panel
    path("admin-panel/", admin_views.admin_dashboard, name="admin_dashboard"),
    path("admin-panel/customers/", admin_views.customers, name="customers"),
    path("admin-panel/staff/", admin_views.manage_staff, name="manage_staff"),
    path("admin-panel/bookings/", admin_views.manage_bookings, name="manage_bookings"),
    path("admin-panel/bookings/<int:pk>/confirm/", admin_views.confirm_booking, name="confirm_booking"),
    path("admin-panel/bookings/<int:pk>/reject/", admin_views.reject_booking, name="reject_booking"),
    path("admin-panel/bookings/<int:pk>/assign/", admin_views.assign_booking_staff, name="assign_booking_staff"),
    path("admin-panel/bookings/<int:pk>/charge/", admin_views.set_booking_charge, name="set_booking_charge"),
    path("admin-panel/shipments/", admin_views.manage_shipments, name="manage_shipments"),
    path("admin-panel/deliveries/", admin_views.manage_deliveries, name="manage_deliveries"),
    path("admin-panel/payments/", admin_views.manage_payments, name="manage_payments"),
    path("admin-panel/payments/<int:pk>/verify-upi/", admin_views.verify_upi_payment, name="verify_upi_payment"),
    path("admin-panel/payments/<int:pk>/reject-upi/", admin_views.reject_upi_payment, name="reject_upi_payment"),
    path("admin-panel/payments/<int:pk>/collect-cod/", admin_views.collect_cod_payment, name="collect_cod_payment"),
    path("admin-panel/pricing/", admin_views.manage_pricing, name="manage_pricing"),
    path("admin-panel/branches/", admin_views.manage_branches, name="manage_branches"),
    path("admin-panel/feedback/", admin_views.manage_feedback, name="manage_feedback"),
    path("admin-panel/tickets/", admin_views.manage_tickets, name="manage_tickets"),
    path("admin-panel/content/", admin_views.manage_content, name="manage_content"),
    path("admin-panel/activity-logs/", admin_views.activity_logs, name="activity_logs"),
    path("admin-panel/backups/", admin_views.backup_restore, name="backup_restore"),
    path("admin-panel/reports/", admin_views.reports, name="reports"),
]
