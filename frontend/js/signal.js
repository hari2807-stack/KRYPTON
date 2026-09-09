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
  let sceneState = null;

  function hexToRgb(hex) {
    let c = hex.replace("#", "");
    if (c.length === 3) c = c.split("").map((x) => x + x).join("");
    const num = parseInt(c, 16);
    return [(num >> 16) / 255, ((num >> 8) & 255) / 255, (num & 255) / 255];
  }

  function pushBox(tri, x0, y0, z0, x1, y1, z1) {
    const p = [
      [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
      [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
    ];
    const faces = [
      [0, 1, 2, 0, 2, 3],
      [5, 4, 7, 5, 7, 6],
      [4, 0, 3, 4, 3, 7],
      [1, 5, 6, 1, 6, 2],
      [3, 2, 6, 3, 6, 7],
      [4, 5, 1, 4, 1, 0],
    ];
    faces.forEach((face) => face.forEach((idx) => tri.push(...p[idx])));
  }

  function pushTri(tri, ax, ay, az, bx, by, bz, cx, cy, cz) {
    tri.push(ax, ay, az, bx, by, bz, cx, cy, cz);
  }

  function pushSphere(tri, r, ox = 0, oy = 0, oz = 0, stacks = 6, slices = 8) {
    for (let i = 0; i < stacks; i += 1) {
      const phi1 = (i / stacks) * Math.PI - Math.PI / 2;
      const phi2 = ((i + 1) / stacks) * Math.PI - Math.PI / 2;
      const y1 = Math.sin(phi1) * r + oy;
      const y2 = Math.sin(phi2) * r + oy;
      const r1 = Math.cos(phi1) * r;
      const r2 = Math.cos(phi2) * r;
      for (let j = 0; j < slices; j += 1) {
        const a1 = (j / slices) * Math.PI * 2;
        const a2 = ((j + 1) / slices) * Math.PI * 2;
        const x11 = Math.cos(a1) * r1 + ox;
        const z11 = Math.sin(a1) * r1 + oz;
        const x12 = Math.cos(a2) * r1 + ox;
        const z12 = Math.sin(a2) * r1 + oz;
        const x21 = Math.cos(a1) * r2 + ox;
        const z21 = Math.sin(a1) * r2 + oz;
        const x22 = Math.cos(a2) * r2 + ox;
        const z22 = Math.sin(a2) * r2 + oz;
        pushTri(tri, x11, y1, z11, x21, y2, z21, x22, y2, z22);
        pushTri(tri, x11, y1, z11, x22, y2, z22, x12, y1, z12);
      }
    }
  }

  function pushBoxEdges(lines, x0, y0, z0, x1, y1, z1) {
    const p = [
      [x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0],
      [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1],
    ];
    [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]].forEach(([a, b]) => {
      lines.push(...p[a], ...p[b]);
    });
  }

  function transformPoints(points, obj, spin = 0) {
    const pos = obj.position || [0, 0, 0];
    const rot = obj.rotation || [0, 0, 0];
    const scl = obj.scale || [1, 1, 1];
    const rx = (rot[0] || 0) * Math.PI / 180;
    const ry = ((rot[1] || 0) + spin) * Math.PI / 180;
    const rz = (rot[2] || 0) * Math.PI / 180;
    const cx = Math.cos(rx), sx = Math.sin(rx);
    const cy = Math.cos(ry), sy = Math.sin(ry);
    const cz = Math.cos(rz), sz = Math.sin(rz);
    const out = [];
    for (let i = 0; i < points.length; i += 3) {
      let x = points[i] * (scl[0] || 1);
      let y = points[i + 1] * (scl[1] || 1);
      let z = points[i + 2] * (scl[2] || 1);
      let y1 = y * cx - z * sx; let z1 = y * sx + z * cx; y = y1; z = z1;
      let x2 = x * cy + z * sy; let z2 = -x * sy + z * cy; x = x2; z = z2;
      let x3 = x * cz - y * sz; let y3 = x * sz + y * cz; x = x3; y = y3;
      out.push(x + pos[0], y + pos[1], z + pos[2]);
    }
    return out;
  }

  function pushCylinder(tri, r, y0, y1, ox = 0, oz = 0, slices = 10) {
    for (let j = 0; j < slices; j += 1) {
      const a1 = (j / slices) * Math.PI * 2;
      const a2 = ((j + 1) / slices) * Math.PI * 2;
      const x1 = Math.cos(a1) * r + ox;
      const z1 = Math.sin(a1) * r + oz;
      const x2 = Math.cos(a2) * r + ox;
      const z2 = Math.sin(a2) * r + oz;
      pushTri(tri, x1, y0, z1, x2, y0, z2, x2, y1, z2);
      pushTri(tri, x1, y0, z1, x2, y1, z2, x1, y1, z1);
    }
  }

  function pushCylinderX(tri, r, x0, x1, oy = 0, oz = 0, slices = 12) {
    for (let j = 0; j < slices; j += 1) {
      const a1 = (j / slices) * Math.PI * 2;
      const a2 = ((j + 1) / slices) * Math.PI * 2;
      const y1 = Math.cos(a1) * r + oy;
      const z1 = Math.sin(a1) * r + oz;
      const y2 = Math.cos(a2) * r + oy;
      const z2 = Math.sin(a2) * r + oz;
      pushTri(tri, x0, y1, z1, x1, y1, z1, x1, y2, z2);
      pushTri(tri, x0, y1, z1, x1, y2, z2, x0, y2, z2);
    }
  }

  function pushCylinderZ(tri, r, z0, z1, ox = 0, oy = 0, slices = 12) {
    for (let j = 0; j < slices; j += 1) {
      const a1 = (j / slices) * Math.PI * 2;
      const a2 = ((j + 1) / slices) * Math.PI * 2;
      const x1 = Math.cos(a1) * r + ox;
      const y1 = Math.sin(a1) * r + oy;
      const x2 = Math.cos(a2) * r + ox;
      const y2 = Math.sin(a2) * r + oy;
      pushTri(tri, x1, y1, z0, x2, y2, z0, x2, y2, z1);
      pushTri(tri, x1, y1, z0, x2, y2, z1, x1, y1, z1);
    }
  }

  function pushConeY(tri, r, y0, y1, ox = 0, oz = 0, slices = 12) {
    for (let j = 0; j < slices; j += 1) {
      const a1 = (j / slices) * Math.PI * 2;
      const a2 = ((j + 1) / slices) * Math.PI * 2;
      pushTri(
        tri,
        ox + Math.cos(a1) * r, y0, oz + Math.sin(a1) * r,
        ox + Math.cos(a2) * r, y0, oz + Math.sin(a2) * r,
        ox, y1, oz,
      );
    }
  }

  function getProceduralModelGeometry(type, scale = 1.0, color = [0.37, 0.95, 0.66], options = {}) {
    const s = 1.08 * scale;
    const lines = [];
    const triangles = [];
    const t = type.toLowerCase();
    const padded = ` ${t.replace(/[_-]+/g, " ")} `;
    function typeHas(...words) {
      return words.some((word) => padded.includes(` ${String(word).toLowerCase()} `));
    }
    const parts = options.parts || {};
    function partOn(name, fallback = true) {
      if (options.isolate && options.isolate !== name) return false;
      const slot = parts[name];
      if (!slot) return fallback;
      if (typeof slot === "object") return slot.visible !== false;
      return slot !== false;
    }
    function partScale(name) {
      const slot = parts[name];
      if (slot && typeof slot === "object") return Number(slot.scale || 1);
      return 1;
    }

    if (typeHas("train", "locomotive")) {
      const isolate = options.isolate;
      const enginePart = parts.engine || {};
      const engineScale = Number(enginePart.scale || 1);
      const futuristic = (enginePart.style || parts.style) === "futuristic";
      const showCabin = (!isolate || isolate === "cabin") && (parts.cabin ? parts.cabin.visible !== false : true);
      const showEngine = (!isolate || isolate === "engine") && (enginePart.visible !== false);
      const showWheels = (!isolate || isolate === "wheels") && (parts.wheels ? parts.wheels.visible !== false : true);
      const showFrontWheels = showWheels && (parts.front_wheels ? parts.front_wheels.visible !== false : true);
      const boilerY = s * 0.1;
      if (showCabin && isolate !== "engine") {
        pushBox(triangles, -s * 0.68, -s * 0.16, -s * 0.3, s * 0.08, s * 0.58, s * 0.3);
        pushBoxEdges(lines, -s * 0.68, -s * 0.16, -s * 0.3, s * 0.08, s * 0.58, s * 0.3);
        pushBox(triangles, -s * 0.72, s * 0.52, -s * 0.34, s * 0.12, s * 0.66, s * 0.34);
        pushBox(triangles, -s * 0.42, s * 0.2, s * 0.3, -s * 0.12, s * 0.44, s * 0.34);
        [[-0.52, 0.08], [-0.32, 0.28], [-0.12, 0.08]].forEach(([x0, x1]) => {
          pushBox(triangles, x0 * s, s * 0.18, s * 0.3, x1 * s, s * 0.42, s * 0.33);
        });
        pushBox(triangles, -s * 0.55, -s * 0.02, s * 0.3, -s * 0.38, s * 0.14, s * 0.33);
      }
      if (showEngine) {
        const es = s * engineScale;
        const nose = futuristic ? s * 1.35 : s * 1.18;
        pushCylinderX(triangles, es * 0.26, s * 0.04, nose, boilerY, 0, 14);
        pushSphere(triangles, es * 0.26, nose, boilerY, 0, 7, 9);
        pushCylinder(triangles, es * 0.07, boilerY + es * 0.22, boilerY + es * 0.62, s * 0.72, 0, 10);
        pushSphere(triangles, es * 0.1, s * 0.38, boilerY + es * 0.28, 0, 6, 8);
        pushTri(triangles, nose, -es * 0.08, -es * 0.16, nose + es * 0.28, -es * 0.28, 0, nose, -es * 0.08, es * 0.16);
        if (futuristic) {
          pushBox(triangles, s * 0.2, boilerY + es * 0.18, -es * 0.08, s * 0.7, boilerY + es * 0.32, es * 0.08);
        }
      }
      const carriages = Number(parts.carriages || 1);
      if (isolate !== "engine") {
        for (let c = 1; c < carriages; c += 1) {
          const ox = -s * (1.05 * c + 0.85);
          pushBox(triangles, ox - s * 0.48, -s * 0.16, -s * 0.28, ox + s * 0.48, s * 0.32, s * 0.28);
          pushBoxEdges(lines, ox - s * 0.48, -s * 0.16, -s * 0.28, ox + s * 0.48, s * 0.32, s * 0.28);
        }
      }
      if (showWheels) {
        const wr = s * 0.17;
        const wy = -s * 0.32;
        const xs = showFrontWheels ? [-0.42, 0.02, 0.58, 0.98] : [-0.42, 0.02];
        xs.forEach((wx) => {
          [-s * 0.34, s * 0.34].forEach((wz) => {
            pushCylinderZ(triangles, wr, wz - s * 0.05, wz + s * 0.05, wx * s, wy, 12);
          });
        });
      }
    } else if (typeHas("car", "vehicle")) {
      const sport = typeHas("sports", "supercar") || /\bsport/.test(t);
      if (partOn("body")) {
        const top = sport ? s * 0.06 : s * 0.12;
        pushBox(triangles, -s * 0.95, -s * 0.16, -s * 0.42, s * 0.95, top, s * 0.42);
        pushBoxEdges(lines, -s * 0.95, -s * 0.16, -s * 0.42, s * 0.95, top, s * 0.42);
        pushBox(triangles, s * 0.55, -s * 0.12, -s * 0.36, s * 0.98, s * 0.02, s * 0.36);
        pushBox(triangles, s * 0.78, -s * 0.08, -s * 0.28, s * 1.02, s * 0.0, -s * 0.12);
        pushBox(triangles, s * 0.78, -s * 0.08, s * 0.12, s * 1.02, s * 0.0, s * 0.28);
        pushBox(triangles, -s * 0.98, -s * 0.04, -s * 0.22, -s * 0.88, s * 0.04, -s * 0.12);
        pushBox(triangles, -s * 0.98, -s * 0.04, s * 0.12, -s * 0.88, s * 0.04, s * 0.22);
      }
      if (partOn("roof") || partOn("windows")) {
        const rs = s * partScale("roof");
        const roofH = sport ? rs * 0.2 : rs * 0.34;
        pushBox(triangles, -s * 0.38, s * 0.08, -s * 0.32, s * 0.28, s * 0.08 + roofH, s * 0.32);
        pushBoxEdges(lines, -s * 0.38, s * 0.08, -s * 0.32, s * 0.28, s * 0.08 + roofH, s * 0.32);
        pushTri(triangles, s * 0.28, s * 0.08, -s * 0.32, s * 0.62, s * 0.08, -s * 0.28, s * 0.28, s * 0.08 + roofH, -s * 0.28);
        pushTri(triangles, s * 0.28, s * 0.08, s * 0.32, s * 0.28, s * 0.08 + roofH, s * 0.28, s * 0.62, s * 0.08, s * 0.28);
        pushBox(triangles, -s * 0.28, s * 0.16, s * 0.32, s * 0.18, s * 0.08 + roofH * 0.78, s * 0.35);
        pushBox(triangles, -s * 0.28, s * 0.16, -s * 0.35, s * 0.18, s * 0.08 + roofH * 0.78, -s * 0.32);
      }
      if (partOn("engine")) {
        pushBox(triangles, s * 0.58, -s * 0.14, -s * 0.18, s * 0.9, s * 0.04, s * 0.18);
      }
      if (partOn("wheels")) {
        const wr = s * 0.16;
        const wy = -s * 0.28;
        [-0.58, 0.58].forEach((wx) => {
          [-s * 0.44, s * 0.44].forEach((wz) => {
            pushCylinderZ(triangles, wr, wz - s * 0.05, wz + s * 0.05, wx * s, wy, 12);
          });
        });
      }
    } else if (typeHas("robot", "avatar")) {
      if (partOn("head")) {
        pushBox(triangles, -s * 0.2, s * 0.4, -s * 0.2, s * 0.2, s * 0.7, s * 0.2);
        pushBoxEdges(lines, -s * 0.2, s * 0.4, -s * 0.2, s * 0.2, s * 0.7, s * 0.2);
      }
      if (partOn("torso")) {
        pushBox(triangles, -s * 0.35, -s * 0.2, -s * 0.25, s * 0.35, s * 0.35, s * 0.25);
        pushBoxEdges(lines, -s * 0.35, -s * 0.2, -s * 0.25, s * 0.35, s * 0.35, s * 0.25);
      }
      if (partOn("arms")) {
        const _armScale = s * partScale("arms");
        pushBox(triangles, -s * 0.55, -s * 0.15, -s * 0.08, -s * 0.38, s * 0.3 * _armScale, s * 0.08);
        pushBox(triangles, s * 0.38, -s * 0.15, -s * 0.08, s * 0.55, s * 0.3, s * 0.08);
      }
      if (partOn("legs")) {
        pushBox(triangles, -s * 0.28, -s * 0.7, -s * 0.1, -s * 0.12, -s * 0.2, s * 0.1);
        pushBox(triangles, s * 0.12, -s * 0.7, -s * 0.1, s * 0.28, -s * 0.2, s * 0.1);
      }
      lines.push(0, s * 0.7, 0, 0, s * 0.9, 0);
    } else if (typeHas("phone", "smartphone", "mobile", "cellphone")) {
      const w = s * 0.26;
      const h = s * 0.56;
      const d = s * 0.032;
      if (partOn("body") || partOn("bezel")) {
        pushBox(triangles, -w * 0.82, -h * 0.92, -d, w * 0.82, h * 0.92, d);
        pushBoxEdges(lines, -w, -h, -d, w, h, d);
        pushCylinderZ(triangles, d * 1.35, -d, d, -w * 0.78, h * 0.82, 12);
        pushCylinderZ(triangles, d * 1.35, -d, d, w * 0.78, h * 0.82, 12);
        pushCylinderZ(triangles, d * 1.35, -d, d, -w * 0.78, -h * 0.82, 12);
        pushCylinderZ(triangles, d * 1.35, -d, d, w * 0.78, -h * 0.82, 12);
        pushBox(triangles, -w, -h * 0.78, -d, -w * 0.82, h * 0.78, d);
        pushBox(triangles, w * 0.82, -h * 0.78, -d, w, h * 0.78, d);
        pushBox(triangles, -w * 0.78, h * 0.82, -d, w * 0.78, h, d);
        pushBox(triangles, -w * 0.78, -h, -d, w * 0.78, -h * 0.82, d);
      }
      if (partOn("port")) {
        pushBox(triangles, -w * 0.9, -h, -d * 0.7, w * 0.9, -h - s * 0.016, d * 0.7);
        pushBox(triangles, -s * 0.05, -h - s * 0.01, -s * 0.01, s * 0.05, -h, s * 0.01);
      }
      if (partOn("buttons")) {
        pushBox(triangles, w, s * 0.08, -s * 0.012, w + s * 0.016, s * 0.28, s * 0.012);
        pushBox(triangles, w, -s * 0.06, -s * 0.01, w + s * 0.012, s * 0.04, s * 0.01);
        pushBox(triangles, -w - s * 0.014, s * 0.12, -s * 0.01, -w, s * 0.26, s * 0.01);
      }
      if (partOn("screen")) {
        const ss = s * partScale("screen");
        pushBox(triangles, -w * 0.86, -h * 0.82, d, w * 0.86, h * 0.78, d + ss * 0.014);
        pushBox(triangles, -s * 0.08, h * 0.8, d, s * 0.08, h * 0.86, d + s * 0.008);
        pushCylinderZ(triangles, s * 0.022, d + s * 0.006, d + s * 0.016, 0, h * 0.62, 10);
      }
      if (partOn("camera")) {
        pushBox(triangles, w * 0.04, h * 0.32, -d - s * 0.028, w * 0.86, h * 0.82, -d);
        pushCylinderZ(triangles, s * 0.055, -d - s * 0.042, -d - s * 0.006, w * 0.28, h * 0.66, 10);
        pushCylinderZ(triangles, s * 0.048, -d - s * 0.04, -d - s * 0.006, w * 0.52, h * 0.5, 10);
        pushCylinderZ(triangles, s * 0.038, -d - s * 0.036, -d - s * 0.006, w * 0.72, h * 0.66, 8);
        pushCylinderZ(triangles, s * 0.028, -d - s * 0.03, -d - s * 0.006, w * 0.72, h * 0.5, 8);
        pushSphere(triangles, s * 0.014, w * 0.52, h * 0.7, -d - s * 0.016, 4, 6);
      }
    } else if (typeHas("headphone", "headphones", "headset", "earphone", "earbuds")) {
      if (partOn("band")) {
        pushCylinder(triangles, s * 0.035, s * 0.22, s * 0.58, 0, 0, 12);
        pushCylinderX(triangles, s * 0.035, -s * 0.42, s * 0.42, s * 0.58, 0, 12);
      }
      if (partOn("hinge")) {
        pushSphere(triangles, s * 0.06, -s * 0.42, s * 0.22, 0, 6, 8);
        pushSphere(triangles, s * 0.06, s * 0.42, s * 0.22, 0, 6, 8);
      }
      if (partOn("left_cup") || partOn("right_cup")) {
        if (partOn("left_cup")) {
          pushCylinderZ(triangles, s * 0.18, -s * 0.08, s * 0.08, -s * 0.48, -s * 0.02, 14);
        }
        if (partOn("right_cup")) {
          pushCylinderZ(triangles, s * 0.18, -s * 0.08, s * 0.08, s * 0.48, -s * 0.02, 14);
        }
      }
      if (partOn("cushions")) {
        pushCylinderZ(triangles, s * 0.22, s * 0.08, s * 0.14, -s * 0.48, -s * 0.02, 12);
        pushCylinderZ(triangles, s * 0.22, s * 0.08, s * 0.14, s * 0.48, -s * 0.02, 12);
      }
      pushBoxEdges(lines, -s * 0.7, -s * 0.28, -s * 0.16, s * 0.7, s * 0.62, s * 0.16);
    } else if (typeHas("chair", "seat")) {
      if (partOn("seat")) {
        pushBox(triangles, -s * 0.4, s * 0.05, -s * 0.4, s * 0.4, s * 0.12, s * 0.4);
        pushBoxEdges(lines, -s * 0.4, s * 0.05, -s * 0.4, s * 0.4, s * 0.12, s * 0.4);
      }
      if (partOn("back")) {
        const bs = s * partScale("back");
        pushBox(triangles, -s * 0.4, s * 0.12, -s * 0.4, s * 0.4, s * 0.12 + bs * 0.7, -s * 0.3);
      }
      if (partOn("legs")) {
        [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(([lx, lz]) => {
          pushBox(triangles, lx * s * 0.32, -s * 0.5, lz * s * 0.32, lx * s * 0.32 + s * 0.08, s * 0.05, lz * s * 0.32 + s * 0.08);
        });
      }
    } else if (typeHas("dinosaur", "dino", "trex")) {
      if (partOn("body")) {
        pushBox(triangles, -s * 0.55, -s * 0.05, -s * 0.22, s * 0.35, s * 0.28, s * 0.22);
        pushBoxEdges(lines, -s * 0.55, -s * 0.05, -s * 0.22, s * 0.35, s * 0.28, s * 0.22);
      }
      if (partOn("head")) {
        const hs = s * partScale("head");
        pushBox(triangles, s * 0.28, s * 0.15, -hs * 0.16, s * 0.7, s * 0.42, hs * 0.16);
      }
      if (partOn("tail")) {
        const ts = s * partScale("tail");
        pushBox(triangles, -s * 1.05, s * 0.0, -ts * 0.08, -s * 0.5, s * 0.18, ts * 0.08);
      }
      if (partOn("legs")) {
        pushBox(triangles, -s * 0.35, -s * 0.55, -s * 0.18, -s * 0.12, -s * 0.05, s * 0.0);
        pushBox(triangles, s * 0.0, -s * 0.55, -s * 0.18, s * 0.22, -s * 0.05, s * 0.0);
      }
    } else if (typeHas("spaceship", "starship", "spacecraft")) {
      if (partOn("body")) {
        pushBox(triangles, -s * 0.7, -s * 0.16, -s * 0.22, s * 0.7, s * 0.16, s * 0.22);
        pushBoxEdges(lines, -s * 0.7, -s * 0.16, -s * 0.22, s * 0.7, s * 0.16, s * 0.22);
      }
      if (partOn("cockpit")) {
        pushBox(triangles, s * 0.35, s * 0.04, -s * 0.14, s * 0.62, s * 0.28, s * 0.14);
      }
      if (partOn("wings")) {
        const ws = s * partScale("wings");
        pushBox(triangles, -s * 0.2, -s * 0.04, -ws * 0.85, s * 0.25, s * 0.04, ws * 0.85);
      }
      if (partOn("engine")) {
        pushBox(triangles, -s * 0.85, -s * 0.12, -s * 0.12, -s * 0.68, s * 0.12, s * 0.12);
      }
    } else if (typeHas("machine", "gadget", "contraption")) {
      if (partOn("body")) {
        pushBox(triangles, -s * 0.45, -s * 0.25, -s * 0.35, s * 0.45, s * 0.35, s * 0.35);
        pushBoxEdges(lines, -s * 0.45, -s * 0.25, -s * 0.35, s * 0.45, s * 0.35, s * 0.35);
      }
      if (partOn("engine")) {
        pushBox(triangles, -s * 0.2, s * 0.35, -s * 0.2, s * 0.2, s * 0.65, s * 0.2);
      }
      if (partOn("arms")) {
        pushBox(triangles, -s * 0.75, -s * 0.05, -s * 0.08, -s * 0.45, s * 0.22, s * 0.08);
        pushBox(triangles, s * 0.45, -s * 0.05, -s * 0.08, s * 0.75, s * 0.22, s * 0.08);
      }
    } else if (typeHas("sphere", "orb", "planet", "earth", "globe", "saturn", "world")) {
      pushSphere(triangles, s);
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
    } else if (typeHas("pyramid")) {
      const top = [0, s * 0.8, 0];
      const b0 = [-s * 0.6, -s * 0.4, -s * 0.6];
      const b1 = [s * 0.6, -s * 0.4, -s * 0.6];
      const b2 = [s * 0.6, -s * 0.4, s * 0.6];
      const b3 = [-s * 0.6, -s * 0.4, s * 0.6];
      lines.push(...b0, ...b1, ...b1, ...b2, ...b2, ...b3, ...b3, ...b0);
      lines.push(...top, ...b0, ...top, ...b1, ...top, ...b2, ...top, ...b3);
      pushTri(triangles, ...top, ...b0, ...b1);
      pushTri(triangles, ...top, ...b1, ...b2);
      pushTri(triangles, ...top, ...b2, ...b3);
      pushTri(triangles, ...top, ...b3, ...b0);
      pushTri(triangles, ...b0, ...b1, ...b2);
      pushTri(triangles, ...b0, ...b2, ...b3);
    } else if (typeHas("cylinder")) {
      for (let j = 0; j < 8; j++) {
        const a1 = (j * Math.PI) / 4;
        const a2 = ((j + 1) * Math.PI) / 4;
        const x1 = Math.cos(a1) * s * 0.5, z1 = Math.sin(a1) * s * 0.5;
        const x2 = Math.cos(a2) * s * 0.5, z2 = Math.sin(a2) * s * 0.5;
        lines.push(x1, s * 0.6, z1, x2, s * 0.6, z2);
        lines.push(x1, -s * 0.6, z1, x2, -s * 0.6, z2);
        lines.push(x1, s * 0.6, z1, x1, -s * 0.6, z1);
        pushTri(triangles, x1, s * 0.6, z1, x2, s * 0.6, z2, x2, -s * 0.6, z2);
        pushTri(triangles, x1, s * 0.6, z1, x2, -s * 0.6, z2, x1, -s * 0.6, z1);
      }
    } else if (typeHas("building", "tower")) {
      pushBox(triangles, -s * 0.4, -s * 0.6, -s * 0.4, s * 0.4, s * 0.9, s * 0.4);
      pushBoxEdges(lines, -s * 0.4, -s * 0.6, -s * 0.4, s * 0.4, s * 0.9, s * 0.4);
      lines.push(0, s * 0.9, 0, 0, s * 1.2, 0);
    } else if (typeHas("tree")) {
      pushBox(triangles, -s * 0.08, -s * 0.6, -s * 0.08, s * 0.08, 0, s * 0.08);
      pushBox(triangles, -s * 0.35, -s * 0.05, -s * 0.35, s * 0.35, s * 0.55, s * 0.35);
      lines.push(0, -s * 0.6, 0, 0, 0, 0);
      for (let layer = 0; layer < 3; layer++) {
        const ly = -0.1 + layer * 0.35;
        const lw = s * (0.6 - layer * 0.15);
        for (let j = 0; j < 6; j++) {
          const a1 = (j * Math.PI) / 3;
          const a2 = ((j + 1) * Math.PI) / 3;
          lines.push(Math.cos(a1) * lw, ly * s, Math.sin(a1) * lw, Math.cos(a2) * lw, ly * s, Math.sin(a2) * lw);
        }
      }
    } else if (typeHas("dna", "helix")) {
      for (let i = 0; i < 28; i++) {
        const a1 = i * 0.45;
        const a2 = (i + 1) * 0.45;
        const y1 = (i / 28 - 0.5) * s * 2.4;
        const y2 = ((i + 1) / 28 - 0.5) * s * 2.4;
        const r = s * 0.35;
        lines.push(Math.cos(a1) * r, y1, Math.sin(a1) * r, Math.cos(a2) * r, y2, Math.sin(a2) * r);
        lines.push(Math.cos(a1 + Math.PI) * r, y1, Math.sin(a1 + Math.PI) * r, Math.cos(a2 + Math.PI) * r, y2, Math.sin(a2 + Math.PI) * r);
        if (i % 2 === 0) {
          lines.push(Math.cos(a1) * r, y1, Math.sin(a1) * r, Math.cos(a1 + Math.PI) * r, y1, Math.sin(a1 + Math.PI) * r);
          pushBox(triangles, Math.cos(a1) * r - s * 0.04, y1 - s * 0.03, Math.sin(a1) * r - s * 0.04, Math.cos(a1) * r + s * 0.04, y1 + s * 0.03, Math.sin(a1) * r + s * 0.04);
        }
      }
    } else if (typeHas("solar", "solarsystem")) {
      pushSphere(triangles, s * 0.18);
      for (let j = 0; j < 10; j++) {
        const a1 = (j * Math.PI) / 5;
        const a2 = ((j + 1) * Math.PI) / 5;
        lines.push(Math.cos(a1) * s * 0.18, 0, Math.sin(a1) * s * 0.18, Math.cos(a2) * s * 0.18, 0, Math.sin(a2) * s * 0.18);
      }
      [0.4, 0.62, 0.85, 1.08, 1.32].forEach((ring, idx) => {
        for (let j = 0; j < 18; j++) {
          const a1 = (j * Math.PI) / 9;
          const a2 = ((j + 1) * Math.PI) / 9;
          lines.push(Math.cos(a1) * s * ring, 0, Math.sin(a1) * s * ring, Math.cos(a2) * s * ring, 0, Math.sin(a2) * s * ring);
        }
        const ang = idx * 0.9;
        pushSphere(triangles, s * 0.06, Math.cos(ang) * s * ring, 0, Math.sin(ang) * s * ring, 4, 6);
      });
    } else if (typeHas("galaxy", "particle", "particles")) {
      pushSphere(triangles, s * 0.12);
      for (let arm = 0; arm < 3; arm++) {
        for (let i = 0; i < 24; i++) {
          const u = i / 24;
          const a = u * 4.2 + arm * 2.1;
          const r = s * (0.15 + u * 1.1);
          const a2 = a + 0.18;
          const r2 = s * (0.15 + (u + 0.04) * 1.1);
          lines.push(Math.cos(a) * r, (u - 0.5) * s * 0.15, Math.sin(a) * r, Math.cos(a2) * r2, (u - 0.46) * s * 0.15, Math.sin(a2) * r2);
        }
      }
    } else if (typeHas("engine", "motor")) {
      for (let j = 0; j < 10; j++) {
        const a1 = (j * Math.PI) / 5;
        const a2 = ((j + 1) * Math.PI) / 5;
        const x1 = Math.cos(a1) * s * 0.45, z1 = Math.sin(a1) * s * 0.45;
        const x2 = Math.cos(a2) * s * 0.45, z2 = Math.sin(a2) * s * 0.45;
        lines.push(x1, s * 0.55, z1, x2, s * 0.55, z2);
        lines.push(x1, -s * 0.55, z1, x2, -s * 0.55, z2);
        lines.push(x1, s * 0.55, z1, x1, -s * 0.55, z1);
      }
      lines.push(-s * 0.7, s * 0.2, 0, s * 0.7, s * 0.2, 0);
      lines.push(-s * 0.7, -s * 0.2, 0, s * 0.7, -s * 0.2, 0);
      lines.push(s * 0.55, s * 0.35, 0, s * 0.95, s * 0.55, 0);
      pushBox(triangles, -s * 0.45, -s * 0.55, -s * 0.45, s * 0.45, s * 0.55, s * 0.45);
    } else if (typeHas("rocket", "missile")) {
      if (partOn("body")) {
        pushCylinder(triangles, s * 0.2, -s * 0.72, s * 0.42, 0, 0, 16);
        pushCylinder(triangles, s * 0.22, -s * 0.08, s * 0.08, 0, 0, 12);
        pushBox(triangles, -s * 0.08, s * 0.08, s * 0.16, s * 0.08, s * 0.28, s * 0.22);
      }
      if (partOn("nose")) {
        pushConeY(triangles, s * 0.2, s * 0.42, s * 1.12, 0, 0, 14);
      }
      if (partOn("fins") || partOn("wings")) {
        const fs = s * partScale("wings") * partScale("fins");
        [[-1, 0], [1, 0], [0, -1], [0, 1]].forEach(([fx, fz]) => {
          const x0 = 0;
          const z0 = 0;
          const x1 = fx * fs * 0.58;
          const z1 = fz * fs * 0.58;
          pushBox(
            triangles,
            Math.min(x0, x1) - s * 0.02,
            -s * 0.72,
            Math.min(z0, z1) - s * 0.02,
            Math.max(x0, x1) + s * 0.02,
            -s * 0.22,
            Math.max(z0, z1) + s * 0.02,
          );
        });
      }
      if (partOn("engine") || partOn("nozzle") || partOn("exhaust")) {
        pushCylinder(triangles, s * 0.16, -s * 0.88, -s * 0.72);
        pushConeY(triangles, s * 0.22, -s * 0.88, -s * 1.08, 0, 0, 12);
        pushSphere(triangles, s * 0.08, 0, -s * 1.02, 0, 5, 7);
      }
    } else if (typeHas("house", "home", "cottage")) {
      if (partOn("walls")) {
        pushBox(triangles, -s * 0.7, -s * 0.45, -s * 0.55, s * 0.7, s * 0.25, s * 0.55);
        pushBoxEdges(lines, -s * 0.7, -s * 0.45, -s * 0.55, s * 0.7, s * 0.25, s * 0.55);
      }
      if (partOn("roof")) {
        const rs = s * partScale("roof");
        triangles.push(-s * 0.85, s * 0.25, -s * 0.65, s * 0.85, s * 0.25, -s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        triangles.push(s * 0.85, s * 0.25, -s * 0.65, s * 0.85, s * 0.25, s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        triangles.push(s * 0.85, s * 0.25, s * 0.65, -s * 0.85, s * 0.25, s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        triangles.push(-s * 0.85, s * 0.25, s * 0.65, -s * 0.85, s * 0.25, -s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        lines.push(-s * 0.85, s * 0.25, -s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        lines.push(s * 0.85, s * 0.25, -s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        lines.push(s * 0.85, s * 0.25, s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
        lines.push(-s * 0.85, s * 0.25, s * 0.65, 0, s * 0.25 + rs * 0.7, 0);
      }
      if (partOn("door")) {
        pushBox(triangles, -s * 0.12, -s * 0.45, s * 0.55, s * 0.12, s * 0.05, s * 0.62);
      }
    } else if (typeHas("motorcycle", "motorbike", "bike")) {
      if (partOn("body")) {
        pushBox(triangles, -s * 0.55, -s * 0.05, -s * 0.12, s * 0.45, s * 0.18, s * 0.12);
        pushBoxEdges(lines, -s * 0.55, -s * 0.05, -s * 0.12, s * 0.45, s * 0.18, s * 0.12);
      }
      if (partOn("engine")) {
        pushBox(triangles, -s * 0.1, -s * 0.22, -s * 0.1, s * 0.22, s * 0.05, s * 0.1);
      }
      if (partOn("handlebars")) {
        lines.push(s * 0.35, s * 0.18, -s * 0.22, s * 0.35, s * 0.18, s * 0.22);
        lines.push(s * 0.35, s * 0.18, 0, s * 0.48, s * 0.32, 0);
      }
      if (partOn("wheels")) {
        [-0.5, 0.45].forEach((wx) => {
          const wr = s * 0.2;
          for (let i = 0; i < 8; i++) {
            const a1 = (i * Math.PI) / 4;
            const a2 = ((i + 1) * Math.PI) / 4;
            lines.push(wx * s + Math.cos(a1) * wr, -s * 0.22 + Math.sin(a1) * wr, 0, wx * s + Math.cos(a2) * wr, -s * 0.22 + Math.sin(a2) * wr, 0);
          }
        });
      }
    } else if (typeHas("turbine", "jet")) {
      if (partOn("housing")) {
        pushBox(triangles, -s * 0.35, -s * 0.35, -s * 0.55, s * 0.35, s * 0.35, s * 0.55);
        pushBoxEdges(lines, -s * 0.35, -s * 0.35, -s * 0.55, s * 0.35, s * 0.35, s * 0.55);
      }
      if (partOn("blades")) {
        for (let i = 0; i < 6; i++) {
          const a = (i * Math.PI) / 3 + (options.wheelSpin || 0);
          lines.push(0, 0, -s * 0.2, Math.cos(a) * s * 0.55, Math.sin(a) * s * 0.55, s * 0.15);
        }
      }
      if (partOn("shaft") || partOn("engine")) {
        lines.push(0, 0, -s * 0.7, 0, 0, s * 0.7);
      }
    } else if (typeHas("moon", "luna")) {
      pushSphere(triangles, s * 0.7, 0, 0, 0, 8, 10);
      pushSphere(triangles, s * 0.12, s * 0.28, s * 0.22, s * 0.18, 4, 6);
      pushSphere(triangles, s * 0.08, -s * 0.3, s * 0.1, -s * 0.2, 4, 6);
    } else if (typeHas("brain", "mind")) {
      pushSphere(triangles, s * 0.55, 0, s * 0.08, 0, 7, 9);
      pushSphere(triangles, s * 0.42, -s * 0.12, -s * 0.05, s * 0.1, 6, 8);
      for (let i = 0; i < 8; i++) {
        const a = (i * Math.PI) / 4;
        lines.push(Math.cos(a) * s * 0.5, s * 0.2, Math.sin(a) * s * 0.5, Math.cos(a) * s * 0.35, -s * 0.15, Math.sin(a) * s * 0.35);
      }
    } else if (typeHas("pen", "pencil")) {
      pushBox(triangles, -s * 0.08, -s * 0.85, -s * 0.08, s * 0.08, s * 0.55, s * 0.08);
      pushBoxEdges(lines, -s * 0.08, -s * 0.85, -s * 0.08, s * 0.08, s * 0.55, s * 0.08);
      lines.push(0, s * 0.55, 0, 0, s * 0.95, 0);
      triangles.push(-s * 0.08, s * 0.55, 0, s * 0.08, s * 0.55, 0, 0, s * 0.95, 0);
      pushBox(triangles, -s * 0.1, -s * 0.95, -s * 0.1, s * 0.1, -s * 0.85, s * 0.1);
    } else if (typeHas("heart", "organ")) {
      pushSphere(triangles, s * 0.32, -s * 0.16, s * 0.12, 0, 8, 10);
      pushSphere(triangles, s * 0.32, s * 0.16, s * 0.12, 0, 8, 10);
      pushTri(triangles, -s * 0.42, 0, 0, s * 0.42, 0, 0, 0, -s * 0.7, 0);
      pushBox(triangles, -s * 0.08, -s * 0.05, -s * 0.08, s * 0.08, s * 0.55, s * 0.08);
    } else if (typeHas("molecule", "atom", "chemistry")) {
      pushSphere(triangles, s * 0.18);
      [[-0.55, 0.2, 0], [0.5, 0.28, 0.12], [0.1, -0.5, 0.2], [-0.2, 0.45, -0.35]].forEach((p) => {
        pushSphere(triangles, s * 0.1, p[0] * s, p[1] * s, p[2] * s, 5, 7);
        lines.push(0, 0, 0, p[0] * s, p[1] * s, p[2] * s);
      });
    } else if (typeHas("drone", "quadcopter", "uav")) {
      pushCylinder(triangles, s * 0.22, -s * 0.04, s * 0.1, 0, 0, 12);
      pushBox(triangles, -s * 0.2, -s * 0.02, -s * 0.14, s * 0.2, s * 0.12, s * 0.14);
      pushBoxEdges(lines, -s * 0.2, -s * 0.02, -s * 0.14, s * 0.2, s * 0.12, s * 0.14);
      pushSphere(triangles, s * 0.07, 0, s * 0.16, s * 0.1, 5, 7);
      pushSphere(triangles, s * 0.05, 0, -s * 0.08, s * 0.12, 5, 6);
      [[-1, -1], [1, -1], [-1, 1], [1, 1]].forEach(([sx, sz]) => {
        const ax = sx * s * 0.58;
        const az = sz * s * 0.58;
        pushCylinderX(triangles, s * 0.03, sx < 0 ? ax : 0, sx < 0 ? 0 : ax, s * 0.05, az * 0.15, 8);
        pushCylinderZ(triangles, s * 0.03, sz < 0 ? az : 0, sz < 0 ? 0 : az, ax * 0.15, s * 0.05, 8);
        pushCylinder(triangles, s * 0.06, s * 0.02, s * 0.12, ax, az, 8);
        pushCylinder(triangles, s * 0.24, s * 0.12, s * 0.14, ax, az, 12);
        const spin = options.wheelSpin || 0;
        for (let blade = 0; blade < 2; blade += 1) {
          const a = spin + blade * Math.PI;
          const dx = Math.cos(a) * s * 0.22;
          const dz = Math.sin(a) * s * 0.22;
          pushBox(triangles, ax - dx, s * 0.13, az - dz, ax + dx, s * 0.145, az + dz);
        }
        pushBox(triangles, ax - s * 0.02, -s * 0.16, az - s * 0.02, ax + s * 0.02, s * 0.02, az + s * 0.02);
      });
    } else if (typeHas("satellite")) {
      pushBox(triangles, -s * 0.22, -s * 0.18, -s * 0.18, s * 0.22, s * 0.18, s * 0.18);
      pushBoxEdges(lines, -s * 0.22, -s * 0.18, -s * 0.18, s * 0.22, s * 0.18, s * 0.18);
      pushBox(triangles, -s * 0.95, -s * 0.04, -s * 0.18, -s * 0.28, s * 0.04, s * 0.18);
      pushBox(triangles, s * 0.28, -s * 0.04, -s * 0.18, s * 0.95, s * 0.04, s * 0.18);
      lines.push(0, s * 0.18, 0, 0, s * 0.55, 0);
      pushSphere(triangles, s * 0.06, 0, s * 0.6, 0, 4, 6);
    } else if (typeHas("human", "person", "body", "man")) {
      pushSphere(triangles, s * 0.16, 0, s * 0.72, 0, 6, 8);
      pushBox(triangles, -s * 0.18, -s * 0.05, -s * 0.1, s * 0.18, s * 0.55, s * 0.1);
      pushBox(triangles, -s * 0.42, s * 0.18, -s * 0.06, -s * 0.18, s * 0.28, s * 0.06);
      pushBox(triangles, s * 0.18, s * 0.18, -s * 0.06, s * 0.42, s * 0.28, s * 0.06);
      pushBox(triangles, -s * 0.16, -s * 0.7, -s * 0.07, -s * 0.02, -s * 0.05, s * 0.07);
      pushBox(triangles, s * 0.02, -s * 0.7, -s * 0.07, s * 0.16, -s * 0.05, s * 0.07);
    } else {
      const h = Math.abs((t || "model").split("").reduce((acc, ch) => acc + ch.charCodeAt(0), 0)) % 5;
      if (h === 0) {
        pushSphere(triangles, s * 0.55, 0, 0, 0, 7, 9);
      } else if (h === 1) {
        pushBox(triangles, -s * 0.45, -s * 0.7, -s * 0.45, s * 0.45, s * 0.7, s * 0.45);
        pushBox(triangles, -s * 0.2, s * 0.7, -s * 0.2, s * 0.2, s * 1.05, s * 0.2);
      } else if (h === 2) {
        pushBox(triangles, -s * 0.7, -s * 0.15, -s * 0.25, s * 0.7, s * 0.15, s * 0.25);
        pushSphere(triangles, s * 0.22, 0, s * 0.35, 0, 5, 7);
      } else if (h === 3) {
        pushBox(triangles, -s * 0.3, -s * 0.5, -s * 0.3, s * 0.3, s * 0.5, s * 0.3);
        pushBox(triangles, -s * 0.7, -s * 0.08, -s * 0.08, s * 0.7, s * 0.08, s * 0.08);
      } else {
        pushBox(triangles, -s * 0.5, -s * 0.5, -s * 0.5, s * 0.5, s * 0.5, s * 0.5);
        pushBoxEdges(lines, -s * 0.5, -s * 0.5, -s * 0.5, s * 0.5, s * 0.5, s * 0.5);
      }
    }

    const lineCol = [];
    for (let i = 0; i < lines.length / 3; i++) {
      lineCol.push(color[0], color[1], color[2]);
    }
    const triCol = [];
    for (let i = 0; i < triangles.length / 3; i++) {
      triCol.push(color[0] * 0.72, color[1] * 0.78, color[2] * 0.85);
    }

    return { lines, lineCol, triangles, triCol };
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

  function applyScene(snapshot) {
    const keep = handLock && sceneState ? sceneState.objects : null;
    const selectedId = handLock && sceneState ? sceneState.selected_id : null;
    sceneState = snapshot && typeof snapshot === "object" ? snapshot : null;
    if (keep && sceneState && Array.isArray(sceneState.objects)) {
      sceneState.objects = sceneState.objects.map((obj) => {
        const local = keep.find((item) => item.id === obj.id);
        if (!local) return obj;
        return { ...obj, position: local.position, rotation: local.rotation, scale: local.scale };
      });
      if (selectedId) sceneState.selected_id = selectedId;
    }
    if (!handLock && sceneState && sceneState.camera) {
      if (typeof sceneState.camera.yaw === "number") yaw = sceneState.camera.yaw;
      if (typeof sceneState.camera.pitch === "number") pitch = sceneState.camera.pitch;
      if (typeof sceneState.camera.distance === "number") distance = sceneState.camera.distance;
      fitCameraToScene();
    }
    if (sceneState && sceneState.selected) {
      const sel = sceneState.selected;
      activeModel = {
        name: sel.kind || sel.name,
        category: sel.category || "model",
        scale: Array.isArray(sel.scale) ? Number(sel.scale[0]) || 1 : Number(sel.scale) || 1,
        color: hexToRgb(sel.color || "#5fe0a5"),
      };
    } else if (!sceneState || !Array.isArray(sceneState.objects) || !sceneState.objects.length) {
      activeModel = null;
    }
    updateHud();
  }
  let effectsEnabled = false;
  let particles = [];
  let nodes = [];
  let selected = 0;
  let yaw = 0.62;
  let pitch = 0.28;
  let distance = 2.4;
  let dragging = false;
  let lastX = 0;
  let lastY = 0;
  let lastMvp = new Float32Array(16);
  let pulse = 0;
  let activityLevel = 0.25;
  let panX = 0;
  let panY = 0.08;
  let panning = false;
  let downX = 0;
  let downY = 0;
  let handLock = false;
  let lastFitKey = "";
  const mobile = Math.min(window.innerWidth, window.innerHeight) < 720 || window.matchMedia("(pointer: coarse)").matches;
  function detectQuality() {
    const mem = Number(navigator.deviceMemory || (mobile ? 3 : 8));
    const cores = Number(navigator.hardwareConcurrency || 4);
    let gpu = "";
    try {
      if (gl) {
        const info = gl.getExtension("WEBGL_debug_renderer_info");
        if (info) gpu = String(gl.getParameter(info.UNMASKED_RENDERER_WEBGL) || "");
      }
    } catch (_err) {}
    const weakGpu = /mali-4|mali-t|adreno [1-4]\d\d([^0-9]|$)|powervr|swiftshader|llvmpipe|software/i.test(gpu);
    if (weakGpu || mem <= 2 || (mobile && mem <= 3 && cores <= 4)) return "LOW";
    if (mobile || mem <= 4 || cores <= 4) return "MEDIUM";
    return "HIGH";
  }
  const RENDER_QUALITY = detectQuality();
  const particleCount = 0;

  let program = null;
  let posLoc = 0;
  let colLoc = 0;
  let mvpLoc = null;
  let lightDirLoc = null;
  let ambientLoc = null;
  let timeLoc = null;
  let alphaLoc = null;
  let qualityLoc = null;
  let posBuf = null;
  let colBuf = null;

  if (gl) {
    const vs = `
      attribute vec3 aPos;
      attribute vec3 aCol;
      uniform mat4 uMVP;
      uniform vec3 uLightDir;
      uniform float uAmbient;
      varying vec3 vCol;
      varying vec3 vPos;
      void main() {
        gl_Position = uMVP * vec4(aPos, 1.0);
        vPos = aPos;
        vec3 n = length(aPos) > 0.0001 ? normalize(aPos) : vec3(0.0, 1.0, 0.0);
        float ndl = max(0.0, dot(n, normalize(uLightDir)));
        vCol = aCol * (uAmbient + (1.0 - uAmbient) * (0.45 + 0.55 * ndl));
      }
    `;
    const fs = `
      precision mediump float;
      varying vec3 vCol;
      varying vec3 vPos;
      uniform float uTime;
      uniform float uAlpha;
      uniform float uQuality;
      void main() {
        float scan = uQuality < 0.5 ? 1.0 : (0.86 + 0.14 * sin(vPos.y * 26.0 + uTime * 2.8));
        float band = uQuality < 0.5 ? 1.0 : (0.92 + 0.08 * sin(vPos.x * 18.0 + uTime));
        float rim = uQuality < 0.5 ? 0.0 : pow(1.0 - abs(normalize(vPos + vec3(0.001)).z) * 0.5, 1.8);
        float sweep = uQuality > 1.5 ? 0.16 * pow(max(0.0, 1.0 - abs(fract(vPos.y * 0.28 + uTime * 0.11) - 0.5) * 5.0), 2.0) : 0.0;
        float bloom = uQuality > 1.5 ? 0.14 : (uQuality > 0.5 ? 0.07 : 0.0);
        vec3 col = vCol * scan * band + vec3(0.28, 0.78, 1.0) * (rim * 0.28 + sweep) + vCol * bloom;
        gl_FragColor = vec4(col, uAlpha);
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
      lightDirLoc = gl.getUniformLocation(program, "uLightDir");
      ambientLoc = gl.getUniformLocation(program, "uAmbient");
      timeLoc = gl.getUniformLocation(program, "uTime");
      alphaLoc = gl.getUniformLocation(program, "uAlpha");
      qualityLoc = gl.getUniformLocation(program, "uQuality");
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
    m[12] = panX;
    m[13] = panY;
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
    if (!effectsEnabled) return;
    const count = RENDER_QUALITY === "LOW" ? 10 : 22;
    for (let i = 0; i < count; i += 1) {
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
    if (sceneState && (sceneState.objects || []).length) {
      const sel = sceneState.selected || sceneState.objects[sceneState.objects.length - 1];
      hud.textContent = `Hologram: ${(sel.name || "object").toUpperCase()} · ${sel.source || "procedural"} · drag to orbit`;
      return;
    }
    if (activeModel) {
      hud.textContent = `3D Object: ${activeModel.name.toUpperCase()} (scale ${activeModel.scale}) · ${mode} · drag to orbit / wheel to zoom`;
      return;
    }
    const node = nodes[selected];
    if (!node) {
      hud.textContent = `Signal space · ${mode} · drag to orbit`;
      return;
    }
    hud.textContent = `${node.label} · ${node.detail || "live"} · ${mode} · drag orbit · shift-drag pan · click a node`;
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

  function sceneLighting() {
    return (sceneState && sceneState.lighting) || {
      ambient: 0.28,
      key: 0.82,
      fill: 0.22,
      key_dir: [0.42, 0.85, 0.28],
    };
  }

  function lightColor(col, x, y, z, extraGlow, metallic) {
    const lighting = sceneLighting();
    const len = Math.hypot(x, y, z) || 1;
    const nx = x / len;
    const ny = y / len;
    const nz = z / len;
    const dir = lighting.key_dir || [0.42, 0.85, 0.28];
    const llen = Math.hypot(dir[0], dir[1], dir[2]) || 1;
    const ndl = Math.max(0, nx * dir[0] / llen + ny * dir[1] / llen + nz * dir[2] / llen);
    const ambient = Number(lighting.ambient ?? 0.28);
    const key = Number(lighting.key ?? 0.82);
    const fill = Number(lighting.fill ?? 0.22);
    const spec = metallic ? Math.pow(ndl, 6) * 0.45 : 0;
    const weight = ambient + key * ndl + fill * (1 - ndl) * 0.45 + spec + (extraGlow || 0) * 0.14;
    return [
      Math.min(1, col[0] * weight),
      Math.min(1, col[1] * weight),
      Math.min(1, col[2] * weight),
    ];
  }

  function sceneGeometry() {
    const linePos = [];
    const lineCol = [];
    if (effectsEnabled) {
      particles.forEach((p, i) => {
        const t = pulse * p.s * 40 + i;
        const x = p.x + Math.sin(t) * 0.03;
        const y = p.y + Math.cos(t * 0.7) * 0.02;
        const glow = 0.45 + activityLevel * 0.4;
        linePos.push(x, y, p.z, x + 0.04, y + 0.03, p.z);
        lineCol.push(0.35 + glow * 0.2, 0.7, 0.75, 0.35 + glow * 0.2, 0.7, 0.75);
      });
    }
    const triPos = [];
    const triCol = [];
    if (sceneState && (sceneState.objects || []).length) {
      const lighting = sceneLighting();
      const dir = lighting.key_dir || [0.42, 0.85, 0.28];
      const llen = Math.hypot(dir[0], dir[1], dir[2]) || 1;
      const lx = (dir[0] / llen) * 1.65;
      const ly = (dir[1] / llen) * 1.65;
      const lz = (dir[2] / llen) * 1.65;
      const grid = 2.6;
      const gy = -0.52;
      for (let g = -4; g <= 4; g += 1) {
        const t = g * 0.58;
        const fade = 0.06 + (1 - Math.abs(g) / 4) * 0.1;
        linePos.push(-grid, gy, t, grid, gy, t);
        lineCol.push(fade, fade * 1.6, fade * 2, fade, fade * 1.6, fade * 2);
        linePos.push(t, gy, -grid, t, gy, grid);
        lineCol.push(fade, fade * 1.6, fade * 2, fade, fade * 1.6, fade * 2);
      }
      if (effectsEnabled) {
      linePos.push(lx, ly, lz, 0, 0.2, 0);
      lineCol.push(1, 0.92, 0.62, 0.35, 0.28, 0.12);
      linePos.push(lx - 0.08, ly, lz, lx + 0.08, ly, lz, lx, ly - 0.08, lz, lx, ly + 0.08, lz);
        lineCol.push(1, 0.95, 0.7, 1, 0.95, 0.7, 1, 0.95, 0.7, 1, 0.95, 0.7);
      }
      sceneState.objects.forEach((obj) => {
        if (obj.visible === false) return;
        const col = hexToRgb(obj.color || "#5fe0a5");
        const glow = Math.min(1.4, Math.max(0.35, Number(obj.glow) || 0.65));
        const selectedObj = obj.id === sceneState.selected_id;
        const base = selectedObj ? [Math.min(1, col[0] + 0.18), Math.min(1, col[1] + 0.12), Math.min(1, col[2] + 0.08)] : col;
        const metallic = obj.material === "metallic" || Number(obj.metallic || 0) > 0.4;
        const wheelAnim = (obj.animations || []).some((item) => item.type === "wheels" || item.name === "wheels");
        const geo = getProceduralModelGeometry(obj.kind || obj.name, 1.0, base, {
          parts: obj.parts || {},
          isolate: obj.isolate,
          wheelSpin: wheelAnim ? pulse * 6 * ((obj.animations || []).find((item) => item.type === "wheels") || {}).speed || 1 : 0,
        });
        const spin = (obj.animations || []).some((item) => item.type === "rotate") ? pulse * 40 : 0;
        const moved = JSON.parse(JSON.stringify(obj));
        if ((obj.animations || []).some((item) => item.type === "move")) {
          moved.position = [Math.sin(pulse * 1.4) * 0.45, obj.position[1], obj.position[2]];
        }
        const xformed = transformPoints(geo.lines, moved, spin);
        linePos.push(...xformed);
        for (let i = 0; i < xformed.length; i += 3) {
          const lit = lightColor(base, xformed[i], xformed[i + 1], xformed[i + 2], glow, metallic);
          lineCol.push(lit[0], lit[1], lit[2]);
        }
        if (geo.triangles && geo.triangles.length) {
          const xtri = transformPoints(geo.triangles, moved, spin);
          triPos.push(...xtri);
          for (let i = 0; i < xtri.length; i += 3) {
            const lit = lightColor(base, xtri[i], xtri[i + 1], xtri[i + 2], glow, metallic);
            triCol.push(Math.min(1, lit[0] * 0.85), Math.min(1, lit[1] * 0.9), Math.min(1, lit[2] * 0.95));
          }
        }
        if (selectedObj) {
          const pos = moved.position || [0, 0, 0];
          const s = 0.12;
          const ring = [
            [pos[0], pos[1] + 0.55, pos[2]],
            [pos[0] + s, pos[1] + 0.48, pos[2]],
            [pos[0], pos[1] + 0.55, pos[2]],
            [pos[0] - s, pos[1] + 0.48, pos[2]],
          ];
          ring.forEach((pt, idx) => {
            if (idx % 2 === 0) return;
            linePos.push(ring[idx - 1][0], ring[idx - 1][1], ring[idx - 1][2], pt[0], pt[1], pt[2]);
            lineCol.push(0.95, 0.95, 0.55, 0.95, 0.95, 0.55);
          });
        }
      });
    } else if (activeModel) {
      const modelGeo = getProceduralModelGeometry(activeModel.name, activeModel.scale, activeModel.color);
      linePos.push(...modelGeo.lines);
      lineCol.push(...modelGeo.lineCol);
      if (modelGeo.triangles && modelGeo.triangles.length) {
        triPos.push(...modelGeo.triangles);
        for (let i = 0; i < modelGeo.triangles.length; i += 3) {
          const lit = lightColor(activeModel.color || [0.37, 0.95, 0.66], modelGeo.triangles[i], modelGeo.triangles[i + 1], modelGeo.triangles[i + 2], 0.8, true);
          triCol.push(lit[0], lit[1], lit[2]);
        }
      }
    }
    return { linePos, lineCol, triPos, triCol };
  }

  function drawGl(geo, mvp) {
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.clearColor(0.025, 0.04, 0.055, 1);
    gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
    gl.enable(gl.DEPTH_TEST);
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
    gl.uniformMatrix4fv(mvpLoc, false, mvp);
    const lighting = sceneLighting();
    const dir = lighting.key_dir || [0.42, 0.85, 0.28];
    if (lightDirLoc) gl.uniform3f(lightDirLoc, dir[0], dir[1], dir[2]);
    if (ambientLoc) gl.uniform1f(ambientLoc, Number(lighting.ambient ?? 0.32));
    if (timeLoc) gl.uniform1f(timeLoc, pulse);
    if (qualityLoc) gl.uniform1f(qualityLoc, RENDER_QUALITY === "HIGH" ? 2.0 : RENDER_QUALITY === "MEDIUM" ? 1.0 : 0.0);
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
    if (geo.triPos && geo.triPos.length) {
      if (alphaLoc) gl.uniform1f(alphaLoc, RENDER_QUALITY === "LOW" ? 0.82 : 0.7);
      bind(geo.triPos, geo.triCol);
      gl.drawArrays(gl.TRIANGLES, 0, geo.triPos.length / 3);
      if (RENDER_QUALITY === "HIGH") {
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
        if (alphaLoc) gl.uniform1f(alphaLoc, 0.16);
        gl.drawArrays(gl.TRIANGLES, 0, geo.triPos.length / 3);
        gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);
      }
    }
    if (alphaLoc) gl.uniform1f(alphaLoc, 0.95);
    bind(geo.linePos, geo.lineCol);
    gl.drawArrays(gl.LINES, 0, geo.linePos.length / 3);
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
      const locked = sceneState && sceneState.camera && ["front", "side", "top", "back", "left"].includes(sceneState.camera.view);
      if (!locked) yaw += 0.0018 + activityLevel * 0.001;
    }
    requestAnimationFrame(draw);
  }

  function pick(event) {
    const rect = canvas.getBoundingClientRect();
    const x = ((event.clientX - rect.left) / rect.width) * canvas.width;
    const y = ((event.clientY - rect.top) / rect.height) * canvas.height;
    const objects = (sceneState && sceneState.objects) || [];
    if (objects.length) {
      let bestId = "";
      let bestD = 52 * (canvas.width / Math.max(rect.width, 1));
      objects.forEach((obj) => {
        if (obj.visible === false) return;
        const pos = obj.position || [0, 0, 0];
        const p = project(pos[0], pos[1], pos[2], lastMvp, canvas.width, canvas.height);
        if (!p) return;
        const d = Math.hypot(p[0] - x, p[1] - y);
        if (d < bestD) {
          bestD = d;
          bestId = obj.id;
        }
      });
      if (bestId) {
        if (sceneState) {
          sceneState.selected_id = bestId;
          sceneState.selected = objects.find((item) => item.id === bestId) || sceneState.selected;
        }
        updateHud();
        if (typeof window.KryptonSignal !== "undefined" && typeof window.KryptonSignal.onPickObject === "function") {
          window.KryptonSignal.onPickObject(bestId);
        }
        return;
      }
    }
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
    panning = event.shiftKey || event.button === 1 || event.button === 2 || event.altKey;
    downX = lastX = event.clientX;
    downY = lastY = event.clientY;
    canvas.setPointerCapture(event.pointerId);
  });
  canvas.addEventListener("pointerup", (event) => {
    const dx = Math.abs(event.clientX - downX);
    const dy = Math.abs(event.clientY - downY);
    dragging = false;
    panning = false;
    if (dx < 6 && dy < 6) pick(event);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (!dragging) return;
    if (panning || event.shiftKey) {
      panX += (event.clientX - lastX) * 0.004;
      panY -= (event.clientY - lastY) * 0.004;
    } else {
      yaw += (event.clientX - lastX) * 0.01;
      pitch = Math.max(-1.1, Math.min(1.1, pitch + (event.clientY - lastY) * 0.01));
    }
    lastX = event.clientX;
    lastY = event.clientY;
  });
  canvas.addEventListener("contextmenu", (event) => event.preventDefault());
  canvas.addEventListener("wheel", (event) => {
    event.preventDefault();
    distance = Math.min(7.5, Math.max(1.7, distance + event.deltaY * 0.003));
  }, { passive: false });

  if (window.ResizeObserver) {
    new ResizeObserver(resize).observe(canvas.parentElement || canvas);
  }
  window.addEventListener("resize", resize);

  window.KryptonSignal = {
    resize,
    reload: loadNodes,
    set3DObject,
    applyScene,
    onPickObject: null,
    pickAt(nx, ny) {
      if (!canvas) return;
      const rect = canvas.getBoundingClientRect();
      pick({
        clientX: rect.left + Number(nx) * rect.width,
        clientY: rect.top + Number(ny) * rect.height,
      });
    },
    quality: RENDER_QUALITY,
    QUALITY_LEVELS: ["HIGH", "MEDIUM", "LOW"],
    setEffects(on) {
      effectsEnabled = !!on;
      seedParticles();
      updateHud();
    },
    effectsEnabled() { return effectsEnabled; },
    orbit(dx, dy) {
      yaw += dx;
      pitch = Math.max(-1.1, Math.min(1.1, pitch + dy));
    },
    nudgeSelected(dx, dy) {
      if (!sceneState || !Array.isArray(sceneState.objects)) {
        yaw += dx;
        pitch = Math.max(-1.1, Math.min(1.1, pitch + dy));
        return;
      }
      const id = sceneState.selected_id;
      const obj = sceneState.objects.find((item) => item.id === id) || sceneState.selected;
      if (!obj) {
        yaw += dx;
        pitch = Math.max(-1.1, Math.min(1.1, pitch + dy));
        return;
      }
      obj.position = Array.isArray(obj.position) ? obj.position.slice() : [0, 0, 0];
      obj.position[0] += dx * 0.85;
      obj.position[1] -= dy * 0.85;
      sceneState.selected = obj;
    },
    scaleSelected(delta) {
      if (!sceneState || !Array.isArray(sceneState.objects)) {
        distance = Math.min(7.5, Math.max(1.7, distance + delta));
        return;
      }
      const id = sceneState.selected_id;
      const obj = sceneState.objects.find((item) => item.id === id) || sceneState.selected;
      if (!obj) {
        distance = Math.min(7.5, Math.max(1.7, distance + delta));
        return;
      }
      const current = Array.isArray(obj.scale) ? Number(obj.scale[0]) || 1 : Number(obj.scale) || 1;
      const next = Math.min(4, Math.max(0.25, current * (1 + delta * 0.35)));
      obj.scale = [next, next, next];
      sceneState.selected = obj;
    },
    pan(dx, dy) {
      panX += dx;
      panY += dy;
    },
    zoom(delta) {
      distance = Math.min(7.5, Math.max(1.7, distance + delta));
    },
    resetView() {
      yaw = 0.62;
      pitch = 0.28;
      distance = 2.4;
      panX = 0;
      panY = 0.08;
      lastFitKey = "";
      fitCameraToScene();
    },
    rotateSelected(degrees) {
      if (!sceneState || !Array.isArray(sceneState.objects)) return;
      const id = sceneState.selected_id;
      const obj = sceneState.objects.find((item) => item.id === id) || sceneState.selected;
      if (!obj) return;
      obj.rotation = Array.isArray(obj.rotation) ? obj.rotation.slice() : [0, 0, 0];
      obj.rotation[1] += Number(degrees) || 15;
      sceneState.selected = obj;
    },
    setHandLock(on) {
      handLock = !!on;
    },
    getSelectedPose() {
      if (!sceneState || !Array.isArray(sceneState.objects)) return null;
      const obj = sceneState.objects.find((item) => item.id === sceneState.selected_id) || sceneState.selected;
      if (!obj) return null;
      return {
        id: obj.id,
        position: Array.isArray(obj.position) ? obj.position.slice() : [0, 0, 0],
        rotation: Array.isArray(obj.rotation) ? obj.rotation.slice() : [0, 0, 0],
        scale: Array.isArray(obj.scale) ? obj.scale.slice() : [1, 1, 1],
      };
    },
  };
  function fitCameraToScene() {
    const objects = (sceneState && sceneState.objects) || [];
    if (!objects.length) {
      distance = 2.25;
      panY = 0.06;
      return;
    }
    const key = `${sceneState.selected_id || ""}:${objects.length}:${sceneState.revision || 0}`;
    if (key === lastFitKey) return;
    lastFitKey = key;
    const obj = objects.find((item) => item.id === sceneState.selected_id) || objects[0];
    const sc = Array.isArray(obj.scale) ? Math.max(...obj.scale.map((n) => Math.abs(Number(n) || 1))) : Number(obj.scale) || 1;
    distance = Math.min(4.8, Math.max(1.85, 2.05 * sc + 0.35));
    panY = 0.08;
    panX = 0;
  }
  seedParticles();
  resize();
  updateHud();
  loadNodes();
  draw();
})();
