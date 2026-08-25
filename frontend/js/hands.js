(() => {
  const HANDS_VERSION = "0.4.1675469240";
  const HANDS_BASE = `https://cdn.jsdelivr.net/npm/@mediapipe/hands@${HANDS_VERSION}/`;
  const PINCH_ON = 0.055;
  const PINCH_OFF = 0.08;

  let running = false;
  let videoEl = null;
  let stream = null;
  let hands = null;
  let raf = 0;
  let onGesture = null;
  let onError = null;
  let pinchActive = false;
  let lastPinch = null;
  let lastTwoHand = null;
  let lastTwoAngle = null;
  let lastAngle = null;

  function dist(a, b) {
    if (!a || !b) return 999;
    const dx = a.x - b.x;
    const dy = a.y - b.y;
    const dz = (a.z || 0) - (b.z || 0);
    return Math.hypot(dx, dy, dz);
  }

  function fingerExtended(lm, tip, pip) {
    return dist(lm[tip], lm[0]) > dist(lm[pip], lm[0]) * 1.12;
  }

  function isPinching(lm) {
    return dist(lm[4], lm[8]) < PINCH_ON;
  }

  function palmAngle(lm) {
    if (!lm || !lm[5] || !lm[17]) return 0;
    return Math.atan2(lm[17].y - lm[5].y, lm[17].x - lm[5].x);
  }

  function isOpen(lm) {
    return (
      fingerExtended(lm, 8, 6) &&
      fingerExtended(lm, 12, 10) &&
      fingerExtended(lm, 16, 14) &&
      fingerExtended(lm, 20, 18)
    );
  }

  function loadScript(src) {
    return new Promise((resolve, reject) => {
      const existing = [...document.getElementsByTagName("script")].find((el) => el.src === src);
      if (existing) {
        resolve();
        return;
      }
      const el = document.createElement("script");
      el.src = src;
      el.async = true;
      el.onload = () => resolve();
      el.onerror = () => reject(new Error("Hand-tracking library could not be downloaded. Connect to the internet and try again."));
      document.head.appendChild(el);
    });
  }

  async function ensureLibrary() {
    if (window.Hands) return;
    const timeout = new Promise((_, reject) => {
      setTimeout(() => reject(new Error("Timed out loading MediaPipe Hands.")), 15000);
    });
    await Promise.race([loadScript(`${HANDS_BASE}hands.js`), timeout]);
    if (!window.Hands) {
      throw new Error("MediaPipe Hands did not initialize. The model is unavailable on this device.");
    }
  }

    let lastGestureAt = 0;
    let lastGestureType = "";
    let smoothDx = 0;
    let smoothDy = 0;

  function emit(gesture) {
    if (!gesture || typeof onGesture !== "function") return;
    const now = Date.now();
    if (gesture.type === "none") {
      if (lastGestureType === "none") return;
      lastGestureType = "none";
      onGesture(gesture);
      return;
    }
    if (gesture.type === "open" && lastGestureType === "open" && now - lastGestureAt < 180) return;
    if (gesture.type === "scale") {
      if (now - lastGestureAt < 40) return;
    }
    lastGestureType = gesture.type;
    lastGestureAt = now;
    onGesture(gesture);
  }

  function fail(message) {
    if (typeof onError === "function") onError(message);
  }

  function onResults(results) {
    const list = (results && results.multiHandLandmarks) || [];
    if (!list.length) {
      pinchActive = false;
      lastPinch = null;
      lastAngle = null;
      lastTwoHand = null;
      lastTwoAngle = null;
      emit({ type: "none" });
      return;
    }
    if (list.length >= 2) {
      const left = list[0];
      const right = list[1];
      const bothPinch = isPinching(left) && isPinching(right);
      if (bothPinch) {
        const a = { x: (left[4].x + left[8].x) / 2, y: (left[4].y + left[8].y) / 2 };
        const b = { x: (right[4].x + right[8].x) / 2, y: (right[4].y + right[8].y) / 2 };
        const gap = dist(a, b);
        const angle = Math.atan2(b.y - a.y, b.x - a.x);
        if (lastTwoHand != null) {
          const delta = (gap - lastTwoHand) * 2.4;
          if (Math.abs(delta) > 0.008) emit({ type: "scale", delta });
        }
        if (lastTwoAngle != null) {
          let degrees = ((angle - lastTwoAngle) * 180) / Math.PI;
          if (degrees > 180) degrees -= 360;
          if (degrees < -180) degrees += 360;
          if (Math.abs(degrees) > 6) emit({ type: "rotate", degrees });
        }
        lastTwoHand = gap;
        lastTwoAngle = angle;
      } else {
        lastTwoHand = null;
        lastTwoAngle = null;
      }
      pinchActive = false;
      lastPinch = null;
      lastAngle = null;
      return;
    }
    lastTwoHand = null;
    lastTwoAngle = null;
    const lm = list[0];
    const pinchDist = dist(lm[4], lm[8]);
    if (pinchDist < PINCH_ON) {
      const x = (lm[8].x + lm[4].x) / 2;
      const y = (lm[8].y + lm[4].y) / 2;
      if (!pinchActive) {
        pinchActive = true;
        lastPinch = { x, y };
        lastAngle = palmAngle(lm);
        emit({ type: "pinch", x, y });
      } else if (lastPinch) {
        const angle = palmAngle(lm);
        if (lastAngle != null) {
          let degrees = ((angle - lastAngle) * 180) / Math.PI;
          if (degrees > 180) degrees -= 360;
          if (degrees < -180) degrees += 360;
          if (Math.abs(degrees) > 4) emit({ type: "rotate", degrees });
        }
        lastAngle = angle;
        smoothDx = smoothDx * 0.55 + (x - lastPinch.x) * 4.5 * 0.45;
        smoothDy = smoothDy * 0.55 + (y - lastPinch.y) * 4.5 * 0.45;
        emit({
          type: "pinch-drag",
          dx: smoothDx,
          dy: smoothDy,
          x,
          y,
        });
        lastPinch = { x, y };
      }
      return;
    }
    if (pinchActive && pinchDist > PINCH_OFF) {
      pinchActive = false;
      lastPinch = null;
      lastAngle = null;
      smoothDx = 0;
      smoothDy = 0;
      emit({ type: "release" });
      return;
    }
    const indexUp = fingerExtended(lm, 8, 6) && !fingerExtended(lm, 12, 10);
    if (indexUp) {
      emit({ type: "point", x: lm[8].x, y: lm[8].y });
      return;
    }
    if (isOpen(lm)) emit({ type: "open" });
  }

  async function loop() {
    if (!running || !hands || !videoEl) return;
    try {
      if (videoEl.readyState >= 2) {
        await hands.send({ image: videoEl });
      }
    } catch (error) {
      fail(error.message || "Hand tracking frame failed.");
      stop();
      return;
    }
    raf = window.requestAnimationFrame(loop);
  }

  async function start(options) {
    options = options || {};
    onGesture = options.onGesture || null;
    onError = options.onError || null;
    videoEl = options.video || document.getElementById("hand-video");
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("Camera capture is not available in this WebView.");
    }
    await ensureLibrary();
    stopTracks();
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: "user", width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
    } catch (error) {
      const denied = /notallowed|permission|denied/i.test(String(error && error.name) + String(error && error.message));
      throw new Error(denied
        ? "Camera permission was denied. Hand control stays off."
        : (error.message || "Camera is unavailable for hand tracking."));
    }
    if (!videoEl) throw new Error("Hand camera preview is missing.");
    videoEl.srcObject = stream;
    videoEl.playsInline = true;
    videoEl.muted = true;
    await videoEl.play().catch(() => {});
    hands = new window.Hands({
      locateFile(file) {
        return `${HANDS_BASE}${file}`;
      },
    });
    hands.setOptions({
      maxNumHands: 2,
      modelComplexity: 1,
      minDetectionConfidence: 0.65,
      minTrackingConfidence: 0.5,
    });
    hands.onResults(onResults);
    running = true;
    pinchActive = false;
    lastPinch = null;
    lastTwoHand = null;
    lastTwoAngle = null;
    lastAngle = null;
    loop();
  }

  function stopTracks() {
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      stream = null;
    }
    if (videoEl) videoEl.srcObject = null;
  }

  function stop() {
    running = false;
    if (raf) window.cancelAnimationFrame(raf);
    raf = 0;
    try {
      if (hands && hands.close) hands.close();
    } catch (_err) {}
    hands = null;
    stopTracks();
    pinchActive = false;
    lastPinch = null;
    lastTwoHand = null;
    lastTwoAngle = null;
    lastAngle = null;
  }

  window.KryptonHands = {
    start,
    stop,
    available() {
      return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    },
    running() {
      return running;
    },
  };
})();
