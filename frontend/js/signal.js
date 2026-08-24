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

  let activeModel = null;

  function hexToRgb(hex) {
    let c = hex.replace("#", "");
    if (c.length === 3) c = c.split("").map((x) => x + x).join("");
    const num = parseInt(c, 16);
    return [(num >> 16) / 255, ((num >> 8) & 255) / 255, (num & 255) / 255];
  }

  function getProceduralModelGeometry(type, scale = 1.0, color = [0.37, 0.95, 0.66]) {
    const s = 0.35 * scale;
    const lines = [];
    const triangles = [];
    const t = type.toLowerCase();

    if (t.includes("train") || t.includes("locomotive")) {
      // Procedural Train Model: Locomotive body, cabin, smokestack, wheels, cowcatcher
      // Cabin (box)
      const cab = [
        [-s * 0.8, -s * 0.2, -s * 0.4], [s * 0.2, -s * 0.2, -s * 0.4], [s * 0.2, s * 0.6, -s * 0.4], [-s * 0.8, s * 0.6, -s * 0.4],
        [-s * 0.8, -s * 0.2, s * 0.4], [s * 0.2, -s * 0.2, s * 0.4], [s * 0.2, s * 0.6, s * 0.4], [-s * 0.8, s * 0.6, s * 0.4],
      ];
      const cabEdges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      cabEdges.forEach(([a, b]) => lines.push(...cab[a], ...cab[b]));
      // Boiler (cylinder/box extending forward)
      const boiler = [
        [s * 0.2, -s * 0.2, -s * 0.35], [s * 1.2, -s * 0.2, -s * 0.35], [s * 1.2, s * 0.35, -s * 0.35], [s * 0.2, s * 0.35, -s * 0.35],
        [s * 0.2, -s * 0.2, s * 0.35], [s * 1.2, -s * 0.2, s * 0.35], [s * 1.2, s * 0.35, s * 0.35], [s * 0.2, s * 0.35, s * 0.35],
      ];
      cabEdges.forEach(([a, b]) => lines.push(...boiler[a], ...boiler[b]));
      // Smokestack (vertical funnel)
      lines.push(s * 0.9, s * 0.35, 0, s * 0.9, s * 0.75, 0);
      lines.push(s * 0.8, s * 0.75, 0, s * 1.0, s * 0.75, 0);
      // Cowcatcher (front triangle)
      lines.push(s * 1.2, -s * 0.2, -s * 0.35, s * 1.5, -s * 0.3, 0);
      lines.push(s * 1.2, -s * 0.2, s * 0.35, s * 1.5, -s * 0.3, 0);
      lines.push(s * 1.2, s * 0.1, 0, s * 1.5, -s * 0.3, 0);
      // Wheels (circles / octagons)
      [-0.5, 0, 0.6, 1.0].forEach((wx) => {
        const wr = s * 0.18;
        const wy = -s * 0.25;
        [-s * 0.42, s * 0.42].forEach((wz) => {
          for (let i = 0; i < 6; i++) {
            const a1 = (i * Math.PI) / 3;
            const a2 = ((i + 1) * Math.PI) / 3;
            lines.push(wx * s + Math.cos(a1) * wr, wy + Math.sin(a1) * wr, wz, wx * s + Math.cos(a2) * wr, wy + Math.sin(a2) * wr, wz);
          }
        });
      });
    } else if (t.includes("car") || t.includes("vehicle")) {
      // Procedural Car: chassis, roof, wheels
      const chassis = [
        [-s * 0.9, -s * 0.2, -s * 0.45], [s * 0.9, -s * 0.2, -s * 0.45], [s * 0.9, s * 0.1, -s * 0.45], [-s * 0.9, s * 0.1, -s * 0.45],
        [-s * 0.9, -s * 0.2, s * 0.45], [s * 0.9, -s * 0.2, s * 0.45], [s * 0.9, s * 0.1, s * 0.45], [-s * 0.9, s * 0.1, s * 0.45],
      ];
      const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      edges.forEach(([a, b]) => lines.push(...chassis[a], ...chassis[b]));
      const roof = [
        [-s * 0.4, s * 0.1, -s * 0.35], [s * 0.3, s * 0.1, -s * 0.35], [s * 0.2, s * 0.45, -s * 0.3], [-s * 0.3, s * 0.45, -s * 0.3],
        [-s * 0.4, s * 0.1, s * 0.35], [s * 0.3, s * 0.1, s * 0.35], [s * 0.2, s * 0.45, s * 0.3], [-s * 0.3, s * 0.45, s * 0.3],
      ];
      edges.forEach(([a, b]) => lines.push(...roof[a], ...roof[b]));
      // Wheels
      [-0.55, 0.55].forEach((wx) => {
        const wr = s * 0.16;
        const wy = -s * 0.22;
        [-s * 0.48, s * 0.48].forEach((wz) => {
          for (let i = 0; i < 6; i++) {
            const a1 = (i * Math.PI) / 3;
            const a2 = ((i + 1) * Math.PI) / 3;
            lines.push(wx * s + Math.cos(a1) * wr, wy + Math.sin(a1) * wr, wz, wx * s + Math.cos(a2) * wr, wy + Math.sin(a2) * wr, wz);
          }
        });
      });
    } else if (t.includes("robot") || t.includes("avatar")) {
      // Procedural Robot: head, torso, arms, legs
      // Head
      const head = [
        [-s * 0.2, s * 0.4, -s * 0.2], [s * 0.2, s * 0.4, -s * 0.2], [s * 0.2, s * 0.7, -s * 0.2], [-s * 0.2, s * 0.7, -s * 0.2],
        [-s * 0.2, s * 0.4, s * 0.2], [s * 0.2, s * 0.4, s * 0.2], [s * 0.2, s * 0.7, s * 0.2], [-s * 0.2, s * 0.7, s * 0.2],
      ];
      const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      edges.forEach(([a, b]) => lines.push(...head[a], ...head[b]));
      // Torso
      const torso = [
        [-s * 0.35, -s * 0.2, -s * 0.25], [s * 0.35, -s * 0.2, -s * 0.25], [s * 0.35, s * 0.35, -s * 0.25], [-s * 0.35, s * 0.35, -s * 0.25],
        [-s * 0.35, -s * 0.2, s * 0.25], [s * 0.35, -s * 0.2, s * 0.25], [s * 0.35, s * 0.35, s * 0.25], [-s * 0.35, s * 0.35, s * 0.25],
      ];
      edges.forEach(([a, b]) => lines.push(...torso[a], ...torso[b]));
      // Arms & legs
      lines.push(-s * 0.45, s * 0.3, 0, -s * 0.55, -s * 0.15, 0);
      lines.push(s * 0.45, s * 0.3, 0, s * 0.55, -s * 0.15, 0);
      lines.push(-s * 0.2, -s * 0.2, 0, -s * 0.2, -s * 0.7, 0);
      lines.push(s * 0.2, -s * 0.2, 0, s * 0.2, -s * 0.7, 0);
      // Antenna
      lines.push(0, s * 0.7, 0, 0, s * 0.9, 0);
    } else if (t.includes("sphere") || t.includes("orb") || t.includes("planet")) {
      // Wireframe sphere with latitude and longitude rings
      const rings = 6;
      for (let i = 0; i < rings; i++) {
        const phi = (i * Math.PI) / rings - Math.PI / 2;
        const r = Math.cos(phi) * s;
        const y = Math.sin(phi) * s;
        for (let j = 0; j < 12; j++) {
          const a1 = (j * Math.PI) / 6;
          const a2 = ((j + 1) * Math.PI) / 6;
          lines.push(Math.cos(a1) * r, y, Math.sin(a1) * r, Math.cos(a2) * r, y, Math.sin(a2) * r);
        }
      }
      for (let j = 0; j < 4; j++) {
        const a = (j * Math.PI) / 4;
        for (let i = 0; i < 12; i++) {
          const p1 = (i * Math.PI) / 6;
          const p2 = ((i + 1) * Math.PI) / 6;
          lines.push(Math.cos(p1) * s * Math.cos(a), Math.sin(p1) * s, Math.cos(p1) * s * Math.sin(a),
                     Math.cos(p2) * s * Math.cos(a), Math.sin(p2) * s, Math.cos(p2) * s * Math.sin(a));
        }
      }
    } else if (t.includes("pyramid")) {
      const top = [0, s * 0.8, 0];
      const b0 = [-s * 0.6, -s * 0.4, -s * 0.6];
      const b1 = [s * 0.6, -s * 0.4, -s * 0.6];
      const b2 = [s * 0.6, -s * 0.4, s * 0.6];
      const b3 = [-s * 0.6, -s * 0.4, s * 0.6];
      lines.push(...b0, ...b1, ...b1, ...b2, ...b2, ...b3, ...b3, ...b0);
      lines.push(...top, ...b0, ...top, ...b1, ...top, ...b2, ...top, ...b3);
    } else if (t.includes("cylinder")) {
      for (let j = 0; j < 8; j++) {
        const a1 = (j * Math.PI) / 4;
        const a2 = ((j + 1) * Math.PI) / 4;
        const x1 = Math.cos(a1) * s * 0.5, z1 = Math.sin(a1) * s * 0.5;
        const x2 = Math.cos(a2) * s * 0.5, z2 = Math.sin(a2) * s * 0.5;
        lines.push(x1, s * 0.6, z1, x2, s * 0.6, z2);
        lines.push(x1, -s * 0.6, z1, x2, -s * 0.6, z2);
        lines.push(x1, s * 0.6, z1, x1, -s * 0.6, z1);
      }
    } else if (t.includes("building") || t.includes("tower")) {
      const b = [
        [-s * 0.4, -s * 0.6, -s * 0.4], [s * 0.4, -s * 0.6, -s * 0.4], [s * 0.4, s * 0.9, -s * 0.4], [-s * 0.4, s * 0.9, -s * 0.4],
        [-s * 0.4, -s * 0.6, s * 0.4], [s * 0.4, -s * 0.6, s * 0.4], [s * 0.4, s * 0.9, s * 0.4], [-s * 0.4, s * 0.9, s * 0.4],
      ];
      const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      edges.forEach(([a, b_idx]) => lines.push(...b[a], ...b[b_idx]));
      lines.push(0, s * 0.9, 0, 0, s * 1.2, 0);
    } else if (t.includes("tree")) {
      // Trunk + foliage cones
      lines.push(0, -s * 0.6, 0, 0, 0, 0);
      [-s * 0.1, s * 0.1].forEach(ox => lines.push(ox, -s * 0.6, 0, ox, 0, 0));
      for (let layer = 0; layer < 3; layer++) {
        const ly = -0.1 + layer * 0.35;
        const lw = s * (0.6 - layer * 0.15);
        for (let j = 0; j < 6; j++) {
          const a1 = (j * Math.PI) / 3;
          const a2 = ((j + 1) * Math.PI) / 3;
          lines.push(Math.cos(a1) * lw, ly * s, Math.sin(a1) * lw, Math.cos(a2) * lw, ly * s, Math.sin(a2) * lw);
          lines.push(Math.cos(a1) * lw, ly * s, Math.sin(a1) * lw, 0, (ly + 0.4) * s, 0);
        }
      }
    } else {
      // Default / Cube / Generic 3D Mesh
      const cube = [
        [-s, -s, -s], [s, -s, -s], [s, s, -s], [-s, s, -s],
        [-s, -s, s], [s, -s, s], [s, s, s], [-s, s, s],
      ];
      const edges = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      edges.forEach(([a, b]) => lines.push(...cube[a], ...cube[b]));
    }

    const lineCol = [];
    for (let i = 0; i < lines.length / 3; i++) {
      lineCol.push(color[0], color[1], color[2]);
    }

    return { lines, lineCol };
  }

  function set3DObject(name, category = "model", scale = 1.0, color = "#5fe0a5") {
    if (!name) {
      activeModel = null;
      updateHud();
      return;
    }
    const col = Array.isArray(color) ? color : hexToRgb(color || "#5fe0a5");
    activeModel = {
      name: name.trim(),
      category: category || "model",
      scale: Number(scale) || 1.0,
      color: col,
    };
    updateHud();
  }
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
    if (activeModel) {
      hud.textContent = `3D Object: ${activeModel.name.toUpperCase()} (scale ${activeModel.scale}) · ${mode} · drag to orbit / wheel to zoom`;
      return;
    }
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
    if (activeModel) {
      const modelGeo = getProceduralModelGeometry(activeModel.name, activeModel.scale, activeModel.color);
      linePos.push(...modelGeo.lines);
      lineCol.push(...modelGeo.lineCol);
    }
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

  window.KryptonSignal = { resize, reload: loadNodes, set3DObject };
  seedParticles();
  resize();
  updateHud();
  loadNodes();
  draw();
})();
