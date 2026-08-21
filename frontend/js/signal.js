(() => {
  const canvas = document.getElementById("signal-canvas");
  const hud = document.getElementById("signal-hud");
  if (!canvas) return;

  const gl = canvas.getContext("webgl", {
    antialias: false,
    alpha: false,
    failIfMajorPerformanceCaveat: false,
  });
  if (!gl) {
    hud.textContent = "WebGL is unavailable on this device.";
    return;
  }

  const vs = `
    attribute vec3 aPos;
    attribute vec3 aCol;
    uniform mat4 uMVP;
    varying vec3 vCol;
    void main() {
      gl_Position = uMVP * vec4(aPos, 1.0);
      gl_PointSize = 9.0;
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
    if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
      hud.textContent = "Signal shader failed: " + gl.getShaderInfoLog(shader);
    }
    return shader;
  }

  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, vs));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(program);
  if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
    hud.textContent = "Signal program failed: " + gl.getProgramInfoLog(program);
  }
  gl.useProgram(program);

  const posLoc = gl.getAttribLocation(program, "aPos");
  const colLoc = gl.getAttribLocation(program, "aCol");
  const mvpLoc = gl.getUniformLocation(program, "uMVP");
  const posBuf = gl.createBuffer();
  const colBuf = gl.createBuffer();

  let nodes = [];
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
  let activityLevel = 0.2;
  const mobile = Math.min(window.innerWidth, window.innerHeight) < 720 || window.matchMedia("(pointer: coarse)").matches;
  const particleCount = mobile ? 48 : 140;

  function resize() {
    const parent = canvas.parentElement || canvas;
    const rect = parent.getBoundingClientRect();
    const dpr = Math.min(devicePixelRatio || 1, mobile ? 1.5 : 2);
    canvas.width = Math.max(280, Math.floor(rect.width * dpr));
    canvas.height = Math.max(220, Math.floor(rect.height * dpr));
    gl.viewport(0, 0, canvas.width, canvas.height);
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

  function perspective(fov, aspect, near, far) {
    const f = 1 / Math.tan(fov / 2);
    const m = new Float32Array(16);
    m[0] = f / aspect;
    m[5] = f;
    m[10] = (far + near) / (near - far);
    m[11] = -1;
    m[14] = (2 * far * near) / (near - far);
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

  function seedParticles() {
    particles = [];
    for (let i = 0; i < particleCount; i += 1) {
      const a = Math.random() * Math.PI * 2;
      const b = Math.acos(Math.random() * 2 - 1);
      const r = 0.55 + Math.random() * 1.35;
      particles.push({
        x: Math.sin(b) * Math.cos(a) * r,
        y: Math.cos(b) * r * 0.55,
        z: Math.sin(b) * Math.sin(a) * r,
        s: 0.004 + Math.random() * 0.01,
      });
    }
  }

  function project(x, y, z, mvp, w, h) {
    const nx = mvp[0] * x + mvp[4] * y + mvp[8] * z + mvp[12];
    const ny = mvp[1] * x + mvp[5] * y + mvp[9] * z + mvp[13];
    const nw = mvp[3] * x + mvp[7] * y + mvp[11] * z + mvp[15];
    if (Math.abs(nw) < 0.0001) return null;
    return [((nx / nw + 1) * 0.5) * w, ((1 - ny / nw) * 0.5) * h];
  }

  function updateHud() {
    const node = nodes[selected];
    if (!node) {
      hud.textContent = "Signal space · drag to orbit · pinch/wheel to zoom";
      return;
    }
    hud.textContent = `${node.label} · ${node.detail || "live"} · drag orbit · click another node`;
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

  function draw() {
    pulse += 0.018 + activityLevel * 0.02;
    if (canvas.width < 2 || canvas.height < 2) resize();
    gl.clearColor(0.027, 0.035, 0.045, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.disable(gl.BLEND);
    gl.disable(gl.DEPTH_TEST);

    const linePos = [];
    const lineCol = [];
    particles.forEach((p, i) => {
      const t = pulse * p.s * 40 + i;
      const x = p.x + Math.sin(t) * 0.03;
      const y = p.y + Math.cos(t * 0.7) * 0.02;
      const glow = 0.35 + activityLevel * 0.4;
      linePos.push(x, y, p.z, x + 0.02, y + 0.02, p.z);
      lineCol.push(0.3 + glow * 0.2, 0.55 + glow * 0.25, 0.62, 0.3 + glow * 0.2, 0.55 + glow * 0.25, 0.62);
    });
    const wire = [
      [0.95, 0, 0], [-0.95, 0, 0], [0, 0.95, 0], [0, -0.95, 0], [0, 0, 0.95], [0, 0, -0.95],
    ];
    const edges = [[0, 2], [0, 3], [0, 4], [0, 5], [1, 2], [1, 3], [1, 4], [1, 5], [2, 4], [2, 5], [3, 4], [3, 5]];
    edges.forEach(([a, b]) => {
      linePos.push(...wire[a], ...wire[b]);
      lineCol.push(0.28, 0.78, 0.58, 0.28, 0.78, 0.58);
    });
    nodes.forEach((node, index) => {
      if (index === 0) return;
      linePos.push(0, 0.08, 0, node.x, node.y, node.z);
      lineCol.push(0.2, 0.55, 0.4, node.c[0], node.c[1], node.c[2]);
    });

    const triPos = [];
    const triCol = [];
    nodes.forEach((node, index) => {
      const beat = index === selected ? 1 + Math.sin(pulse * 2.4) * 0.22 : 1;
      const s = (0.045 + (node.size || 12) / 420) * beat;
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

    const aspect = canvas.width / Math.max(canvas.height, 1);
    const mvp = mul(perspective(0.86, aspect, 0.1, 24), rotation());
    mvp[14] -= distance;
    lastMvp = mvp;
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

    bind(linePos, lineCol);
    gl.drawArrays(gl.LINES, 0, linePos.length / 3);
    bind(triPos, triCol);
    gl.drawArrays(gl.TRIANGLES, 0, triPos.length / 3);

    if (!dragging && !document.body.classList.contains("reduce-motion")) {
      yaw += 0.0016 + activityLevel * 0.0012;
    }
    requestAnimationFrame(draw);
  }

  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
    const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
    let best = -1;
    let bestD = 28 * (canvas.width / Math.max(rect.width, 1));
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

  window.KryptonSignal = { resize, reload: loadNodes };
  seedParticles();
  resize();
  loadNodes();
  draw();
})();
