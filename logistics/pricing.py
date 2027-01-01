"""Pricing and free OpenStreetMap (Nominatim + OSRM) route calculation."""
import json
import logging
from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP

import requests
from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from .models import CityRoute, ParcelType, ShippingRate, WeightRate

logger = logging.getLogger(__name__)


class RouteLookupError(Exception):
    """Raised when geocoding, routing, or pricing cannot be resolved."""


def _quantize_money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _downsample_coords(coords, max_points=120):
    """Convert OSRM [lon, lat] array to downsampled [[lat, lng], ...] for Leaflet."""
    if not coords:
        return []
    step = max(1, len(coords) // max_points)
    result = [[round(float(pt[1]), 6), round(float(pt[0]), 6)] for pt in coords[::step]]
    last = [round(float(coords[-1][1]), 6), round(float(coords[-1][0]), 6)]
    if result[-1] != last:
        result.append(last)
    return result


def geocode_address(address, city="", country="India"):
    """Geocode a text address using free OpenStreetMap Nominatim."""
    parts = [p.strip() for p in (address, city, country) if p and p.strip()]
    if not parts:
        raise RouteLookupError("Enter a valid address to look up coordinates.")
    query = ", ".join(dict.fromkeys(parts))
    headers = {"User-Agent": settings.NOMINATIM_USER_AGENT, "Accept-Language": "en"}
    params = {"q": query, "format": "jsonv2", "limit": 1}
    url = f"{settings.NOMINATIM_BASE_URL}/search"
    try:
        response = requests.get(url, params=params, headers=headers, timeout=8)
        response.raise_for_status()
        results = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Nominatim geocoding failed for '%s': %s", query, exc)
        # Retry with city only if full street address failed
        if city and address and address.strip().casefold() != city.strip().casefold():
            return geocode_address("", city=city, country=country)
        raise RouteLookupError("Could not reach the free OpenStreetMap geocoding service right now.") from exc

    if not results:
        if city and address and address.strip().casefold() != city.strip().casefold():
            return geocode_address("", city=city, country=country)
        raise RouteLookupError(f"Could not find map coordinates for '{address or city}'. Please check the address.")

    hit = results[0]
    try:
        lat = Decimal(str(hit["lat"])).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
        lon = Decimal(str(hit["lon"])).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)
    except Exception as exc:
        raise RouteLookupError("Invalid coordinates returned by geocoding service.") from exc
    return {"lat": lat, "lng": lon, "display_name": hit.get("display_name", query)}


def calculate_osrm_route(origin_lat, origin_lng, dest_lat, dest_lng):
    """Calculate driving distance (km), duration (min), and polyline via free OSRM API."""
    coord_str = f"{float(origin_lng)},{float(origin_lat)};{float(dest_lng)},{float(dest_lat)}"
    url = f"{settings.OSRM_BASE_URL}/route/v1/driving/{coord_str}"
    params = {"overview": "simplified", "geometries": "geojson", "steps": "false"}
    try:
        response = requests.get(url, params=params, headers={"User-Agent": settings.NOMINATIM_USER_AGENT}, timeout=10)
        response.raise_for_status()
        data = response.json()
    except (requests.RequestException, ValueError) as exc:
        logger.warning("OSRM routing failed for %s: %s", coord_str, exc)
        raise RouteLookupError("Free OSRM routing service is temporarily unavailable.") from exc

    routes = data.get("routes") or []
    if data.get("code") != "Ok" or not routes:
        raise RouteLookupError("No driving route was found between the pickup and delivery locations.")

    route = routes[0]
    distance_km = (Decimal(str(route.get("distance", 0))) / Decimal("1000")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    duration_seconds = float(route.get("duration", 0))
    duration_minutes = max(1, int(round(duration_seconds / 60))) if duration_seconds else 0
    raw_coords = (route.get("geometry") or {}).get("coordinates") or []
    geometry = _downsample_coords(raw_coords)
    return {
        "distance_km": distance_km,
        "duration_minutes": duration_minutes,
        "geometry": geometry,
        "pickup_lat": Decimal(str(origin_lat)).quantize(Decimal("0.000001")),
        "pickup_lng": Decimal(str(origin_lng)).quantize(Decimal("0.000001")),
        "delivery_lat": Decimal(str(dest_lat)).quantize(Decimal("0.000001")),
        "delivery_lng": Decimal(str(dest_lng)).quantize(Decimal("0.000001")),
    }


def lookup_city_route(city_a, city_b):
    if not city_a or not city_b or city_a.strip().casefold() == city_b.strip().casefold():
        return None
    aliases = {"visnager": "visnagar", "mahesana": "mehsana"}
    city_a = aliases.get(city_a.strip().casefold(), city_a.strip())
    city_b = aliases.get(city_b.strip().casefold(), city_b.strip())
    return CityRoute.objects.select_related("pickup_city", "delivery_city").filter(
        (Q(pickup_city__name__iexact=city_a) & Q(delivery_city__name__iexact=city_b))
        | (Q(pickup_city__name__iexact=city_b) & Q(delivery_city__name__iexact=city_a))
    ).first()


def resolve_parcel_type_charge(parcel_type_name, rate=None):
    rate = rate or ShippingRate.current()
    pt = ParcelType.objects.filter(name__iexact=(parcel_type_name or "").strip()).first()
    if pt is not None:
        return _quantize_money(pt.extra_charge)
    raw = (rate.parcel_type_rates or {}).get(parcel_type_name, 0)
    try:
        return _quantize_money(raw)
    except Exception:
        return Decimal("0.00")


def resolve_weight_charge(weight, rate=None):
    weight = Decimal(str(weight))
    weight_rate = WeightRate.objects.filter(min_weight__lte=weight, max_weight__gt=weight).first()
    if weight_rate is None:
        weight_rate = WeightRate.objects.filter(max_weight=weight).first()
    if weight_rate is not None:
        return _quantize_money(weight_rate.extra_charge)
    # If heavier than configured slabs, fall back to configured per_kg_rate only if enabled
    rate = rate or ShippingRate.current()
    if rate.use_osrm_distance_pricing and rate.per_kg_rate > 0:
        return _quantize_money(weight * rate.per_kg_rate)
    raise RouteLookupError("No weight charge range is configured for this parcel weight.")


def estimate_delivery_date(distance_km, base_date=None):
    base_date = base_date or timezone.localdate()
    if distance_km is None:
        return base_date + timedelta(days=3)
    km = float(distance_km)
    if km <= 150:
        days = 1
    elif km <= 400:
        days = 2
    elif km <= 900:
        days = 3
    elif km <= 1500:
        days = 5
    else:
        days = 7
    return base_date + timedelta(days=days)


def compute_price_breakdown(parcel_weight, parcel_type, city_route=None, osrm_route=None, additional_service_charge=Decimal("0.00")):
    """Calculate a complete server-validated pricing breakdown."""
    rate = ShippingRate.current()
    base_charge = _quantize_money(rate.base_charge)
    distance_km = None
    distance_source = ""
    distance_charge = Decimal("0.00")
    duration_minutes = None

    if city_route is not None:
        distance_km = city_route.distance_km
        distance_charge = _quantize_money(city_route.fixed_charge)
        distance_source = "city"
        # Use OSRM duration if available
        if osrm_route and osrm_route.get("duration_minutes"):
            duration_minutes = osrm_route["duration_minutes"]
    elif osrm_route is not None and osrm_route.get("distance_km") is not None:
        distance_km = osrm_route["distance_km"]
        distance_charge = _quantize_money(distance_km * rate.per_km_rate)
        distance_source = "osrm"
        duration_minutes = osrm_route.get("duration_minutes")
    else:
        raise RouteLookupError("No route distance could be determined for the selected locations.")

    weight_charge = resolve_weight_charge(parcel_weight, rate=rate)
    parcel_type_charge = resolve_parcel_type_charge(parcel_type, rate=rate)
    shipping_charge = _quantize_money(base_charge + distance_charge + weight_charge + parcel_type_charge)
    extra_charge = _quantize_money(additional_service_charge or 0)
    subtotal = _quantize_money(shipping_charge + extra_charge)

    gst_percent = _quantize_money(rate.gst_percent) if rate.gst_enabled and rate.gst_percent > 0 else Decimal("0.00")
    gst_amount = _quantize_money(subtotal * gst_percent / Decimal("100")) if gst_percent > 0 else Decimal("0.00")
    total_charge = _quantize_money(subtotal + gst_amount)

    return {
        "distance_km": distance_km,
        "distance_source": distance_source,
        "duration_minutes": duration_minutes,
        "base_charge": base_charge,
        "distance_charge": distance_charge,
        "weight_charge": weight_charge,
        "parcel_type_charge": parcel_type_charge,
        "shipping_charge": shipping_charge,
        "additional_service_charge": extra_charge,
        "subtotal": subtotal,
        "gst_enabled": bool(rate.gst_enabled and gst_percent > 0),
        "gst_percent": gst_percent,
        "gst_amount": gst_amount,
        "total_charge": total_charge,
        "estimated_delivery_date": estimate_delivery_date(distance_km),
    }


def price_booking(booking, city_route=None, osrm_route=None):
    """Apply validated pricing breakdown to a Booking instance and save."""
    breakdown = compute_price_breakdown(
        parcel_weight=booking.parcel_weight,
        parcel_type=booking.parcel_type,
        city_route=city_route,
        osrm_route=osrm_route,
        additional_service_charge=booking.additional_service_charge,
    )
    booking.distance_km = breakdown["distance_km"]
    booking.distance_source = breakdown["distance_source"]
    booking.base_charge = breakdown["base_charge"]
    booking.distance_charge = breakdown["distance_charge"]
    booking.weight_charge = breakdown["weight_charge"]
    booking.parcel_type_charge = breakdown["parcel_type_charge"]
    booking.shipping_charge = breakdown["shipping_charge"]
    booking.gst_percent = breakdown["gst_percent"]
    booking.gst_amount = breakdown["gst_amount"]
    booking.estimated_delivery_date = estimate_delivery_date(breakdown["distance_km"], booking.booking_date)
    if osrm_route:
        booking.estimated_duration_minutes = osrm_route.get("duration_minutes") or booking.estimated_duration_minutes
        booking.pickup_latitude = osrm_route.get("pickup_lat")
        booking.pickup_longitude = osrm_route.get("pickup_lng")
        booking.delivery_latitude = osrm_route.get("delivery_lat")
        booking.delivery_longitude = osrm_route.get("delivery_lng")
        if osrm_route.get("geometry"):
            booking.route_geometry = json.dumps(osrm_route["geometry"])

    if booking.pk:
        booking.save(update_fields=[
            "distance_km", "distance_source", "estimated_duration_minutes", "estimated_delivery_date",
            "pickup_latitude", "pickup_longitude", "delivery_latitude", "delivery_longitude",
            "route_geometry", "base_charge", "distance_charge", "weight_charge",
            "parcel_type_charge", "shipping_charge", "gst_percent", "gst_amount",
        ])
    return booking
