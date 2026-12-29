(() => {
  const video = document.getElementById("qr-camera");
  const message = document.getElementById("qr-scan-message");
  if (!video || !message) return;
  let stream;
  let stopped = false;
  const stop = () => {
    stopped = true;
    if (stream) stream.getTracks().forEach((track) => track.stop());
  };
  document.getElementById("stop-qr-camera")?.addEventListener("click", stop);
  (async () => {
    if (!("BarcodeDetector" in window)) {
      message.textContent = "QR camera scanning is not supported in this browser. Enter the tracking ID on the Track Parcel page instead.";
      return;
    }
    try {
      const detector = new BarcodeDetector({ formats: ["qr_code"] });
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment" }, audio: false });
      video.srcObject = stream;
      await video.play();
      message.textContent = "Point the camera at the tracking QR code.";
      const scan = async () => {
        if (stopped) return;
        try {
          const codes = await detector.detect(video);
          if (codes.length) {
            const target = new URL(codes[0].rawValue, window.location.origin);
            if (target.origin === window.location.origin && target.pathname === "/track/" && target.searchParams.has("tracking_id")) {
              stop();
              window.location.assign(target.href);
              return;
            }
            message.textContent = "That QR code is not a Seenu Transports tracking link.";
          }
        } catch (_) {
          message.textContent = "Could not read that QR code. Hold it steady and try again.";
        }
        window.setTimeout(scan, 300);
      };
      scan();
    } catch (_) {
      message.textContent = "Camera access is unavailable. Check browser permission or use the Track Parcel page to enter the tracking ID.";
    }
  })();
})();
