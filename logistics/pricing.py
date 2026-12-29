import json
from decimal import Decimal, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from django.conf import settings
from .models import Booking, ShippingRate


class RouteLookupError(Exception):
    pass


def calculate_route_km(origin, destination):
    api_key = settings.GOOGLE_MAPS_API_KEY
    if not api_key:
        raise RouteLookupError("Google Maps Routes API key is not configured.")
    payload = json.dumps({
        "origin": {"address": origin},
        "destination": {"address": destination},
        "travelMode": "DRIVE",
        "regionCode": "IN",
        "units": "METRIC",
    }).encode()
    request = Request(
        "https://routes.googleapis.com/directions/v2:computeRoutes",
        data=payload,
        headers={"Content-Type": "application/json", "X-Goog-Api-Key": api_key, "X-Goog-FieldMask": "routes.distanceMeters"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=12) as response:
            data = json.loads(response.read())
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise RouteLookupError("Google Maps could not calculate this route. Check both addresses and try again.") from exc
    routes = data.get("routes", [])
    if not routes or not routes[0].get("distanceMeters"):
        raise RouteLookupError("No driving route was found for these addresses.")
    return (Decimal(str(routes[0]["distanceMeters"])) / Decimal("1000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def price_booking(booking, distance_km):
    rate = ShippingRate.current()
    distance = (distance_km * rate.per_km_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    weight = (Decimal(str(booking.parcel_weight)) * rate.per_kg_rate).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    type_fee = Decimal(str(rate.parcel_type_rates.get(booking.parcel_type, 0))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    booking.distance_km = distance_km
    booking.distance_charge = distance
    booking.weight_charge = weight
    booking.parcel_type_charge = type_fee
    booking.shipping_charge = distance + weight + type_fee
    booking.save(update_fields=["distance_km", "distance_charge", "weight_charge", "parcel_type_charge", "shipping_charge"])
    return booking
