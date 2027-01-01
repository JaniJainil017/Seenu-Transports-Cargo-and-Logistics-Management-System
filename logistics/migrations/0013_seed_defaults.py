from decimal import Decimal
from django.db import migrations


def seed_defaults(apps, schema_editor):
    ParcelType = apps.get_model("logistics", "ParcelType")
    ShippingRate = apps.get_model("logistics", "ShippingRate")
    SiteSetting = apps.get_model("logistics", "SiteSetting")

    rate = ShippingRate.objects.filter(pk=1).first()
    existing_rates = rate.parcel_type_rates if rate and isinstance(rate.parcel_type_rates, dict) else {}

    defaults = [
        ("Box", "0.00", "Standard packed cardboard boxes."),
        ("Parcel", "0.00", "General parcels and courier packets."),
        ("Document", "0.00", "Envelopes, files, and legal documents."),
        ("Clothes", "0.00", "Garments and textile packages."),
        ("Electronics", "50.00", "Electronic devices requiring extra care."),
        ("Fragile", "75.00", "Glassware or delicate items."),
        ("Heavy Cargo", "150.00", "Bulky or industrial consignments."),
    ]
    for name, fee, desc in defaults:
        override = existing_rates.get(name, fee)
        try:
            extra_charge = Decimal(str(override))
        except Exception:
            extra_charge = Decimal(fee)
        ParcelType.objects.get_or_create(
            name=name,
            defaults={"extra_charge": extra_charge, "description": desc, "is_active": True},
        )

    SiteSetting.objects.get_or_create(pk=1)

    if rate:
        # Ensure GST starts disabled (0%) as requested
        if rate.gst_percent is None:
            rate.gst_percent = Decimal("0.00")
            rate.gst_enabled = False
            rate.save(update_fields=["gst_enabled", "gst_percent"])


class Migration(migrations.Migration):
    dependencies = [
        ("logistics", "0012_branch_parceltype_sitesetting_alter_city_options_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_defaults, migrations.RunPython.noop),
    ]
