# Seenu Transports – Cargo and Logistics Management System

A beginner-friendly Django and SQLite project for customer parcel bookings, staff shipment updates and delivery records.

## Requirements

- Python 3.10 or newer
- Internet access in the browser to load the Bootstrap stylesheet and scripts from jsDelivr

## Run locally

1. Open a terminal in this project folder.
2. Create and activate a virtual environment:

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   ```

3. Install Django and create the database:

   ```powershell
   python -m pip install -r requirements.txt
   python manage.py migrate
   ```

4. Create an administrator account:

   ```powershell
   python manage.py createsuperuser
   ```

   Use that account to sign in at `/login/` for the staff dashboard, or at `/admin/` for Django's built-in administration page.

5. Start the development server:

   ```powershell
   python manage.py runserver
   ```

   Visit `http://127.0.0.1:8000/`.

## Main workflow

- Customers register, sign in, submit a parcel booking, and see only their own records.
- Staff users are Django users with `is_staff` enabled. They review `/admin-panel/bookings/` and confirm or reject pending bookings.
- Confirming a booking creates a unique tracking ID, shipment record and delivery record.
- Staff update parcel progress in Shipments and record final recipient details in Deliveries. Customers can look up a confirmed tracking ID at `/track/`.
- Reports show current totals and booking records.

## Project structure

- `config/`: Django settings and root URLs
- `logistics/`: models, forms, views, app URLs and admin configuration
- `templates/`: public, customer and staff pages
- `static/`: CSS and small JavaScript helper
- `db.sqlite3`: created after running migrations

## Checks

Run `python manage.py check` to check Django configuration. Run `python manage.py test` for the automated workflow and permission tests.

## Notes before deployment

The included secret key and `DEBUG=True` are for local coursework development. Use a private environment variable for the secret key, set `DEBUG=False`, and configure `ALLOWED_HOSTS` before hosting the site.
