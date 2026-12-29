# Seenu Transports – Cargo and Logistics Management System

Django and SQLite coursework project for public service information, customer cargo bookings, shipment operations, payment records, invoices and parcel tracking.

## Requirements

- Python 3.10 or newer
- Dependencies in `requirements.txt`
- Internet access for Bootstrap, Chart.js, Leaflet/OpenStreetMap tiles and the optional browser QR camera API

## Local setup (PowerShell)

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

For local development the application can use its clearly marked development-only secret fallback. For any hosted environment, set a new private `DJANGO_SECRET_KEY`, set `DJANGO_DEBUG=false`, and set `DJANGO_ALLOWED_HOSTS` to the real host names before starting Django. Never commit `.env`.

Then migrate and create an administrator account:

```powershell
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Open `http://127.0.0.1:8000/`. Staff users need `is_staff` enabled to access `/admin-panel/`; Django administrators use `/admin/`.

## Environment variables

`.env.example` lists supported values:

- `DJANGO_SECRET_KEY`, `DJANGO_DEBUG`, `DJANGO_ALLOWED_HOSTS`
- `PUBLIC_BASE_URL` for absolute tracking links in QR codes and emails
- `GOOGLE_MAPS_API_KEY` to enable Google Routes road-distance lookup and automatic pricing
- `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `EMAIL_USE_TLS`, `DEFAULT_FROM_EMAIL`
- `DJANGO_CSRF_TRUSTED_ORIGINS`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_SSL_REDIRECT`

When no SMTP `EMAIL_HOST` is configured, Django uses the console email backend. Messages are printed to the server terminal. SMTP credentials are never stored in source code.

## Main workflows

1. A customer registers, signs in and submits shipment details. The customer can only view their own bookings.
2. Staff review a pending request and confirm or reject it. Confirmation creates a unique tracking ID and invoice number, a shipment and delivery record, a tracking QR image, a status history entry and a notification email.
3. Staff update shipment status, customer-visible location/note, internal notes and optional coordinates. Status changes create history rows and send notifications once per transition.
4. Customers can view status history, download their QR code and invoice, and track by ID or camera-scanned QR. Public tracking does not show pickup/delivery addresses or staff-only notes.
5. New bookings can be priced from Google Routes driving distance, parcel weight and optional parcel-type fees. Staff can edit the singleton `ShippingRate` row in Django admin; defaults are ₹1.51/km and ₹20/kg. Without `GOOGLE_MAPS_API_KEY`, booking submission remains available and pricing needs staff review. Staff can also set additional charges and record verified offline payments at `/admin-panel/payments/`.
6. The staff dashboard shows filtered operational counts, paid revenue, monthly booking/revenue charts, shipment-status distribution, bookings and recent updates.

QR images are stored under Django media storage. PDFs are generated on request and streamed only after checking customer ownership or staff permission. Leaflet maps display staff-entered coordinates for signed-in booking owners and staff. Location data is manual; the project does not claim live GPS tracking.

## Permissions and privacy

- Customer booking pages and invoice/QR downloads require login and enforce booking ownership.
- Staff operations and payment screens require a staff account.
- Public tracking shows only tracking ID, status, safe public location, customer-visible status remarks and public history.
- All form writes use POST and Django CSRF tokens. No card number, CVV or banking password is collected.
- QR generation is an internal image output; there is no untrusted image upload form.

## Project layout

- `config/`: settings, root URLs, media configuration and environment loading
- `logistics/`: models, forms, business services, page views, admin and tests
- `templates/`: public, customer, operations, email and error templates
- `static/`: site styling, map and QR camera scripts
- `media/`: generated QR images (ignored by Git)

## Checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
python -m pip check
```

## Configuration still needed for deployment

- Production domain, secret key, HTTPS and SMTP credentials must be supplied by the operator.
- Razorpay online checkout is not connected yet. Razorpay test/live API credentials and checkout/signature-verification flow are required before online payments can be enabled.
- Google Routes distance calculation requires a Google Maps Platform key with Routes API access and billing enabled. Set `GOOGLE_MAPS_API_KEY` in the private `.env` file; it is never committed.
- GPS hardware/provider is not configured. Coordinates are manual staff updates.
- Company-approved branch locations, coverage areas, contact details and images must come from the company before publishing.
- Chart.js, Bootstrap, Leaflet and map tiles are loaded from public CDNs; production can self-host them if required by the deployment policy.
- The dependency audit currently flags Pillow 13.0.0 (CVE-2026-137940); the advisory lists 13.1.0 as fixed, but neither the configured package index nor the queried PyPI index offered 13.1.0 during this work. This app does not accept uploaded images or call Pillow ImageMath, which is the affected path. Re-run `pip-audit` and upgrade Pillow once the fixed release is available from the deployment package index.
