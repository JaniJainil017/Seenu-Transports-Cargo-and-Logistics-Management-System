from django.contrib.auth import views as auth_views
from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"), path("about/", views.info_page, {"page": "about"}, name="about"),
    path("services/", views.info_page, {"page": "services"}, name="services"), path("contact/", views.info_page, {"page": "contact"}, name="contact"),
    path("services/cargo-transportation/", views.cargo_transportation, name="cargo_transportation"),
    path("services/warehousing/", views.warehousing, name="warehousing"),
    path("services/relocation/", views.relocation, name="relocation"),
    path("branches/", views.branches, name="branches"),
    path("quote/", views.request_quote, name="quote_request"),
    path("register/", views.register, name="register"), path("login/", auth_views.LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"), path("dashboard/", views.dashboard, name="dashboard"),
    path("bookings/new/", views.create_booking, name="create_booking"), path("bookings/", views.booking_list, name="booking_list"),
    path("bookings/<int:pk>/", views.booking_detail, name="booking_detail"), path("track/", views.track, name="track"),
    path("profile/", views.profile, name="profile"), path("admin-panel/", views.admin_dashboard, name="admin_dashboard"),
    path("admin-panel/customers/", views.customers, name="customers"), path("admin-panel/bookings/", views.manage_bookings, name="manage_bookings"),
    path("admin-panel/bookings/<int:pk>/confirm/", views.confirm_booking, name="confirm_booking"),
    path("admin-panel/bookings/<int:pk>/reject/", views.reject_booking, name="reject_booking"),
    path("admin-panel/shipments/", views.manage_shipments, name="manage_shipments"), path("admin-panel/deliveries/", views.manage_deliveries, name="manage_deliveries"),
    path("admin-panel/reports/", views.reports, name="reports"),
]
