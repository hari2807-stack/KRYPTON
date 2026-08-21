(() => {
  const canvas = document.getElementById("signal-canvas");
  const hud = document.getElementById("signal-hud");
  if (!canvas) return;

  const gl = canvas.getContext("webgl");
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
      gl_PointSize = 22.0;
      vCol = aCol;
    }
  `;
  const fs = `
    precision mediump float;
    varying vec3 vCol;
    void main() {
      vec2 p = gl_PointCoord * 2.0 - 1.0;
      float d = dot(p, p);
      if (d > 1.0) discard;
      gl_FragColor = vec4(vCol, 1.0 - d * 0.35);
    }
  `;

  function compile(type, src) {
    const shader = gl.createShader(type);
    gl.shaderSource(shader, src);
    gl.compileShader(shader);
    return shader;
  }

  const program = gl.createProgram();
  gl.attachShader(program, compile(gl.VERTEX_SHADER, vs));
  gl.attachShader(program, compile(gl.FRAGMENT_SHADER, fs));
  gl.linkProgram(program);
  gl.useProgram(program);

  const posLoc = gl.getAttribLocation(program, "aPos");
  const colLoc = gl.getAttribLocation(program, "aCol");
  const mvpLoc = gl.getUniformLocation(program, "uMVP");
  const posBuf = gl.createBuffer();
  const colBuf = gl.createBuffer();

  let nodes = [];
  let yaw = 0.6;
  let pitch = 0.35;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;

  function resize() {
    const rect = canvas.parentElement.getBoundingClientRect();
    canvas.width = Math.max(300, Math.floor(rect.width * devicePixelRatio));
    canvas.height = Math.max(240, Math.floor(rect.height * devicePixelRatio));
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

  async function loadNodes() {
    try {
      const status = await fetch("/api/status").then((r) => r.json());
      const memory = await fetch("/api/memory").then((r) => r.json());
      const counts = status.counts || {};
      nodes = [
        { label: "agent", x: 0, y: 0.15, z: 0, c: [0.24, 1, 0.6] },
        { label: `tools ${counts.tools || 0}`, x: 0.7, y: 0.2, z: 0.1, c: [0.49, 0.9, 1] },
        { label: `memory ${counts.facts || 0}`, x: -0.65, y: 0.1, z: 0.2, c: [1, 0.85, 0.4] },
        { label: `tasks ${counts.tasks || 0}`, x: 0.2, y: -0.45, z: 0.4, c: [1, 0.45, 0.5] },
        { label: `files ${counts.files || 0}`, x: -0.25, y: 0.5, z: -0.35, c: [0.7, 0.8, 1] },
      ];
      (memory.facts || []).slice(0, 8).forEach((fact, index) => {
        const a = index * 0.7;
        nodes.push({
          label: fact.key,
          x: Math.cos(a) * 0.95,
          y: Math.sin(a * 0.6) * 0.4,
          z: Math.sin(a) * 0.95,
          c: [0.35, 1, 0.72],
        });
      });
      hud.textContent = `Live graph · ${nodes.length} nodes · drag to orbit`;
    } catch (error) {
      hud.textContent = `Signal feed unavailable: ${error.message}`;
    }
  }

  function draw() {
    gl.clearColor(0.02, 0.03, 0.04, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    const positions = [];
    const colors = [];
    const wire = [
      [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1],
    ];
    const edges = [[0, 2], [0, 3], [0, 4], [0, 5], [1, 2], [1, 3], [1, 4], [1, 5], [2, 4], [2, 5], [3, 4], [3, 5]];
    edges.forEach(([a, b]) => {
      positions.push(...wire[a], ...wire[b]);
      colors.push(0.15, 0.55, 0.4, 0.15, 0.55, 0.4);
    });
    const lineCount = positions.length / 3;
    nodes.forEach((node) => {
      positions.push(node.x, node.y, node.z);
      colors.push(node.c[0], node.c[1], node.c[2]);
    });
    gl.bindBuffer(gl.ARRAY_BUFFER, posBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(positions), gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(posLoc, 3, gl.FLOAT, false, 0, 0);
    gl.enableVertexAttribArray(posLoc);
    gl.bindBuffer(gl.ARRAY_BUFFER, colBuf);
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array(colors), gl.DYNAMIC_DRAW);
    gl.vertexAttribPointer(colLoc, 3, gl.FLOAT, false, 0, 0);
    gl.enableVertexAttribArray(colLoc);
    const aspect = canvas.width / Math.max(canvas.height, 1);
    const mvp = mul(perspective(0.9, aspect, 0.1, 20), rotation());
    mvp[14] -= 2.8;
    gl.uniformMatrix4fv(mvpLoc, false, mvp);
    gl.drawArrays(gl.LINES, 0, lineCount);
    gl.drawArrays(gl.POINTS, lineCount, nodes.length);
    yaw += 0.002;
    requestAnimationFrame(draw);
  }

  canvas.addEventListener("pointerdown", (event) => {
    dragging = true;
    lastX = event.clientX;
    lastY = event.clientY;
  });
  window.addEventListener("pointerup", () => {
    dragging = false;
  });
  window.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    yaw += (event.clientX - lastX) * 0.01;
    pitch += (event.clientY - lastY) * 0.01;
    lastX = event.clientX;
    lastY = event.clientY;
  });

  window.KryptonSignal = { resize, reload: loadNodes };
  resize();
  loadNodes();
  draw();
})();
