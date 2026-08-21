(() => {
  const canvas = document.getElementById("signal-canvas");
  const hud = document.getElementById("signal-hud");
  if (!canvas || !hud) return;

  const gl =
    canvas.getContext("webgl", { antialias: false, alpha: false, failIfMajorPerformanceCaveat: false }) ||
    canvas.getContext("experimental-webgl", { antialias: false, alpha: false, failIfMajorPerformanceCaveat: false });
  const ctx2d = gl ? null : canvas.getContext("2d");
  if (!gl && !ctx2d) {
    hud.textContent = "Signal renderer unavailable on this device.";
    return;
  }

  let nodes = [
    { label: "KRYPTON", detail: "live", x: 0, y: 0.08, z: 0, c: [0.37, 0.95, 0.66], size: 26 },
    { label: "tools", detail: "ready", x: 0.78, y: 0.18, z: 0.12, c: [0.55, 0.86, 1], size: 16 },
    { label: "memory", detail: "0", x: -0.72, y: 0.12, z: 0.18, c: [1, 0.86, 0.42], size: 16 },
    { label: "tasks", detail: "0", x: 0.18, y: -0.52, z: 0.38, c: [1, 0.5, 0.52], size: 15 },
    { label: "files", detail: "0", x: -0.28, y: 0.52, z: -0.32, c: [0.72, 0.8, 1], size: 15 },
    { label: "session", detail: "idle", x: 0.42, y: 0.42, z: -0.48, c: [0.7, 1, 0.82], size: 14 },
  ];
  let particles = [];
  let selected = 0;
  let yaw = 0.55;
  let pitch = 0.32;
  let distance = 3.15;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  let lastMvp = new Float32Array(16);
  let pulse = 0;
  let activityLevel = 0.25;
  const mobile = Math.min(window.innerWidth, window.innerHeight) < 720 || window.matchMedia("(pointer: coarse)").matches;
  const particleCount = mobile ? 36 : 90;

  let program = null;
  let posLoc = 0;
  let colLoc = 0;
  let mvpLoc = null;
  let posBuf = null;
  let colBuf = null;

  if (gl) {
    const vs = `
      attribute vec3 aPos;
      attribute vec3 aCol;
      uniform mat4 uMVP;
      varying vec3 vCol;
      void main() {
        gl_Position = uMVP * vec4(aPos, 1.0);
        vCol = aCol;
      }
    `;
    const fs = `
      precision mediump float;
      varying vec3 vCol;
      void main() {
        gl_FragColor = vec4(vCol, 1.0);
      }
    `;
    function compile(type, src) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, src);
      gl.compileShader(shader);
      return shader;
    }
    program = gl.createProgram();
    gl.attachShader(program, compile(gl.VERTEX_SHADER, vs));
    gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      hud.textContent = "Signal WebGL failed; using canvas fallback.";
    } else {
      gl.useProgram(program);
      posLoc = gl.getAttribLocation(program, "aPos");
      colLoc = gl.getAttribLocation(program, "aCol");
      mvpLoc = gl.getUniformLocation(program, "uMVP");
      posBuf = gl.createBuffer();
      colBuf = gl.createBuffer();
    }
  }

  const useGl = Boolean(gl && program && gl.getProgramParameter(program, gl.LINK_STATUS));

  function resize() {
    const parent = canvas.parentElement || canvas;
    const rect = parent.getBoundingClientRect();
    const cssW = Math.max(rect.width || parent.clientWidth || 640, 280);
    const cssH = Math.max(rect.height || parent.clientHeight || 360, 300);
    const dpr = Math.min(window.devicePixelRatio || 1, mobile ? 1.5 : 2);
    canvas.width = Math.floor(cssW * dpr);
    canvas.height = Math.floor(cssH * dpr);
    canvas.style.width = cssW + "px";
    canvas.style.height = cssH + "px";
    if (useGl) gl.viewport(0, 0, canvas.width, canvas.height);
  }

  function mul(a, b) {
    const o = new Float32Array(16);
    for (let i = 0; i < 4; i += 1) {
      for (let j = 0; j < 4; j += 1) {
        o[j * 4 + i] =
          a[i] * b[j * 4] + a[i + 4] * b[j * 4 + 1] + a[i + 8] * b[j * 4 + 2] + a[i + 12] * b[j * 4 + 3];
      }
    }
    return o;
  }

  function matIdentity() {
    const m = new Float32Array(16);
    m[0] = m[5] = m[10] = m[15] = 1;
    return m;
  }

  function perspective(fov, aspect, near, far) {
    const f = 1 / Math.tan(fov / 2);
    const m = matIdentity();
    m[0] = f / aspect;
    m[5] = f;
    m[10] = (far + near) / (near - far);
    m[11] = -1;
    m[14] = (2 * far * near) / (near - far);
    m[15] = 0;
    return m;
  }

  function translation(z) {
    const m = matIdentity();
    m[14] = z;
    return m;
  }

  function rotation() {
    const cy = Math.cos(yaw);
    const sy = Math.sin(yaw);
    const cp = Math.cos(pitch);
    const sp = Math.sin(pitch);
    const ry = new Float32Array([cy, 0, -sy, 0, 0, 1, 0, 0, sy, 0, cy, 0, 0, 0, 0, 1]);
    const rx = new Float32Array([1, 0, 0, 0, 0, cp, sp, 0, 0, -sp, cp, 0, 0, 0, 0, 1]);
    return mul(rx, ry);
  }

  function mvpMatrix() {
    const aspect = canvas.width / Math.max(canvas.height, 1);
    return mul(perspective(0.9, aspect, 0.2, 20), mul(translation(-distance), rotation()));
  }

  function project(x, y, z, mvp, w, h) {
    const nx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
    const ny = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
    const nw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
    if (Math.abs(nw) < 0.0001) return null;
    return [((nx / nw + 1) * 0.5) * w, ((1 - ny / nw) * 0.5) * h];
  }

  function seedParticles() {
    particles = [];
    for (let i = 0; i < particleCount; i += 1) {
      const a = Math.random() * Math.PI * 2;
      const b = Math.acos(Math.random() * 2 - 1);
      const r = 0.55 + Math.random() * 1.2;
      particles.push({
        x: Math.sin(b) * Math.cos(a) * r,
        y: Math.cos(b) * r * 0.55,
        z: Math.sin(b) * Math.sin(a) * r,
        s: 0.004 + Math.random() * 0.01,
      });
    }
  }

  function updateHud() {
    const mode = useGl ? "webgl" : "canvas";
    const node = nodes[selected];
    if (!node) {
      hud.textContent = `Signal space · ${mode} · drag to orbit`;
      return;
    }
    hud.textContent = `${node.label} · ${node.detail || "live"} · ${mode} · drag orbit · click a node`;
  }

  async function loadNodes() {
    try {
      const status = await fetch("/api/status").then((r) => r.json());
      const memory = await fetch("/api/memory").then((r) => r.json());
      const counts = status.counts || {};
      const recent = (status.recent_activity || []).length;
      activityLevel = Math.min(1, 0.18 + (counts.facts || 0) * 0.03 + recent * 0.08);
      nodes = [
        { label: "KRYPTON", detail: status.mode, x: 0, y: 0.08, z: 0, c: [0.37, 0.95, 0.66], size: 26 },
        { label: "tools", detail: String(counts.tools || 0), x: 0.78, y: 0.18, z: 0.12, c: [0.55, 0.86, 1], size: 16 },
        { label: "memory", detail: String(counts.facts || 0), x: -0.72, y: 0.12, z: 0.18, c: [1, 0.86, 0.42], size: 16 },
        { label: "tasks", detail: String(counts.tasks || 0), x: 0.18, y: -0.52, z: 0.38, c: [1, 0.5, 0.52], size: 15 },
        { label: "files", detail: String(counts.files || 0), x: -0.28, y: 0.52, z: -0.32, c: [0.72, 0.8, 1], size: 15 },
        { label: "session", detail: (status.current_session && status.current_session.title) || "idle", x: 0.42, y: 0.42, z: -0.48, c: [0.7, 1, 0.82], size: 14 },
      ];
      (memory.facts || []).slice(0, mobile ? 4 : 8).forEach((fact, index) => {
        const a = index * 0.78;
        nodes.push({
          label: fact.key,
          detail: fact.category || "memory",
          x: Math.cos(a) * 1.05,
          y: Math.sin(a * 0.55) * 0.38,
          z: Math.sin(a) * 1.05,
          c: [0.4, 0.95, 0.72],
          size: 11,
        });
      });
      selected = Math.min(selected, nodes.length - 1);
      updateHud();
    } catch (error) {
      hud.textContent = `Signal feed unavailable: ${error.message}`;
    }
  }

  function sceneGeometry() {
    const linePos = [];
    const lineCol = [];
    particles.forEach((p, i) => {
      const t = pulse * p.s * 40 + i;
      const x = p.x + Math.sin(t) * 0.03;
      const y = p.y + Math.cos(t * 0.7) * 0.02;
      const glow = 0.45 + activityLevel * 0.4;
      linePos.push(x, y, p.z, x + 0.04, y + 0.03, p.z);
      lineCol.push(0.35 + glow * 0.2, 0.7, 0.75, 0.35 + glow * 0.2, 0.7, 0.75);
    });
    const wire = [
      [0.95, 0, 0], [-0.95, 0, 0], [0, 0.95, 0], [0, -0.95, 0], [0, 0, 0.95], [0, 0, -0.95],
    ];
    const edges = [[0, 2], [0, 3], [0, 4], [0, 5], [1, 2], [1, 3], [1, 4], [1, 5], [2, 4], [2, 5], [3, 4], [3, 5]];
    edges.forEach(([a, b]) => {
      linePos.push(...wire[a], ...wire[b]);
      lineCol.push(0.4, 0.92, 0.68, 0.4, 0.92, 0.68);
    });
    nodes.forEach((node, index) => {
      if (index === 0) return;
      linePos.push(0, 0.08, 0, node.x, node.y, node.z);
      lineCol.push(0.25, 0.65, 0.48, node.c[0], node.c[1], node.c[2]);
    });
    const triPos = [];
    const triCol = [];
    nodes.forEach((node, index) => {
      const beat = index === selected ? 1.25 + Math.sin(pulse * 2.4) * 0.2 : 1;
      const s = 0.09 * beat;
      const verts = [
        [node.x, node.y + s, node.z],
        [node.x + s, node.y, node.z],
        [node.x, node.y - s, node.z],
        [node.x, node.y + s, node.z],
        [node.x - s, node.y, node.z],
        [node.x, node.y - s, node.z],
        [node.x, node.y, node.z + s],
        [node.x + s, node.y, node.z],
        [node.x, node.y, node.z - s],
      ];
      verts.forEach((v) => {
        triPos.push(...v);
        triCol.push(node.c[0], node.c[1], node.c[2]);
      });
    });
    return { linePos, lineCol, triPos, triCol };
  }

  function drawGl(geo, mvp) {
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0.03, 0.045, 0.06, 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.disable(gl.DEPTH_TEST);
    gl.uniformMatrix4fv(mvpLoc, false, mvp);
    function bind(pos, col) {
      gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(pos), gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(posLoc, 3, gl.FLOAT, false, 0, 0);
      gl.enableVertexAttribArray(posLoc);
      gl.bindBuffer(gl.ARRAY_BUFFER, colBuf);
      gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(col), gl.DYNAMIC_DRAW);
      gl.vertexAttribPointer(colLoc, 3, gl.FLOAT, false, 0, 0);
      gl.enableVertexAttribArray(colLoc);
    }
    bind(geo.linePos, geo.lineCol);
    gl.drawArrays(gl.LINES, 0, geo.linePos.length / 3);
    bind(geo.triPos, geo.triCol);
    gl.drawArrays(gl.TRIANGLES, 0, geo.triPos.length / 3);
  }

  function draw2d(geo, mvp) {
    const w = canvas.width;
    const h = canvas.height;
    ctx2d.setTransform(1, 0, 0, 1, 0, 0);
    ctx2d.fillStyle = "#070b10";
    ctx2d.fillRect(0, 0, w, h);
    ctx2d.lineWidth = Math.max(2, w / 480);
    ctx2d.lineCap = "round";
    for (let i = 0; i < geo.linePos.length; i += 6) {
      const a = project(geo.linePos[i], geo.linePos[i + 1], geo.linePos[i + 2], mvp, w, h);
      const b = project(geo.linePos[i + 3], geo.linePos[i + 4], geo.linePos[i + 5], mvp, w, h);
      if (!a || !b) continue;
      ctx2d.strokeStyle = `rgb(${Math.round(geo.lineCol[i] * 255)},${Math.round(geo.lineCol[i + 1] * 255)},${Math.round(geo.lineCol[i + 2] * 255)})`;
      ctx2d.beginPath();
      ctx2d.moveTo(a[0], a[1]);
      ctx2d.lineTo(b[0], b[1]);
      ctx2d.stroke();
    }
    nodes.forEach((node, index) => {
      const p = project(node.x, node.y, node.z, mvp, w, h);
      if (!p) return;
      const r = (index === selected ? 16 : 10) * (canvas.width / 900);
      ctx2d.fillStyle = `rgb(${Math.round(node.c[0] * 255)},${Math.round(node.c[1] * 255)},${Math.round(node.c[2] * 255)})`;
      ctx2d.beginPath();
      ctx2d.moveTo(p[0], p[1] - r);
      ctx2d.lineTo(p[0] + r, p[1]);
      ctx2d.lineTo(p[0], p[1] + r);
      ctx2d.lineTo(p[0] - r, p[1]);
      ctx2d.closePath();
      ctx2d.fill();
    });
  }

  function draw() {
    pulse += 0.018 + activityLevel * 0.02;
    if (canvas.width < 8 || canvas.height < 8) resize();
    const mvp = mvpMatrix();
    lastMvp = mvp;
    const geo = sceneGeometry();
    if (useGl) drawGl(geo, mvp);
    else draw2d(geo, mvp);
    if (!dragging && !document.body.classList.contains("reduce-motion")) {
      yaw += 0.0018 + activityLevel * 0.001;
    }
    requestAnimationFrame(draw);
  }

  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
    const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
    let best = -1;
    let bestD = 36 * (canvas.width / Math.max(rect.width, 1));
    nodes.forEach((node, index) => {
      const p = project(node.x, node.y, node.z, lastMvp, canvas.width, canvas.height);
      if (!p) return;
      const d = Math.hypot(p[0] - x, p[1] - y);
      if (d < bestD) {
        bestD = d;
        best = index;
      }
    });
    if (best >= 0) {
      selected = best;
      updateHud();
    }
  }

  canvas.addEventListener("pointerdown", (event) => {
    dragging = true;
    lastX = event.clientX;
    lastY = event.clientY;
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointerup", (event) => {
    const dx = Math.abs(event.clientX - lastX);
    const dy = Math.abs(event.clientY - lastY);
    dragging = false;
    if (dx < 6 && dy < 6) pick(event);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    yaw += (event.clientX - lastX) * 0.01;
    pitch = Math.max(-1.1, Math.min(1.1, pitch + (event.clientY - lastY) * 0.01));
    lastX = event.clientX;
    lastY = event.clientY;
  });
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    distance = Math.min(7.5, Math.max(1.7, distance + event.deltaY * 0.003));
  }, { passive: false });

  if (window.ResizeObserver) {
    new ResizeObserver(resize).observe(canvas.parentElement || canvas);
  }
  window.addEventListener("resize", resize);

  window.KryptonSignal = { resize, reload: loadNodes };
  seedParticles();
  resize();
  updateHud();
  loadNodes();
  draw();
})();
