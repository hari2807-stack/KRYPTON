(() => {
  const HANDS_VERSION = "0.4.1675469240";
  const HANDS_BASE = `https://cdn.jsdelivr.net/npm/@mediapipe/hands@${HANDS_VERSION}/`;
  const PINCH_ON = 0.048;
  const PINCH_OFF = 0.078;
  const DEAD_ZONE = 0.0035;
  const SMOOTH = 0.38;
  const GAIN = 5.8;
  const ROTATE_DEAD = 2.4;
  const SCALE_DEAD = 0.005;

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
  let lastGestureAt = 0;
  let lastGestureType = "";
  let smoothDx = 0;
  let smoothDy = 0;
  let mirroredPreview = true;

  function dist(a, b) {
    if (!a || !b) return 999;
    const dx = a.x - b.x;
    const dy = a.y - b.y;
    const dz = (a.z || 0) - (b.z || 0);
    return Math.hypot(dx, dy, dz);
  }

  function fingerExtended(lm, tip, pip) {
    return dist(lm[tip], lm[0]) > dist(lm[pip], lm[0]) * 1.08;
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

  function mapWorldDelta(dx, dy, mirrored) {
    const flip = mirrored !== false;
    return { dx: flip ? -dx : dx, dy };
  }

  function displayFromLandmark(x, y, mirrored) {
    const flip = mirrored !== false;
    return { x: flip ? 1 - x : x, y };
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
    if (gesture.type === "scale" && now - lastGestureAt < 32) return;
    lastGestureType = gesture.type;
    lastGestureAt = now;
    onGesture(gesture);
  }

  function fail(message) {
    if (typeof onError === "function") onError(message);
  }

  function handleSingleHand(lm) {
    const pinchDist = dist(lm[4], lm[8]);
    if (pinchDist < PINCH_ON) {
      const x = (lm[8].x + lm[4].x) / 2;
      const y = (lm[8].y + lm[4].y) / 2;
      if (!pinchActive) {
        pinchActive = true;
        lastPinch = { x, y };
        lastAngle = palmAngle(lm);
        emit({ type: "pinch", x, y, display: displayFromLandmark(x, y, mirroredPreview) });
      } else if (lastPinch) {
        const angle = palmAngle(lm);
        if (lastAngle != null) {
          let degrees = ((angle - lastAngle) * 180) / Math.PI;
          if (degrees > 180) degrees -= 360;
          if (degrees < -180) degrees += 360;
          if (Math.abs(degrees) > ROTATE_DEAD) emit({ type: "rotate", degrees });
        }
        lastAngle = angle;
        const rawDx = (x - lastPinch.x) * GAIN;
        const rawDy = (y - lastPinch.y) * GAIN;
        if (Math.hypot(rawDx, rawDy) < DEAD_ZONE) {
          return;
        }
        smoothDx = smoothDx * (1 - SMOOTH) + rawDx * SMOOTH;
        smoothDy = smoothDy * (1 - SMOOTH) + rawDy * SMOOTH;
        const mapped = mapWorldDelta(smoothDx, smoothDy, mirroredPreview);
        emit({
          type: "pinch-drag",
          dx: mapped.dx,
          dy: mapped.dy,
          x,
          y,
          display: displayFromLandmark(x, y, mirroredPreview),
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
      emit({ type: "point", x: lm[8].x, y: lm[8].y, display: displayFromLandmark(lm[8].x, lm[8].y, mirroredPreview) });
      return;
    }
    if (isOpen(lm)) emit({ type: "open" });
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
          if (Math.abs(delta) > SCALE_DEAD) emit({ type: "scale", delta });
        }
        if (lastTwoAngle != null) {
          let degrees = ((angle - lastTwoAngle) * 180) / Math.PI;
          if (degrees > 180) degrees -= 360;
          if (degrees < -180) degrees += 360;
          if (Math.abs(degrees) > 4) emit({ type: "rotate", degrees });
        }
        lastTwoHand = gap;
        lastTwoAngle = angle;
        return;
      }
      lastTwoHand = null;
      lastTwoAngle = null;
      const pinching = isPinching(left) ? left : (isPinching(right) ? right : left);
      handleSingleHand(pinching);
      return;
    }
    lastTwoHand = null;
    lastTwoAngle = null;
    handleSingleHand(list[0]);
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
    mirroredPreview = options.mirrored !== false;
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
    videoEl.classList.toggle("mirror", mirroredPreview);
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
      minDetectionConfidence: 0.58,
      minTrackingConfidence: 0.45,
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
    if (raf) window.requestAnimationFrame && window.cancelAnimationFrame(raf);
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
    mapWorldDelta,
    displayFromLandmark,
    PINCH_ON,
    PINCH_OFF,
    DEAD_ZONE,
    SMOOTH,
    GAIN,
    config: {
      deadZone: DEAD_ZONE,
      smoothing: SMOOTH,
      gain: GAIN,
      pinchOn: PINCH_ON,
      pinchOff: PINCH_OFF,
      rotateDead: ROTATE_DEAD,
      scaleDead: SCALE_DEAD,
      confidence: 0.5,
    },
    available() {
      return !!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    },
    running() {
      return running;
    },
  };
})();
