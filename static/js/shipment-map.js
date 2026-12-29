(() => {
  const element = document.getElementById("shipment-map");
  if (!element || !window.L) return;
  const point = (latName, lngName) => {
    const lat = Number(element.dataset[latName]);
    const lng = Number(element.dataset[lngName]);
    return Number.isFinite(lat) && Number.isFinite(lng) && lat >= -90 && lat <= 90 && lng >= -180 && lng <= 180 ? [lat, lng] : null;
  };
  const pickup = point("pickupLat", "pickupLng");
  const destination = point("destinationLat", "destinationLng");
  const current = point("currentLat", "currentLng");
  const points = [pickup, destination, current].filter(Boolean);
  if (!points.length) return;
  const map = L.map(element).fitBounds(points, { padding: [24, 24], maxZoom: 12 });
  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
  if (pickup) L.marker(pickup).addTo(map).bindPopup("Pickup location");
  if (destination) L.marker(destination).addTo(map).bindPopup("Destination");
  if (current) L.marker(current).addTo(map).bindPopup("Latest staff-reported location");
  if (pickup && destination) L.polyline([pickup, destination], { color: "#f28b27" }).addTo(map);
})();
