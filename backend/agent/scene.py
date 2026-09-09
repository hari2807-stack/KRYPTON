"""Holographic 3D workspace scene graph for KRYPTON Phase 21.

The existing display_3d_object tool remains the spawn path used by Phases 17–20.
This module adds a real in-memory scene: hierarchy, selection, transforms,
materials, animations, camera, asset import with procedural fallback, and a
restricted scene DSL. Downloaded files are never executed.
"""

from __future__ import annotations

import json
import re
import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .android import normalize_url


MAX_ASSET_BYTES = 8 * 1024 * 1024
MIN_ASSET_BYTES = 64
GLB_MAGIC = b"glTF"
ALLOWED_ASSET_SCHEMES = {"http", "https"}
ALLOWED_ASSET_EXT = (".glb", ".gltf")

KIND_ALIASES = {
    "locomotive": "train",
    "hologram": "model",
    "globe": "earth",
    "planet": "earth",
    "world": "earth",
    "solar": "solar_system",
    "solarsystem": "solar_system",
    "sun": "solar_system",
    "galaxy": "galaxy",
    "particle": "galaxy",
    "particles": "galaxy",
    "dna": "dna",
    "helix": "dna",
    "engine": "engine",
    "motor": "engine",
    "cutaway": "engine",
    "vehicle": "car",
    "avatar": "robot",
    "orb": "sphere",
    "mesh": "model",
    "object": "model",
    "tower": "building",
    "plane": "airplane",
    "ship": "boat",
    "rocket": "rocket",
    "missile": "rocket",
    "spaceship": "spaceship",
    "starship": "spaceship",
    "spacecraft": "spaceship",
    "house": "house",
    "home": "house",
    "cottage": "house",
    "motorcycle": "motorcycle",
    "motorbike": "motorcycle",
    "bike": "motorcycle",
    "turbine": "turbine",
    "jet": "turbine",
    "phone": "phone",
    "smartphone": "phone",
    "mobile": "phone",
    "cellphone": "phone",
    "headphone": "headphone",
    "headphones": "headphone",
    "headset": "headphone",
    "earphone": "headphone",
    "earbuds": "headphone",
    "chair": "chair",
    "seat": "chair",
    "heart": "heart",
    "organ": "heart",
    "molecule": "molecule",
    "atom": "molecule",
    "chemistry": "molecule",
    "satellite": "satellite",
    "saturn": "earth",
    "human": "human",
    "person": "human",
    "man": "human",
    "woman": "human",
    "body": "human",
    "dinosaur": "dinosaur",
    "dino": "dinosaur",
    "t rex": "dinosaur",
    "trex": "dinosaur",
    "pen": "pen",
    "pencil": "pen",
    "moon": "moon",
    "luna": "moon",
    "brain": "brain",
    "mind": "brain",
    "machine": "machine",
    "gadget": "machine",
    "contraption": "machine",
    "drone": "drone",
    "quadcopter": "drone",
    "uav": "drone",
}

SPAWN_KINDS = {
    "train",
    "car",
    "cube",
    "sphere",
    "pyramid",
    "cylinder",
    "torus",
    "robot",
    "building",
    "tree",
    "airplane",
    "boat",
    "model",
    "earth",
    "dna",
    "solar_system",
    "galaxy",
    "engine",
    "rocket",
    "house",
    "motorcycle",
    "turbine",
    "spaceship",
    "phone",
    "headphone",
    "chair",
    "heart",
    "molecule",
    "satellite",
    "human",
    "dinosaur",
    "machine",
    "pen",
    "moon",
    "brain",
    "drone",
}

PART_NAMES = (
    "engine",
    "wheels",
    "front_wheels",
    "cabin",
    "carriage",
    "carriages",
    "body",
    "roof",
    "wings",
    "fins",
    "nose",
    "tail",
    "door",
    "windows",
    "walls",
    "blades",
    "housing",
    "shaft",
    "handlebars",
    "engines",
    "head",
    "torso",
    "arms",
    "legs",
    "screen",
    "seat",
    "back",
    "cockpit",
    "camera",
    "buttons",
    "port",
    "bezel",
    "band",
    "left_cup",
    "right_cup",
    "cushions",
    "hinge",
    "nozzle",
    "exhaust",
)

CAMERA_VIEWS = {
    "front": {"yaw": 0.0, "pitch": 0.12, "distance": 2.35},
    "back": {"yaw": 3.1416, "pitch": 0.12, "distance": 2.35},
    "side": {"yaw": 1.5708, "pitch": 0.14, "distance": 2.45},
    "left": {"yaw": -1.5708, "pitch": 0.14, "distance": 2.45},
    "top": {"yaw": 0.55, "pitch": -1.05, "distance": 3.1},
    "orbit": {"yaw": 0.62, "pitch": 0.28, "distance": 2.4},
}

DIRECTIONS = {
    "left": (-0.45, 0.0, 0.0),
    "right": (0.45, 0.0, 0.0),
    "up": (0.0, 0.4, 0.0),
    "down": (0.0, -0.4, 0.0),
    "forward": (0.0, 0.0, 0.45),
    "back": (0.0, 0.0, -0.45),
    "backward": (0.0, 0.0, -0.45),
}


def _new_id(prefix: str = "obj") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def normalize_kind(name: str) -> str:
    raw = re.sub(r"[^a-z0-9_]+", "", (name or "model").strip().lower().replace("-", "_").replace(" ", "_"))
    if raw in KIND_ALIASES:
        return KIND_ALIASES[raw]
    if raw in SPAWN_KINDS:
        return raw
    tokens = [part for part in raw.split("_") if part]
    for token in tokens:
        if token in KIND_ALIASES:
            return KIND_ALIASES[token]
        if token in SPAWN_KINDS:
            return token
    ranked = sorted(
        [(key, mapped) for key, mapped in KIND_ALIASES.items() if len(key) >= 4]
        + [(kind, kind) for kind in SPAWN_KINDS if len(kind) >= 4],
        key=lambda item: len(item[0]),
        reverse=True,
    )
    for key, mapped in ranked:
        if re.search(rf"(^|_){re.escape(key)}(_|$)", raw):
            return mapped
    return raw or "model"


def default_parts(kind: str) -> dict[str, Any]:
    if kind == "train":
        return {
            "engine": {"visible": True, "scale": 1.0, "style": "classic", "color": None},
            "cabin": {"visible": True, "scale": 1.0},
            "wheels": {"visible": True, "animated": False, "count": 8},
            "front_wheels": {"visible": True, "animated": False},
            "carriages": 1,
            "style": "classic",
        }
    if kind == "engine":
        return {"cutaway": False, "style": "classic", "scale": 1.0}
    if kind == "earth":
        return {"atmosphere": True}
    if kind == "galaxy":
        return {"particles": 160}
    if kind == "dna":
        return {"strands": 2}
    if kind == "solar_system":
        return {"planets": 6}
    if kind == "car":
        return {
            "engine": {"visible": True, "scale": 1.0, "style": "classic"},
            "body": {"visible": True, "scale": 1.0},
            "roof": {"visible": True, "scale": 1.0},
            "wheels": {"visible": True, "animated": False, "count": 4},
        }
    if kind == "rocket":
        return {
            "nose": {"visible": True, "scale": 1.0},
            "body": {"visible": True, "scale": 1.0},
            "fins": {"visible": True, "scale": 1.0},
            "wings": {"visible": True, "scale": 1.0},
            "engine": {"visible": True, "scale": 1.0, "style": "classic"},
            "nozzle": {"visible": True, "scale": 1.0},
            "exhaust": {"visible": True, "scale": 1.0},
        }
    if kind == "house":
        return {
            "roof": {"visible": True, "scale": 1.0},
            "walls": {"visible": True, "scale": 1.0},
            "door": {"visible": True, "scale": 1.0},
            "windows": {"visible": True, "scale": 1.0},
        }
    if kind == "motorcycle":
        return {
            "engine": {"visible": True, "scale": 1.0},
            "wheels": {"visible": True, "animated": False, "count": 2},
            "body": {"visible": True, "scale": 1.0},
            "handlebars": {"visible": True, "scale": 1.0},
        }
    if kind == "turbine":
        return {
            "blades": {"visible": True, "animated": False, "count": 8},
            "housing": {"visible": True, "scale": 1.0},
            "shaft": {"visible": True, "scale": 1.0},
            "engine": {"visible": True, "scale": 1.0},
        }
    if kind == "airplane":
        return {
            "body": {"visible": True, "scale": 1.0},
            "wings": {"visible": True, "scale": 1.0},
            "tail": {"visible": True, "scale": 1.0},
            "engines": {"visible": True, "scale": 1.0},
        }
    if kind == "robot":
        return {
            "head": {"visible": True, "scale": 1.0},
            "torso": {"visible": True, "scale": 1.0},
            "arms": {"visible": True, "scale": 1.0},
            "legs": {"visible": True, "scale": 1.0},
        }
    if kind == "building":
        return {
            "roof": {"visible": True, "scale": 1.0},
            "walls": {"visible": True, "scale": 1.0},
            "windows": {"visible": True, "scale": 1.0},
        }
    if kind == "spaceship":
        return {
            "body": {"visible": True, "scale": 1.0},
            "wings": {"visible": True, "scale": 1.0},
            "engine": {"visible": True, "scale": 1.0, "style": "classic"},
            "cockpit": {"visible": True, "scale": 1.0},
        }
    if kind == "phone":
        return {
            "body": {"visible": True, "scale": 1.0},
            "bezel": {"visible": True, "scale": 1.0},
            "screen": {"visible": True, "scale": 1.0},
            "camera": {"visible": True, "scale": 1.0},
            "buttons": {"visible": True, "scale": 1.0},
            "port": {"visible": True, "scale": 1.0},
        }
    if kind == "headphone":
        return {
            "band": {"visible": True, "scale": 1.0},
            "left_cup": {"visible": True, "scale": 1.0},
            "right_cup": {"visible": True, "scale": 1.0},
            "cushions": {"visible": True, "scale": 1.0},
            "hinge": {"visible": True, "scale": 1.0},
        }
    if kind == "chair":
        return {
            "seat": {"visible": True, "scale": 1.0},
            "back": {"visible": True, "scale": 1.0},
            "legs": {"visible": True, "scale": 1.0},
        }
    if kind == "heart":
        return {"chambers": {"visible": True, "scale": 1.0}, "vessels": {"visible": True, "scale": 1.0}}
    if kind == "molecule":
        return {"atoms": {"visible": True, "count": 8}, "bonds": {"visible": True}}
    if kind == "satellite":
        return {
            "body": {"visible": True, "scale": 1.0},
            "panels": {"visible": True, "scale": 1.0},
            "antenna": {"visible": True, "scale": 1.0},
        }
    if kind == "human":
        return {
            "head": {"visible": True, "scale": 1.0},
            "torso": {"visible": True, "scale": 1.0},
            "arms": {"visible": True, "scale": 1.0},
            "legs": {"visible": True, "scale": 1.0},
        }
    if kind == "dinosaur":
        return {
            "head": {"visible": True, "scale": 1.0},
            "body": {"visible": True, "scale": 1.0},
            "tail": {"visible": True, "scale": 1.0},
            "legs": {"visible": True, "scale": 1.0},
        }
    if kind == "machine":
        return {
            "body": {"visible": True, "scale": 1.0},
            "engine": {"visible": True, "scale": 1.0, "style": "futuristic"},
            "arms": {"visible": True, "scale": 1.0},
        }
    return {}


def default_object(name: str, kind: str | None = None, **overrides: Any) -> dict[str, Any]:
    kind = normalize_kind(kind or name)
    color = overrides.get("color") or "#5fe0a5"
    scale = overrides.get("scale", 1.0)
    if isinstance(scale, (int, float)):
        scale_vec = [float(scale), float(scale), float(scale)]
    else:
        scale_vec = [float(scale[0]), float(scale[1]), float(scale[2])]
    obj_id = overrides.get("id") or _new_id()
    raw_parts = overrides.get("parts") or default_parts(kind)
    parts: dict[str, Any] = {}
    for key, value in (raw_parts or {}).items():
        if isinstance(value, dict):
            slot = dict(value)
            slot.setdefault("id", f"{obj_id}:{key}")
            slot.setdefault("parent_id", obj_id)
            parts[key] = slot
        else:
            parts[key] = value
    obj = {
        "id": obj_id,
        "name": (name or kind or "model").strip().lower(),
        "kind": kind,
        "category": overrides.get("category") or "model",
        "parent_id": overrides.get("parent_id"),
        "visible": True,
        "position": list(overrides.get("position") or [0.0, 0.0, 0.0]),
        "rotation": list(overrides.get("rotation") or [0.0, 0.0, 0.0]),
        "scale": scale_vec,
        "color": color,
        "material": overrides.get("material") or "hologram",
        "glow": float(overrides.get("glow", 0.65)),
        "metallic": float(overrides.get("metallic", 0.0)),
        "parts": parts,
        "animations": list(overrides.get("animations") or []),
        "source": overrides.get("source") or "procedural",
        "asset": overrides.get("asset"),
        "isolate": overrides.get("isolate"),
        "grouped": bool(overrides.get("grouped", False)),
        "children": list(overrides.get("children") or []),
        "holographic": bool(overrides.get("holographic", True)),
    }
    return obj


class SceneGraph:
    """In-process holographic workspace. Not a new database table."""

    def __init__(self, persist_path: str | Path | None = None) -> None:
        self._lock = threading.Lock()
        self.objects: dict[str, dict[str, Any]] = {}
        self.order: list[str] = []
        self.selected_id: str | None = None
        self.camera: dict[str, Any] = dict(CAMERA_VIEWS["orbit"])
        self.camera["view"] = "orbit"
        self.camera["target"] = None
        self.last_search: dict[str, Any] | None = None
        self.last_code: str = ""
        self.revision: int = 0
        self.previous_id: str | None = None
        self.last_spawned_id: str | None = None
        self.persist_path = Path(persist_path) if persist_path else None
        self.lighting: dict[str, Any] = {
            "ambient": 0.28,
            "key": 0.82,
            "fill": 0.22,
            "key_dir": [0.42, 0.85, 0.28],
        }
        self._load_unlocked()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def digest(self) -> dict[str, Any]:
        snap = self.snapshot()
        selected = snap.get("selected")
        return {
            "object_count": len(snap.get("objects") or []),
            "selected_id": snap.get("selected_id"),
            "selected_name": (selected or {}).get("name"),
            "selected_kind": (selected or {}).get("kind"),
            "selected_part": (selected or {}).get("isolate"),
            "previous_id": snap.get("previous_id"),
            "last_spawned_id": snap.get("last_spawned_id"),
            "kinds": [item.get("kind") for item in (snap.get("objects") or [])],
            "revision": snap.get("revision", 0),
            "camera_view": (snap.get("camera") or {}).get("view"),
        }

    def spawn(
        self,
        name: str,
        kind: str | None = None,
        category: str = "model",
        scale: float = 1.0,
        color: str = "#5fe0a5",
        holographic: bool = True,
        source: str = "procedural",
        asset: dict[str, Any] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        with self._lock:
            extra_local = dict(extra)
            if extra_local.get("position") is None and self.order:
                extra_local["position"] = [0.95 * len(self.order), 0.0, 0.0]
            obj = default_object(
                name=name,
                kind=kind,
                category=category,
                scale=scale,
                color=color,
                holographic=holographic,
                source=source,
                asset=asset,
                **extra_local,
            )
            previous = self.selected_id
            self.objects[obj["id"]] = obj
            self.order.append(obj["id"])
            if previous and previous != obj["id"]:
                self.previous_id = previous
            self.last_spawned_id = obj["id"]
            self.selected_id = obj["id"]
            self.revision += 1
            self._persist_unlocked()
            return self._decorate_unlocked(obj, status="displayed", op="spawn")

    def edit(self, op: str, **kwargs: Any) -> dict[str, Any]:
        with self._lock:
            handler = {
                "transform": self._transform,
                "rotate": self._rotate,
                "move": self._move,
                "scale": self._scale,
                "color": self._color,
                "material": self._material,
                "glow": self._glow,
                "style": self._style,
                "part": self._part,
                "delete": self._delete,
                "duplicate": self._duplicate,
                "group": self._group,
                "isolate": self._isolate,
                "animate": self._animate,
                "camera": self._camera,
                "select": self._select,
                "clear": self._clear,
                "place": self._place,
                "hide": self._hide,
                "show": self._show,
            }.get((op or "").strip().lower())
            if handler is None:
                return {
                    "status": "error",
                    "op": op,
                    "executed": False,
                    "error": f"Unknown scene operation `{op}`.",
                    "scene": self._snapshot_unlocked(),
                }
            result = handler(**kwargs)
            self.revision += 1
            self._persist_unlocked()
            result["scene"] = self._snapshot_unlocked()
            result.setdefault("op", op)
            result.setdefault("executed", result.get("status") not in {"error", "missing", "unsupported"})
            return result

    def apply_ops(self, ops: list[dict[str, Any]]) -> dict[str, Any]:
        applied: list[dict[str, Any]] = []
        errors: list[str] = []
        for item in ops or []:
            if not isinstance(item, dict):
                errors.append("skipped non-object op")
                continue
            op = str(item.get("op") or "").strip()
            args = {k: v for k, v in item.items() if k != "op"}
            if op == "spawn":
                spawn_args = {
                    key: args[key]
                    for key in ("name", "kind", "category", "scale", "color", "holographic", "source")
                    if key in args
                }
                if "name" not in spawn_args:
                    spawn_args["name"] = spawn_args.get("kind") or "model"
                applied.append(self.spawn(**spawn_args))
            else:
                applied.append(self.edit(op, **args))
                if applied[-1].get("status") == "error":
                    errors.append(applied[-1].get("error") or op)
        snap = self.snapshot()
        return {
            "status": "ok" if not errors else "partial",
            "executed": True,
            "ops": applied,
            "errors": errors,
            "scene": snap,
            "selected": snap.get("selected"),
        }

    def run_code(self, code: str, *, kind_hint: str | None = None) -> dict[str, Any]:
        text = (code or "").strip()
        if not text:
            return {"status": "error", "executed": False, "error": "Empty scene code.", "scene": self.snapshot()}
        lowered = text.lower()
        if re.search(r"\b(import |exec\(|eval\(|__import__|open\(|subprocess|os\.|sys\.)", lowered):
            return {
                "status": "denied",
                "executed": False,
                "error": "Scene code cannot import modules or execute arbitrary Python.",
                "scene": self.snapshot(),
            }
        ops = parse_scene_code(text, kind_hint=kind_hint)
        if not ops:
            return {
                "status": "error",
                "executed": False,
                "error": "Scene code did not contain any supported operations.",
                "code": text[:400],
                "scene": self.snapshot(),
            }
        result = self.apply_ops(ops)
        self.last_code = text
        result["code"] = text
        result["parsed_ops"] = ops
        result["validated"] = True
        return result

    def import_asset(
        self,
        url: str = "",
        *,
        name: str = "",
        kind: str | None = None,
        timeout: float = 8.0,
        client: Any | None = None,
    ) -> dict[str, Any]:
        target_kind = normalize_kind(kind or name or "model")
        target_name = (name or target_kind or "model").strip().lower()
        normalized = normalize_asset_url(url)
        failure: dict[str, Any] | None = None
        if not normalized:
            confirmed = self._confirm_existing(target_name, target_kind)
            if confirmed is not None:
                return confirmed
            failure = {"reason": "invalid_url", "detail": "Only http(s) model URLs can be imported."}
        elif not looks_like_model_url(normalized):
            failure = {"reason": "unsupported_format", "detail": "Only GLB/GLTF assets can be imported."}
        else:
            fetched = fetch_model_asset(normalized, timeout=timeout, client=client)
            if fetched.get("ok"):
                obj = self.spawn(
                    name=target_name,
                    kind=target_kind,
                    source="imported",
                    asset={
                        "url": normalized,
                        "format": fetched.get("format"),
                        "bytes": fetched.get("bytes"),
                        "imported": True,
                        "fallback": False,
                    },
                )
                obj.update(
                    {
                        "status": "imported",
                        "imported": True,
                        "fallback": False,
                        "url": normalized,
                        "format": fetched.get("format"),
                        "message": f"Imported {fetched.get('format')} asset into the holographic workspace.",
                    }
                )
                return obj
            failure = {"reason": fetched.get("reason") or "download_failed", "detail": fetched.get("detail") or "Download failed."}

        obj = self.spawn(
            name=target_name,
            kind=target_kind,
            source="procedural",
            asset={
                "url": normalized or url,
                "imported": False,
                "fallback": True,
                "reason": (failure or {}).get("reason"),
            },
        )
        obj.update(
            {
                "status": "displayed",
                "imported": False,
                "fallback": True,
                "fallback_reason": (failure or {}).get("reason"),
                "message": (
                    f"Could not import an external 3D asset ({(failure or {}).get('detail')}). "
                    f"Created a procedural holographic {target_kind} instead."
                ),
            }
        )
        return obj

    def _confirm_existing(self, name: str, kind: str) -> dict[str, Any] | None:
        """Reuse an on-scene object instead of spawning a duplicate fallback."""
        with self._lock:
            needle_name = (name or "").strip().lower()
            needle_kind = (kind or "").strip().lower()
            match = None
            for oid in reversed(self.order):
                item = self.objects.get(oid)
                if not item:
                    continue
                if needle_name and item.get("name") == needle_name:
                    match = item
                    break
                if needle_kind and item.get("kind") == needle_kind:
                    match = item
                    break
            if match is None and self.selected_id and self.selected_id in self.objects and needle_name in {"", "model", "object", "mesh"}:
                match = self.objects[self.selected_id]
            if match is None:
                return None
            self.selected_id = match["id"]
            return self._decorate_unlocked(
                match,
                status="confirmed",
                imported=False,
                confirmed=True,
                fallback=False,
                message=f"Using the existing {match.get('name')} already in the holographic workspace.",
            )

    def remember_into(self, memory: Any) -> None:
        digest = self.digest()
        if memory is None:
            return
        try:
            memory.remember("scene_selected", digest.get("selected_name") or "", category="workspace", source="agent", scope="session")
            memory.remember("scene_kind", digest.get("selected_kind") or "", category="workspace", source="agent", scope="session")
            memory.remember("scene_objects", ",".join(str(k) for k in (digest.get("kinds") or [])), category="workspace", source="agent", scope="session")
        except Exception:
            pass

    def _snapshot_unlocked(self) -> dict[str, Any]:
        objects = [json.loads(json.dumps(self.objects[oid])) for oid in self.order if oid in self.objects]
        selected = self.objects.get(self.selected_id) if self.selected_id else None
        return {
            "revision": self.revision,
            "selected_id": self.selected_id,
            "previous_id": self.previous_id,
            "last_spawned_id": self.last_spawned_id,
            "selected": json.loads(json.dumps(selected)) if selected else None,
            "objects": objects,
            "camera": dict(self.camera),
            "holographic": True,
            "object_count": len(objects),
            "last_search": json.loads(json.dumps(self.last_search)) if self.last_search else None,
            "last_code": self.last_code,
            "lighting": json.loads(json.dumps(self.lighting)),
        }

    def _resolve(self, target: str | None = None, part: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
        obj = None
        if target:
            needle = str(target).strip().lower()
            if needle in {"it", "this", "that", "current"}:
                obj = self.objects.get(self.selected_id) if self.selected_id else None
            elif needle in {"previous", "prev", "the previous object", "previous object"}:
                obj = self.objects.get(self.previous_id) if self.previous_id else None
            elif needle in {"new", "newest", "the new object", "new object"}:
                obj = self.objects.get(self.last_spawned_id) if self.last_spawned_id else None
            elif needle in self.objects:
                obj = self.objects[needle]
            else:
                for oid in reversed(self.order):
                    item = self.objects.get(oid)
                    if not item:
                        continue
                    if item.get("name") == needle or item.get("kind") == needle or item.get("id") == needle:
                        obj = item
                        break
                if obj is None and needle in PART_NAMES and self.selected_id:
                    obj = self.objects.get(self.selected_id)
                    part = part or needle
        if obj is None and self.selected_id:
            obj = self.objects.get(self.selected_id)
        if obj is None and self.order:
            obj = self.objects.get(self.order[-1])
        return obj, part

    def _decorate_unlocked(self, obj: dict[str, Any], **extra: Any) -> dict[str, Any]:
        payload = json.loads(json.dumps(obj))
        payload.update(extra)
        payload["scene"] = self._snapshot_unlocked()
        return payload

    def _transform(self, target: str | None = None, position: Any = None, rotation: Any = None, scale: Any = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        if position is not None:
            obj["position"] = [float(position[0]), float(position[1]), float(position[2])]
        if rotation is not None:
            obj["rotation"] = [float(rotation[0]), float(rotation[1]), float(rotation[2])]
        if scale is not None:
            if isinstance(scale, (int, float)):
                obj["scale"] = [float(scale), float(scale), float(scale)]
            else:
                obj["scale"] = [float(scale[0]), float(scale[1]), float(scale[2])]
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Transformed {obj['name']}."}

    def _rotate(self, target: str | None = None, degrees: float = 45.0, axis: str = "y", **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        idx = {"x": 0, "y": 1, "z": 2}.get((axis or "y").lower(), 1)
        obj["rotation"][idx] = (float(obj["rotation"][idx]) + float(degrees)) % 360
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Rotated {obj['name']} {degrees} degrees on {axis}."}

    def _move(self, target: str | None = None, direction: str = "left", amount: float | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        delta = DIRECTIONS.get((direction or "left").lower(), (-0.45, 0.0, 0.0))
        factor = float(amount) if amount is not None else 1.0
        obj["position"] = [obj["position"][i] + delta[i] * factor for i in range(3)]
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Moved {obj['name']} {direction}."}

    def _part_slot(self, obj: dict[str, Any], part: str | None) -> dict[str, Any] | None:
        if not part or not isinstance(obj.get("parts"), dict):
            return None
        slot = obj["parts"].get(part)
        return slot if isinstance(slot, dict) else None

    def _editable_part_names(self, obj: dict[str, Any]) -> list[str]:
        parts = obj.get("parts") or {}
        if not isinstance(parts, dict):
            return []
        names = []
        for key, value in parts.items():
            if key in {"style"}:
                continue
            if isinstance(value, dict) or key in PART_NAMES:
                names.append(key)
        return names

    def _require_part(self, obj: dict[str, Any], part: str | None, op: str) -> dict[str, Any] | None:
        if not part:
            return None
        names = self._editable_part_names(obj)
        if part in names or self._part_slot(obj, part) is not None:
            return None
        imported = obj.get("source") == "imported"
        available = ", ".join(names) if names else "none — this is a single mesh"
        if imported and not names:
            message = (
                f"The imported {obj.get('kind')} is a single mesh, so `{part}` cannot be edited as a separate component. "
                "I can scale, recolor, rotate, or rebuild a procedural version instead."
            )
        else:
            message = (
                f"The {obj.get('kind')} has no editable `{part}` component. "
                f"Available parts: {available}."
            )
        return {
            "status": "unsupported",
            "executed": False,
            "op": op,
            "part": part,
            "available_parts": names,
            "single_mesh": imported and not names,
            "error": message,
            "message": message,
        }

    def _scale(self, target: str | None = None, factor: float | None = None, part: str | None = None, **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        denied = self._require_part(obj, part, "scale")
        if denied:
            return denied
        mul = float(factor) if factor is not None else 2.0
        if part and isinstance(obj.get("parts"), dict) and part in obj["parts"] and isinstance(obj["parts"][part], dict):
            current = float(obj["parts"][part].get("scale") or 1.0)
            obj["parts"][part]["scale"] = current * mul
            message = f"Scaled {obj['name']} {part} by {mul}."
        else:
            obj["scale"] = [max(0.05, v * mul) for v in obj["scale"]]
            message = f"Scaled {obj['name']} by {mul}."
        self.selected_id = obj["id"]
        payload = {"status": "edited", "object": json.loads(json.dumps(obj)), "message": message}
        if part:
            payload["part"] = part
        return payload

    def _color(self, target: str | None = None, color: str = "#ff4d4d", part: str | None = None, **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        denied = self._require_part(obj, part, "color")
        if denied:
            return denied
        if part and isinstance(obj.get("parts"), dict) and part in obj["parts"] and isinstance(obj["parts"][part], dict):
            obj["parts"][part]["color"] = color
            message = f"Set {obj['name']} {part} color to {color}."
        else:
            obj["color"] = color
            message = f"Set {obj['name']} color to {color}."
        self.selected_id = obj["id"]
        payload = {"status": "edited", "object": json.loads(json.dumps(obj)), "message": message}
        if part:
            payload["part"] = part
        return payload

    def _material(self, target: str | None = None, material: str = "hologram", metallic: float | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        mat = (material or "hologram").strip().lower()
        obj["material"] = mat
        if metallic is not None or mat in {"metal", "metallic"}:
            obj["metallic"] = float(metallic if metallic is not None else 0.85)
            if mat in {"metal", "metallic"}:
                obj["material"] = "metallic"
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Set {obj['name']} material to {obj['material']}."}

    def _glow(self, target: str | None = None, glow: float | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        obj["glow"] = min(1.5, max(0.0, float(glow if glow is not None else 1.0)))
        obj["holographic"] = True
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Set {obj['name']} glow to {obj['glow']}."}

    def _style(self, target: str | None = None, style: str = "futuristic", part: str | None = None, **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        denied = self._require_part(obj, part, "style")
        if denied:
            return denied
        look = (style or "futuristic").strip().lower()
        if part and isinstance(obj.get("parts"), dict):
            slot = obj["parts"].setdefault(part, {})
            if isinstance(slot, dict):
                slot["style"] = look
            obj["parts"]["style"] = look
        elif isinstance(obj.get("parts"), dict):
            obj["parts"]["style"] = look
            if "engine" in obj["parts"] and isinstance(obj["parts"]["engine"], dict):
                obj["parts"]["engine"]["style"] = look
        if look == "futuristic":
            obj["glow"] = max(float(obj.get("glow") or 0), 0.95)
            obj["material"] = "hologram"
        self.selected_id = obj["id"]
        payload = {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Set {obj['name']} {part or 'style'} to {look}."}
        if part:
            payload["part"] = part
        return payload

    def _part(self, target: str | None = None, part: str = "", visible: bool | None = None, add: bool = False, **kwargs: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        part = (part or kwargs.get("name") or "").strip().lower()
        parts = obj.setdefault("parts", {})
        if part in {"carriage", "carriages"} and add:
            parts["carriages"] = int(parts.get("carriages") or 1) + 1
            message = f"Added a carriage. {obj['name']} now has {parts['carriages']}."
        elif part == "particles" and kwargs.get("count") is not None:
            parts["particles"] = int(kwargs["count"])
            message = f"Set {obj['name']} particle count to {parts['particles']}."
        elif part:
            if not add:
                denied = self._require_part(obj, part, "part")
                if denied:
                    return denied
            slot = parts.get(part)
            if not isinstance(slot, dict):
                slot = {"visible": True}
                parts[part] = slot
            if visible is not None:
                slot["visible"] = bool(visible)
            if kwargs.get("animated") is not None:
                slot["animated"] = bool(kwargs["animated"])
            if kwargs.get("scale") is not None:
                slot["scale"] = float(kwargs["scale"])
            if kwargs.get("style"):
                slot["style"] = kwargs["style"]
            if kwargs.get("color"):
                slot["color"] = kwargs["color"]
            message = f"Updated {obj['name']} {part}."
        else:
            return {"status": "error", "error": "Part name is required."}
        self.selected_id = obj["id"]
        payload = {"status": "edited", "object": json.loads(json.dumps(obj)), "message": message}
        if part:
            payload["part"] = part
        return payload

    def _delete(self, target: str | None = None, part: str | None = None, **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        if part:
            denied = self._require_part(obj, part, "delete")
            if denied:
                return denied
            slot = obj["parts"][part]
            if isinstance(slot, dict):
                slot["visible"] = False
            else:
                obj["parts"][part] = False
            self.selected_id = obj["id"]
            payload = {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Removed {part} from {obj['name']}.", "part": part}
            return payload
        oid = obj["id"]
        self.objects.pop(oid, None)
        self.order = [item for item in self.order if item != oid]
        if self.last_spawned_id == oid:
            self.last_spawned_id = self.order[-1] if self.order else None
        if self.previous_id == oid:
            self.previous_id = self.order[-1] if self.order else None
        if self.selected_id == oid:
            self.selected_id = self.order[-1] if self.order else None
        return {"status": "deleted", "deleted": oid, "name": obj.get("name"), "message": f"Deleted {obj.get('name')}."}

    def _place(self, target: str | None = None, beside: str | None = None, relation: str = "beside", **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        other, _ = self._resolve(beside)
        if other is None or other["id"] == obj["id"]:
            return {"status": "missing", "error": "No second object to place beside."}
        rel = (relation or "beside").strip().lower()
        if rel in {"behind", "back"}:
            offset = (0.0, 0.0, 1.15)
            label = "behind"
        elif rel in {"front", "in_front", "in-front", "before"}:
            offset = (0.0, 0.0, -1.15)
            label = "in front of"
        else:
            offset = (1.15, 0.0, 0.0)
            label = "beside"
        obj["position"] = [other["position"][0] + offset[0], other["position"][1] + offset[1], other["position"][2] + offset[2]]
        self.previous_id = other["id"]
        self.selected_id = obj["id"]
        return {
            "status": "edited",
            "object": json.loads(json.dumps(obj)),
            "relation": label,
            "message": f"Placed {obj['name']} {label} {other['name']}.",
        }

    def _hide(self, target: str | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        obj["visible"] = False
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Hid {obj['name']}."}

    def _show(self, target: str | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        obj["visible"] = True
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Showed {obj['name']}."}

    def _duplicate(self, target: str | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        clone = json.loads(json.dumps(obj))
        clone["id"] = _new_id()
        clone["name"] = f"{obj['name']}-copy"
        clone["position"] = [obj["position"][0] + 0.7, obj["position"][1], obj["position"][2]]
        self.objects[clone["id"]] = clone
        self.order.append(clone["id"])
        if self.selected_id and self.selected_id != clone["id"]:
            self.previous_id = self.selected_id
        self.last_spawned_id = clone["id"]
        self.selected_id = clone["id"]
        return {"status": "edited", "object": json.loads(json.dumps(clone)), "message": f"Duplicated {obj['name']}."}

    def _group(self, target: str | None = None, **_: Any) -> dict[str, Any]:
        if len(self.order) < 2:
            obj, _ = self._resolve(target)
            if obj is None:
                return {"status": "missing", "error": "Nothing to group."}
            obj["grouped"] = True
            return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Marked {obj['name']} as a group root."}
        ids = list(self.order[-2:])
        group = default_object("group", kind="model")
        group["grouped"] = True
        group["children"] = ids
        for oid in ids:
            child = self.objects.get(oid)
            if child:
                child["parent_id"] = group["id"]
        self.objects[group["id"]] = group
        self.order.append(group["id"])
        self.selected_id = group["id"]
        return {"status": "edited", "object": json.loads(json.dumps(group)), "message": "Grouped the latest objects."}

    def _isolate(self, target: str | None = None, part: str = "engine", **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part or "engine")
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        part = part or "engine"
        obj["isolate"] = part
        self.camera["view"] = "front"
        self.camera.update(CAMERA_VIEWS["front"])
        self.camera["target"] = obj["id"]
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Showing {obj['name']} {part} separately."}

    def _animate(self, target: str | None = None, animation: str = "rotate", speed: float = 1.0, part: str | None = None, **_: Any) -> dict[str, Any]:
        obj, part = self._resolve(target, part)
        if obj is None:
            return {"status": "missing", "error": "No object is selected."}
        anim = (animation or "rotate").strip().lower()
        if anim in {"wheels", "wheel", "spin-wheels"}:
            anim = "wheels"
            part = part or "wheels"
        if anim in {"move", "travel", "drive"}:
            anim = "move"
        if anim in {"orbit"}:
            anim = "rotate"
        entry = {"name": anim, "type": anim, "speed": float(speed or 1.0), "target": part}
        existing = [item for item in obj["animations"] if item.get("name") != anim]
        existing.append(entry)
        obj["animations"] = existing
        if anim == "wheels" and isinstance(obj.get("parts"), dict):
            wheels = obj["parts"].setdefault("wheels", {})
            if isinstance(wheels, dict):
                wheels["animated"] = True
                wheels["visible"] = True
            front = obj["parts"].setdefault("front_wheels", {})
            if isinstance(front, dict):
                front["animated"] = True
                front["visible"] = True
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Added {anim} animation to {obj['name']}."}

    def _camera(self, view: str = "orbit", zoom: str | None = None, **_: Any) -> dict[str, Any]:
        key = (view or "orbit").strip().lower()
        preset = CAMERA_VIEWS.get(key) or CAMERA_VIEWS["orbit"]
        self.camera.update(preset)
        self.camera["view"] = key if key in CAMERA_VIEWS else "orbit"
        if zoom:
            z = str(zoom).strip().lower()
            dist = float(self.camera.get("distance") or 3.15)
            if z in {"in", "closer", "near"}:
                self.camera["distance"] = max(1.6, dist - 0.7)
            elif z in {"out", "away", "far"}:
                self.camera["distance"] = min(8.0, dist + 0.7)
        return {"status": "edited", "camera": dict(self.camera), "message": f"Camera set to {self.camera['view']} view."}

    def _select(self, target: str | None = None, **_: Any) -> dict[str, Any]:
        obj, _ = self._resolve(target)
        if obj is None:
            return {"status": "missing", "error": "No matching object."}
        if self.selected_id and self.selected_id != obj["id"]:
            self.previous_id = self.selected_id
        self.selected_id = obj["id"]
        return {"status": "edited", "object": json.loads(json.dumps(obj)), "message": f"Selected {obj['name']}."}

    def _clear(self, **_: Any) -> dict[str, Any]:
        self.objects.clear()
        self.order.clear()
        self.selected_id = None
        self.previous_id = None
        self.last_spawned_id = None
        return {"status": "edited", "message": "Cleared the 3D workspace."}

    def _persist_unlocked(self) -> None:
        if self.persist_path is None:
            return
        try:
            self.persist_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "objects": [json.loads(json.dumps(self.objects[oid])) for oid in self.order if oid in self.objects],
                "selected_id": self.selected_id,
                "previous_id": self.previous_id,
                "last_spawned_id": self.last_spawned_id,
                "camera": dict(self.camera),
                "revision": self.revision,
                "lighting": json.loads(json.dumps(self.lighting)),
                "last_code": self.last_code,
            }
            self.persist_path.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass

    def _load_unlocked(self) -> None:
        if self.persist_path is None or not self.persist_path.is_file():
            return
        try:
            payload = json.loads(self.persist_path.read_text(encoding="utf-8"))
        except Exception:
            return
        objects = payload.get("objects") or []
        if not isinstance(objects, list):
            return
        self.objects = {}
        self.order = []
        for item in objects:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            oid = str(item["id"])
            self.objects[oid] = item
            self.order.append(oid)
        selected = payload.get("selected_id")
        self.selected_id = selected if selected in self.objects else (self.order[-1] if self.order else None)
        previous = payload.get("previous_id")
        self.previous_id = previous if previous in self.objects else None
        spawned = payload.get("last_spawned_id")
        self.last_spawned_id = spawned if spawned in self.objects else None
        if isinstance(payload.get("camera"), dict):
            self.camera.update(payload["camera"])
        if isinstance(payload.get("lighting"), dict):
            self.lighting.update(payload["lighting"])
        self.revision = int(payload.get("revision") or 0)
        self.last_code = str(payload.get("last_code") or "")


def normalize_asset_url(raw: str) -> str:
    text = normalize_url(raw) if raw else ""
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ALLOWED_ASSET_SCHEMES:
        return ""
    return text


def looks_like_model_url(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(ALLOWED_ASSET_EXT)


def fetch_model_asset(url: str, timeout: float = 8.0, client: Any | None = None) -> dict[str, Any]:
    own_client = client is None
    try:
        http = client or httpx.Client(timeout=timeout, follow_redirects=True, headers={"User-Agent": "KRYPTON/21"})
        response = http.get(url)
        response.raise_for_status()
        content_type = str(response.headers.get("content-type") or "").lower()
        data = response.content or b""
        if "text/html" in content_type or "text/plain" in content_type and data.lstrip()[:1] == b"<":
            return {"ok": False, "reason": "invalid_file", "detail": "URL returned HTML, not a 3D model."}
        if data.lstrip().startswith(b"<") or data.lstrip().lower().startswith(b"<!doctype"):
            return {"ok": False, "reason": "invalid_file", "detail": "URL returned HTML, not a 3D model."}
        if len(data) < MIN_ASSET_BYTES:
            return {"ok": False, "reason": "invalid_file", "detail": "Asset is too small to be a valid GLB/GLTF file."}
        if len(data) > MAX_ASSET_BYTES:
            return {"ok": False, "reason": "too_large", "detail": "Asset exceeded the 8MB safety limit."}
        path = urlparse(url).path.lower()
        if path.endswith(".glb"):
            if not data.startswith(GLB_MAGIC):
                return {"ok": False, "reason": "invalid_file", "detail": "GLB magic header was missing."}
            fmt = "glb"
        elif path.endswith(".gltf"):
            try:
                json.loads(data.decode("utf-8"))
            except Exception:
                return {"ok": False, "reason": "invalid_file", "detail": "GLTF JSON could not be parsed."}
            fmt = "gltf"
        else:
            return {"ok": False, "reason": "unsupported_format", "detail": "Only GLB/GLTF assets are accepted."}
        return {"ok": True, "format": fmt, "bytes": len(data), "url": url}
    except Exception as exc:
        return {"ok": False, "reason": "network_failure", "detail": str(exc)}
    finally:
        if own_client and client is None:
            try:
                http.close()
            except Exception:
                pass


def extract_model_hits(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    hits = []
    for item in results or []:
        url = str(item.get("url") or "")
        if looks_like_model_url(url):
            hits.append({"title": item.get("title") or url, "url": url, "snippet": item.get("snippet") or "", "format": "glb" if url.lower().endswith(".glb") else "gltf"})
    return hits


def search_3d_assets(query: str, *, search_enabled: bool, web_search: Any | None = None) -> dict[str, Any]:
    q = (query or "").strip() or "3d model glb"
    if not search_enabled:
        return {
            "status": "disabled",
            "query": q,
            "results": [],
            "hits": [],
            "fallback": "procedural",
            "message": "Web search is disabled. A procedural holographic model will be used.",
        }
    if web_search is None:
        return {
            "status": "error",
            "query": q,
            "results": [],
            "hits": [],
            "fallback": "procedural",
            "error": "Search tool unavailable.",
        }
    raw = web_search(query=f"{q} glb gltf 3d model", limit=6)
    results = list(raw.get("results") or [])
    hits = extract_model_hits(results)
    if not hits:
        extra = web_search(query=f"{q} glTF binary .glb download", limit=6)
        extra_results = list(extra.get("results") or [])
        for item in extra_results:
            if item not in results:
                results.append(item)
        hits = extract_model_hits(results)
        if extra.get("status") and extra.get("status") != "ok" and not raw.get("status"):
            raw = extra
    status = raw.get("status") or "ok"
    if status == "ok" and not hits:
        status = "no_compatible_asset"
    return {
        "status": status,
        "query": q,
        "results": results,
        "hits": hits,
        "fallback": None if hits else "procedural",
        "message": (
            f"Found {len(hits)} GLB/GLTF candidate(s)."
            if hits
            else "No compatible GLB/GLTF asset was found. A procedural model will be used."
        ),
        "error": raw.get("error"),
    }


def generate_scene_code(kind: str, name: str | None = None) -> str:
    kind = normalize_kind(kind)
    label = name or kind
    lines = [
        f"spawn kind={kind} name={label} holographic=true",
        "material hologram",
        "glow 0.9",
    ]
    if kind in {"earth", "galaxy", "dna", "solar_system", "engine", "train"}:
        lines.append("animate rotate speed=1.0")
    if kind == "galaxy":
        lines.append("particles 180")
    if kind == "train":
        lines.append("animate wheels")
    return "\n".join(lines) + "\n"


def parse_scene_code(code: str, kind_hint: str | None = None) -> list[dict[str, Any]]:
    text = (code or "").strip()
    if not text:
        return []
    if text.startswith("{") or text.startswith("["):
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            payload = None
        if isinstance(payload, dict) and isinstance(payload.get("ops"), list):
            return [item for item in payload["ops"] if isinstance(item, dict)]
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
    ops: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.rstrip(";")
        spawn_match = re.match(r"spawn(?:\s+|\()(.+?)\)?$", line, flags=re.I)
        if spawn_match:
            args = _parse_kv(spawn_match.group(1))
            kind = args.get("kind") or args.get("name") or kind_hint or "model"
            ops.append({"op": "spawn", "name": args.get("name") or kind, "kind": kind, "holographic": True})
            continue
        if re.match(r"animate\b", line, flags=re.I):
            args = _parse_kv(line.split(None, 1)[1] if " " in line else "rotate")
            ops.append({"op": "animate", "animation": args.get("animation") or args.get("0") or "rotate", "speed": float(args.get("speed") or 1)})
            continue
        if re.match(r"(material|glow|rotate|move|scale|color|isolate|camera|particles)\b", line, flags=re.I):
            cmd, *rest = line.split(None, 1)
            args = _parse_kv(rest[0] if rest else "")
            cmd = cmd.lower()
            if cmd == "material":
                ops.append({"op": "material", "material": args.get("material") or args.get("0") or "hologram"})
            elif cmd == "glow":
                ops.append({"op": "glow", "glow": float(args.get("glow") or args.get("0") or 0.9)})
            elif cmd == "rotate":
                ops.append({"op": "rotate", "degrees": float(args.get("degrees") or args.get("0") or 45), "axis": args.get("axis") or "y"})
            elif cmd == "move":
                ops.append({"op": "move", "direction": args.get("direction") or args.get("0") or "left"})
            elif cmd == "scale":
                ops.append({"op": "scale", "factor": float(args.get("factor") or args.get("0") or 2)})
            elif cmd == "color":
                ops.append({"op": "color", "color": args.get("color") or args.get("0") or "#5fe0a5"})
            elif cmd == "isolate":
                ops.append({"op": "isolate", "part": args.get("part") or args.get("0") or "engine"})
            elif cmd == "camera":
                ops.append({"op": "camera", "view": args.get("view") or args.get("0") or "orbit"})
            elif cmd == "particles":
                count = int(float(args.get("count") or args.get("0") or 180))
                if not any(item.get("op") == "spawn" for item in ops):
                    ops.append({"op": "spawn", "name": "galaxy", "kind": "galaxy", "holographic": True})
                ops.append({"op": "part", "part": "particles", "count": count})
            continue
        if re.search(r"\b(galaxy|dna|solar|earth|train|engine|particle)\b", line, flags=re.I) and re.search(r"\b(create|spawn|build)\b", line, flags=re.I):
            kind = normalize_kind(kind_hint or line)
            ops.append({"op": "spawn", "name": kind, "kind": kind, "holographic": True})
    if not ops and kind_hint:
        ops.append({"op": "spawn", "name": kind_hint, "kind": normalize_kind(kind_hint), "holographic": True})
        ops.append({"op": "animate", "animation": "rotate"})
    return ops


def _parse_kv(blob: str) -> dict[str, Any]:
    values: dict[str, Any] = {}
    text = (blob or "").replace(",", " ").replace("(", " ").replace(")", " ").replace("\"", "")
    tokens = [item for item in text.split() if item]
    for index, token in enumerate(tokens):
        if "=" in token:
            key, val = token.split("=", 1)
            values[key.strip().lower()] = val.strip()
        else:
            values[str(index)] = token
            values.setdefault("0", token)
    return values


def _color_from_text(lower: str) -> str | None:
    colors = {
        "red": "#ff4d4d",
        "blue": "#56c2ff",
        "green": "#5fe0a5",
        "gold": "#e5b567",
        "white": "#e8f6ff",
        "cyan": "#7af0ff",
        "purple": "#9d78ff",
    }
    for name, hex_color in colors.items():
        if re.search(rf"\b{name}\b", lower):
            return hex_color
    return None


def _is_web_app_request(lower: str) -> bool:
    if re.search(r"\b(hologram|holographic|3d)\b", lower):
        return False
    return bool(
        re.search(
            r"\b(calculator|landing page|portfolio website|portfolio|dashboard|website|web app|small web app)\b",
            lower,
        )
    )


def _is_coding_file_request(lower: str) -> bool:
    if _is_web_app_request(lower):
        return True
    if re.search(r"\b(python|javascript|markdown|html|css|json)\s+file\b", lower):
        return True
    if re.search(r"\b(create|make|write|save|modify|update|edit|delete|read|open)\b.{0,24}\bfile\b", lower) and re.search(
        r"\.(py|js|ts|md|json|html|css|txt|sh)\b", lower
    ):
        return True
    if re.search(r"\bcreate a python file\b", lower):
        return True
    return False


def _is_device_request(lower: str) -> bool:
    return bool(
        re.search(r"\b(flashlight|torch|volume|brightness|wi-?fi|bluetooth|hotspot|tethering)\b", lower)
        or re.search(r"\bopen\b.{0,24}\b(settings|youtube|github|chrome|maps|gmail)\b", lower)
        or re.search(r"\b(youtube|yt)\b.{0,12}\b(kholo|khol|chalao)\b", lower)
        or re.search(r"\b(kholo|khol|chalao)\b.{0,12}\b(youtube|yt)\b", lower)
        or re.search(r"\b(device status|phone status)\b", lower)
    )


def plan_scene_steps(message: str, scene: SceneGraph | None = None) -> list[dict[str, Any]]:
    """Map natural-language creator commands onto 3D tools. Empty if not a scene request."""
    text = (message or "").strip()
    lower = text.lower()
    if not lower:
        return []
    if re.search(r"\b(anything else|what else|what next)\b", lower):
        return []
    if _is_coding_file_request(lower):
        return []
    if _is_device_request(lower) and not re.search(r"\b(hologram|3d|train|engine|dna|galaxy)\b", lower):
        return []
    if re.search(r"\b(remember|recall|forget|list memory|what do you know)\b", lower):
        return []
    if re.match(r"^(please\s+)?(search|look up|find online|web search)\b", lower) and not re.search(
        r"\b(3d|glb|gltf|model|hologram|train|engine|earth)\b", lower
    ):
        return []

    selected = None
    snap = None
    if scene is not None:
        snap = scene.snapshot()
        selected = snap.get("selected")
    named = _mentioned_target(lower, scene)
    selected_id = (selected or {}).get("id") if isinstance(selected, dict) else ""
    target = named or selected_id or ""

    def edit_step(op: str, **kwargs: Any) -> dict[str, Any]:
        args: dict[str, Any] = {"op": op}
        for key, value in kwargs.items():
            if value is None or value == "":
                continue
            args[key] = value
        if target and op not in {"camera", "clear"}:
            args.setdefault("target", target)
        return {"name": "edit_3d_scene", "arguments": args}

    steps: list[dict[str, Any]] = []

    if re.search(r"\b(find|search)\b.{0,24}\b(3d|glb|gltf|model|hologram|engine|train|earth|rocket|car)\b", lower) or re.search(
        r"\b(3d model|glb|gltf)\b", lower
    ) and re.search(r"\b(find|search|look)\b", lower):
        query = re.sub(r"^(please\s+)?(find|search for|search|look up)\s+", "", text, flags=re.I).strip()
        steps.append({"name": "search_3d_asset", "arguments": {"query": query or text}})
        if re.search(r"\b(put|import|load|bring|add|use)\b", lower):
            steps.append({"name": "import_3d_asset", "arguments": {"name": _extract_subject(lower) or "model"}})
        return steps

    if re.search(r"\bput this object\b", lower) or re.search(r"\bimport (the |this )?(model|asset|object)\b", lower):
        name = (selected or {}).get("name") or _extract_subject(lower) or "model"
        url = ""
        if scene and scene.last_search:
            hits = scene.last_search.get("hits") or []
            if hits:
                url = hits[0].get("url") or ""
        if url:
            steps.append({"name": "import_3d_asset", "arguments": {"name": name, "url": url}})
        elif scene is not None and (scene.order or selected_id):
            steps.append(edit_step("select", target=target or selected_id or name))
        else:
            steps.append({"name": "import_3d_asset", "arguments": {"name": name, "url": ""}})
        return steps

    code_request = bool(re.search(r"\b(write|generate|create)\b.{0,24}\bcode\b", lower) or re.search(
        r"\b(particle simulation|particle galaxy|solar system|dna model|engine cutaway)\b", lower
    ) and re.search(r"\b(code|script|simulation)\b", lower))
    if re.search(r"\b(particle simulation|particle galaxy|solar system|holographic dna|dna model|engine cutaway)\b", lower) and (
        re.search(r"\b(write|generate|create|make|build|add)\b", lower) or code_request
    ):
        kind = "galaxy"
        if "dna" in lower:
            kind = "dna"
        elif "solar" in lower:
            kind = "solar_system"
        elif "engine" in lower:
            kind = "engine"
        elif "train" in lower:
            kind = "train"
        code = generate_scene_code(kind)
        steps.append({"name": "run_scene_code", "arguments": {"code": code, "kind": kind}})
        return steps

    if re.search(r"\bmodify the current simulation\b", lower) or (
        re.search(r"\b(modify|change)\b.{0,16}\bsimulation\b", lower)
    ):
        kind = (selected or {}).get("kind") or "galaxy"
        steps.append({"name": "edit_3d_scene", "arguments": {"op": "animate", "animation": "rotate", "speed": 1.4}})
        steps.append({"name": "edit_3d_scene", "arguments": {"op": "glow", "glow": 1.0}})
        return steps

    spawn_kinds = _requested_spawn_kinds(lower)
    if spawn_kinds and re.search(r"\b(put|place|move)\s+(?:the )?[a-z0-9_\-]+\s+(?:beside|next to|alongside|behind|in front)", lower):
        kind = spawn_kinds[0]
        if scene is not None and any(item.get("kind") == kind or item.get("name") == kind for item in scene.objects.values()):
            spawn_kinds = []
    if spawn_kinds:
        hologram_create = bool(re.search(r"\b(hologram|holographic)\b", lower) or re.search(r"\bbring\b", lower))
        for index, kind in enumerate(spawn_kinds):
            args = {"name": kind, "category": "model", "scale": 1.0, "color": _color_from_text(lower) or "#5fe0a5"}
            if hologram_create or re.search(r"\bhologram|holographic\b", lower):
                args["category"] = "hologram"
            steps.append({"name": "display_3d_object", "arguments": args})
        last_kind = spawn_kinds[-1]
        if re.search(r"\brotat", lower) and not re.search(r"\b(beside|next to|behind|in front)\b", lower):
            steps.append({"name": "edit_3d_scene", "arguments": {"op": "animate", "animation": "rotate", "target": last_kind}})
        if hologram_create or re.search(r"\bhologram|holographic\b", lower):
            steps.append({"name": "edit_3d_scene", "arguments": {"op": "glow", "glow": 0.9, "target": last_kind}})
        relation = None
        if re.search(r"\b(beside|next to|alongside)\b", lower):
            relation = "beside"
        elif re.search(r"\bbehind\b", lower):
            relation = "behind"
        elif re.search(r"\bin front\b", lower):
            relation = "front"
        if relation:
            anchor = selected_id
            named_anchor = re.search(
                rf"\b(?:beside|next to|alongside|behind|in front of)\s+(?:the |this |that )?(it|this|that|[a-z0-9_\-]+)\b",
                lower,
            )
            if named_anchor:
                token = named_anchor.group(1)
                if token in {"it", "this", "that"}:
                    anchor = selected_id
                else:
                    resolved = _mentioned_target(token if token.startswith("the ") else f"the {token}", scene) or token
                    anchor = resolved
            if anchor:
                steps.append(
                    {
                        "name": "edit_3d_scene",
                        "arguments": {"op": "place", "target": last_kind, "beside": anchor, "relation": relation},
                    }
                )
        elif len(spawn_kinds) > 1:
            for kind in spawn_kinds[1:]:
                steps.append(
                    {
                        "name": "edit_3d_scene",
                        "arguments": {"op": "place", "target": kind, "beside": spawn_kinds[0], "relation": "beside"},
                    }
                )
        return steps

    if selected is None and scene is not None and not scene.order:
        if not re.search(r"\b(rotate|scale|move|glow|engine|wheel|carriage|material|futuristic|delete|duplicate|group|front view)\b", lower):
            return []

    # Follow-up editing of the current object / part.
    if re.search(r"\bshow (me )?(the )?front view\b", lower) or re.search(r"\bfront view\b", lower):
        steps.append(edit_step("camera", view="front"))
    elif re.search(r"\b(top|side|back|left) view\b", lower):
        view = re.search(r"\b(top|side|back|left) view\b", lower).group(1)
        steps.append(edit_step("camera", view=view))

    if re.search(r"\bshow (the )?engine separately\b", lower) or re.search(r"\bengine separately\b", lower):
        steps.append(edit_step("isolate", part="engine"))

    removing_wheels = bool(re.search(r"\b(remove|delete).{0,20}\bwheels\b", lower))
    adding_wheels = bool(
        re.search(r"\b(add|animate).{0,20}\bwheels\b", lower) or re.search(r"\bmoving wheels\b", lower)
    )
    if adding_wheels and not removing_wheels:
        steps.append(edit_step("animate", animation="wheels"))
        if re.search(r"\badd\b", lower):
            steps.append(edit_step("part", part="wheels", visible=True, animated=True))

    if re.search(r"\bmake the train move\b", lower) or re.search(r"\bmake it move\b", lower):
        steps.append(edit_step("animate", animation="move"))

    if re.search(r"\badd (another |a )?carriage\b", lower):
        steps.append(edit_step("part", part="carriages", add=True))

    if removing_wheels:
        part = "front_wheels" if "front" in lower else "wheels"
        steps.append(edit_step("delete", part=part))

    beside = re.search(
        r"\b(?:put|place|move) (?:the )?([a-z0-9_\-]+) (?:beside|next to|alongside) (?:the )?([a-z0-9_\-]+)\b",
        lower,
    )
    if beside:
        steps.append(edit_step("place", target=beside.group(1), beside=beside.group(2), relation="beside"))
    behind = re.search(
        r"\b(?:put|place|move) (?:the )?([a-z0-9_\-]+) behind (?:the )?([a-z0-9_\-]+)\b",
        lower,
    )
    if behind:
        steps.append(edit_step("place", target=behind.group(1), beside=behind.group(2), relation="behind"))
    front = re.search(
        r"\b(?:put|place|move) (?:the )?([a-z0-9_\-]+) in front of (?:the )?([a-z0-9_\-]+)\b",
        lower,
    )
    if front:
        steps.append(edit_step("place", target=front.group(1), beside=front.group(2), relation="front"))

    generic_part = None
    part_match = re.search(
        r"\b(engine|wings?|roof|door|fins?|blades?|wheels?|cabin|nose|tail|windows?|handlebars|head|arms?|legs?|screen|seat|cockpit|camera|torso)\b",
        lower,
    )
    if part_match:
        token = part_match.group(1)
        generic_part = {
            "wing": "wings",
            "wings": "wings",
            "fin": "fins",
            "fins": "fins",
            "blade": "blades",
            "blades": "blades",
            "window": "windows",
            "windows": "windows",
            "wheel": "wheels",
            "wheels": "wheels",
            "arm": "arms",
            "arms": "arms",
            "leg": "legs",
            "legs": "legs",
            "screen": "screen",
            "seat": "seat",
            "cockpit": "cockpit",
            "camera": "camera",
            "torso": "torso",
            "tail": "tail",
        }.get(token, token)

    if re.search(r"\b(replace|change).{0,24}\bengine\b", lower) or re.search(r"\bmake the engine\b", lower) or re.search(
        r"\bengine (futuristic|larger|bigger|red)\b", lower
    ):
        if re.search(r"\bfuturistic\b", lower):
            steps.append(edit_step("style", style="futuristic", part="engine"))
        if re.search(r"\b(twice as large|larger|bigger|2x)\b", lower):
            factor = 2.0 if re.search(r"\btwice\b", lower) else 1.4
            steps.append(edit_step("scale", factor=factor, part="engine"))
        color = _color_from_text(lower)
        if color:
            steps.append(edit_step("color", color=color, part="engine"))
        if not any(step["arguments"].get("op") in {"style", "scale", "color"} for step in steps if step["name"] == "edit_3d_scene"):
            steps.append(edit_step("style", style="futuristic", part="engine"))
    elif generic_part and generic_part != "engine" and re.search(r"\b(change|modify|edit|remove|make)\b", lower):
        if re.search(r"\b(remove|delete|hide)\b", lower):
            steps.append(edit_step("delete", part=generic_part))
        elif re.search(r"\b(bigger|larger|twice)\b", lower):
            factor = 2.0 if "twice" in lower else 1.4
            steps.append(edit_step("scale", factor=factor, part=generic_part))
        else:
            steps.append(edit_step("style", style="updated", part=generic_part))

    if re.search(r"\bfuturistic\b", lower) and not any(step.get("arguments", {}).get("op") == "style" for step in steps):
        part = "engine" if "engine" in lower else None
        steps.append(edit_step("style", style="futuristic", part=part))

    if re.search(r"\btwice as large\b", lower) or re.search(r"\bmake it (twice as )?(large|larger|bigger)\b", lower) or re.search(
        r"\bmake (the )?(train|object|model|car|rocket|house) (twice as )?(large|larger|bigger)\b", lower
    ) or re.search(r"\bmake it bigger\b", lower) or re.search(
        r"\bmake (the )?(train|object|model|car|rocket|house|phone|chair|dinosaur|spaceship|machine|robot) (twice as )?(large|larger|bigger)\b",
        lower,
    ):
        if not any(step.get("arguments", {}).get("op") == "scale" for step in steps):
            factor = 2.0 if "twice" in lower else 1.5
            part = "engine" if re.search(r"\bengine\b", lower) else None
            steps.append(edit_step("scale", factor=factor, part=part))

    if re.search(r"\bmetallic\b", lower) or re.search(r"\bchange the material\b", lower):
        material = "metallic" if "metallic" in lower else "hologram"
        steps.append(edit_step("material", material=material))

    if re.search(r"\bmake it glow\b", lower) or re.search(r"\bglow\b", lower) and re.search(r"\b(make|add)\b", lower):
        steps.append(edit_step("glow", glow=1.0))

    if re.search(r"\borbit\b", lower) and not re.search(r"\b(show|create|display|spawn)\b", lower):
        steps.append(edit_step("camera", view="orbit"))
    if re.search(r"\bzoom in\b", lower):
        steps.append(edit_step("camera", zoom="in"))
    elif re.search(r"\bzoom out\b", lower):
        steps.append(edit_step("camera", zoom="out"))

    rotate_match = re.search(r"\brotate(?:\s+(?:it|the [a-z0-9_\-]+))?(?:\s+(\d+)\s+degrees?)?", lower)
    if rotate_match and not re.search(r"\brotating holographic\b", lower):
        degrees = float(rotate_match.group(1) or 45)
        steps.append(edit_step("rotate", degrees=degrees, axis="y"))

    if re.search(r"\bmove it to the left\b", lower) or re.search(r"\bmove (it|the \w+) left\b", lower) or re.search(
        r"\bmove it left\b", lower
    ):
        steps.append(edit_step("move", direction="left"))
    elif re.search(r"\bmove it to the right\b", lower) or re.search(r"\bmove it right\b", lower):
        steps.append(edit_step("move", direction="right"))

    color = _color_from_text(lower)
    if color and re.search(r"\b(make|paint|color|colour|change it to)\b", lower) and not any(
        step.get("arguments", {}).get("op") == "color" for step in steps
    ):
        part = "engine" if "engine" in lower else None
        steps.append(edit_step("color", color=color, part=part))

    if re.search(r"\bselect (the )?(previous|new)( object| one)?\b", lower):
        which = "previous" if "previous" in lower else "new"
        steps.append(edit_step("select", target=which))
    elif re.search(r"\bselect (?:the |this |that )?([a-z0-9_\-]+)\b", lower):
        token = re.search(r"\bselect (?:the |this |that )?([a-z0-9_\-]+)\b", lower).group(1)
        if token not in {"it", "this", "that", "object", "one"}:
            steps.append(edit_step("select", target=named or token))
    if re.search(r"\bduplicate\b", lower):
        steps.append(edit_step("duplicate"))
    if re.search(r"\bgroup\b", lower):
        steps.append(edit_step("group"))
    if re.search(r"\b(hide|conceal) (it|this|that)\b", lower) or re.search(r"\bmake (it|this) (invisible|hidden)\b", lower):
        steps.append(edit_step("hide"))
    if re.search(r"\bmake (it|this) visible\b", lower) or re.search(r"\bshow (it|this) again\b", lower):
        steps.append(edit_step("show"))
    if re.search(r"\b(delete|remove|clear)\b.{0,24}\b(everything|all objects|the scene)\b", lower):
        steps.append({"name": "edit_3d_scene", "arguments": {"op": "clear"}})
    elif re.search(r"\b(delete|remove) (it|this|that|the previous object|the new object|the [a-z0-9_\-]+)\b", lower) and not removing_wheels and not (
        generic_part and re.search(r"\b(remove|delete)\b.{0,16}\b" + re.escape(generic_part), lower)
    ):
        steps.append(edit_step("delete"))

    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for step in steps:
        key = (step["name"], json.dumps(step.get("arguments") or {}, sort_keys=True))
        if key in seen:
            continue
        seen.add(key)
        unique.append(step)
    return unique


_KIND_TOKEN_RE = re.compile(
    r"\b(train|locomotive|engine|earth|globe|planet|dna|helix|galaxy|solar(?:\s+system)?|"
    r"particle(?:s|\s+galaxy)?|rocket|house|home|motorcycle|motorbike|bike|turbine|"
    r"car|cube|sphere|pyramid|cylinder|torus|robot|building|tree|airplane|boat|model|mesh|object|"
    r"phone|smartphone|mobile|cellphone|headphone|headphones|headset|earphone|earbuds|chair|heart|molecule|satellite|human|person|dinosaur|dino|"
    r"spaceship|starship|spacecraft|machine|pen|pencil|moon|brain|atom|saturn|"
    r"drone|quadcopter|uav)\b"
)
_GENERIC_KINDS = {"model", "mesh", "object"}
_SUBJECT_STOPWORDS = {
    "a",
    "an",
    "the",
    "me",
    "my",
    "this",
    "that",
    "it",
    "please",
    "now",
    "also",
    "just",
    "simple",
    "holographic",
    "hologram",
    "3d",
    "three",
    "dimensional",
    "new",
    "another",
    "some",
    "any",
    "futuristic",
    "small",
    "big",
    "large",
    "tiny",
    "of",
}


def _kind_tokens(lower: str) -> list[str]:
    return [normalize_kind(match) for match in _KIND_TOKEN_RE.findall(lower)]


def _extract_subject(lower: str) -> str:
    kinds = _kind_tokens(lower)
    if kinds:
        specific = [kind for kind in kinds if kind not in _GENERIC_KINDS]
        return specific[-1] if specific else kinds[-1]
    match = re.search(
        r"\b(?:show(?: me)?|display|render|spawn|create|make|build|view|load|bring|bana|banao|banana)\s+(?:me\s+)?(?:a|an|the)?\s+(.+)$",
        lower,
    )
    if not match:
        return ""
    phrase = match.group(1)
    phrase = re.sub(r"\b(hologram|holographic)\s+(of\s+)?", " ", phrase)
    phrase = re.split(r"\b(beside|next to|alongside|behind|in front)\b", phrase)[0]
    words = [word for word in re.findall(r"[a-z0-9]+", phrase) if word not in _SUBJECT_STOPWORDS]
    if not words:
        return ""
    if len(words) >= 2 and words[-1] in {"system", "machine", "ship"}:
        candidate = "_".join(words[-2:])
    else:
        candidate = words[-1]
    return normalize_kind(candidate)


def _mentioned_target(lower: str, scene: SceneGraph | None) -> str:
    if scene is None:
        return ""
    if re.search(r"\b(the )?previous object\b", lower) or re.search(r"\bthe previous one\b", lower):
        return scene.previous_id or ""
    if re.search(r"\b(the )?new object\b", lower) or re.search(r"\bthe new one\b", lower):
        return scene.last_spawned_id or ""
    if re.search(r"\b(everything|all objects)\b", lower):
        return ""
    best_id = ""
    best_score = 0
    for obj in scene.objects.values():
        score = 0
        name = str(obj.get("name") or "").strip().lower()
        kind = str(obj.get("kind") or "").strip().lower()
        if name and re.search(rf"\bthe {re.escape(name)}\b", lower):
            score += 5
        elif name and re.search(rf"\b{re.escape(name)}\b", lower):
            score += 3
        if kind and kind != name and re.search(rf"\bthe {re.escape(kind)}\b", lower):
            score += 4
        elif kind and kind != name and re.search(rf"\b{re.escape(kind)}\b", lower):
            score += 2
        if score > best_score or (score == best_score and score and obj.get("id") == scene.selected_id):
            best_score = score
            best_id = str(obj.get("id") or "")
    return best_id if best_score else ""


def _requested_spawn_kinds(lower: str) -> list[str]:
    if _spawn_request(lower) is None:
        return []
    kinds: list[str] = []
    seen: set[str] = set()
    for kind in _kind_tokens(lower):
        if kind in _GENERIC_KINDS:
            continue
        if kind in seen:
            continue
        seen.add(kind)
        kinds.append(kind)
    if not kinds:
        subject = _extract_subject(lower)
        if subject:
            kinds.append(subject)
    return kinds


def _spawn_request(lower: str) -> tuple[str, str] | None:
    create_verb = re.search(
        r"\b(show|display|render|spawn|create|view|load|place|bring|make|build|bana|banao|banana|dikhao|dikha)\b",
        lower,
    )
    if create_verb is None and "3d" not in lower and not re.search(r"\b(hologram|holographic)\b", lower):
        return None
    if re.search(r"\b(python|javascript)\s+file\b", lower) or _is_web_app_request(lower):
        return None
    if re.search(r"\b(separately|front view|moving wheels)\b", lower):
        return None
    hologram = bool(re.search(r"\b(hologram|holographic)\b", lower))
    kind = _extract_subject(lower)
    if hologram and kind:
        return kind, kind
    if kind and (
        "3d" in lower
        or hologram
        or re.search(r"\b(show|display|render|spawn|create|view|load|place|bring|make|build|bana|banao|banana)\b", lower)
    ):
        # Avoid treating generic "make it larger" as spawn.
        if re.search(r"\b(make it|make the|change the|remove the|add another|show the)\b", lower) and selected_edit_language(lower):
            return None
        if kind in {"model"} and not ("3d" in lower or hologram):
            return None
        return kind, kind
    if "3d" in lower:
        after = re.search(r"3d\s+([a-z0-9_\-]+)", lower)
        name = after.group(1) if after else "model"
        if name in {"workspace", "signal", "space", "view"}:
            name = "model"
        return name, normalize_kind(name)
    if hologram:
        return "model", "model"
    return None


def selected_edit_language(lower: str) -> bool:
    return bool(
        re.search(
            r"\b(larger|bigger|smaller|futuristic|glow|metallic|wheels|carriage|rotate|move|engine|twice|red|blue|green|wings|roof|beside|behind)\b",
            lower,
        )
    )


__all__ = [
    "SceneGraph",
    "generate_scene_code",
    "parse_scene_code",
    "plan_scene_steps",
    "search_3d_assets",
    "fetch_model_asset",
    "normalize_kind",
]
