(() => {
  const element = document.getElementById("shipment-map");
  if (!element || !window.L) return;

  const point = (latName, lngName) => {
    const rawLat = element.dataset[latName];
    const rawLng = element.dataset[lngName];
    if (!rawLat || !rawLng) return null;
    const lat = Number(rawLat);
    const lng = Number(rawLng);
    return Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180
      ? [lat, lng]
      : null;
  };

  let routeCoords = null;
  if (element.dataset.route) {
    try {
      const parsed = JSON.parse(element.dataset.route);
      if (Array.isArray(parsed) && parsed.length > 1) {
        routeCoords = parsed;
      }
    } catch (_) {
      routeCoords = null;
    }
  }

  const pickup = point("pickupLat", "pickupLng") || (routeCoords ? routeCoords[0] : null);
  const destination = point("destinationLat", "destinationLng") || (routeCoords ? routeCoords[routeCoords.length - 1] : null);
  const current = point("currentLat", "currentLng");

  const points = [pickup, destination, current].filter(Boolean);
  if (!points.length && !routeCoords) return;

  const map = L.map(element);
  L.tileLayer("https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}", {
    maxZoom: 19,
    attribution: "Tiles © Esri — Source: Esri, OpenStreetMap contributors",
  }).addTo(map);

  const boundsPoints = [...points];
  if (routeCoords) {
    L.polyline(routeCoords, { color: "#f28b27", weight: 4, opacity: 0.9 }).addTo(map);
    boundsPoints.push(...routeCoords);
  } else if (pickup && destination) {
    L.polyline([pickup, destination], { color: "#f28b27", weight: 3, dashArray: "6 6" }).addTo(map);
  }

  if (pickup) L.marker(pickup).addTo(map).bindPopup("<strong>Pickup Location</strong>");
  if (destination) L.marker(destination).addTo(map).bindPopup("<strong>Delivery Destination</strong>");
  if (current) L.circleMarker(current, { radius: 9, color: "#102744", fillColor: "#299976", fillOpacity: 0.95, weight: 3 }).addTo(map).bindPopup("<strong>Current Location</strong>");

  if (boundsPoints.length) {
    map.fitBounds(boundsPoints, { padding: [28, 28], maxZoom: 13 });
  }
})();
