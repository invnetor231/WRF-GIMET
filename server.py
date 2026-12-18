from __future__ import annotations

import json
import math
import os
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(os.getenv("WRF_GIMET_ROOT", Path(__file__).resolve().parent)).resolve()
PUBLIC = ROOT / "public"
MANIFEST = ROOT / "manifest.json"
MAPS = ROOT / "maps"
SOUNDINGS = ROOT / "soundings" / "latest"

app = FastAPI(title="WRF GIMET 2KM • ICON", version="1.0.0")
origins = ["https://cloudgod-gif-foto.onrender.com"]
extra_origin = os.getenv("CLOUDGOD_ORIGIN")
if extra_origin:
    origins.append(extra_origin.rstrip("/"))
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "HEAD", "OPTIONS"],
    allow_headers=["*"],
)


def load_manifest() -> dict[str, Any]:
    if not MANIFEST.exists():
        return {"status": "awaiting_model_run", "name": "WRF GIMET 2KM • ICON", "products": [], "forecast_hours": []}
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Manifesto inválido: {exc}")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "WRF GIMET 2KM • ICON"}


@app.get("/api/status")
def status() -> dict[str, Any]:
    m = load_manifest()
    available = [p for p in m.get("products", []) if p.get("available")]
    return {
        "status": m.get("status", "awaiting_model_run"),
        "model": m.get("name", "WRF GIMET 2KM • ICON"),
        "run": m.get("run"),
        "forecast_hours": m.get("forecast_hours", []),
        "available_products": len(available),
        "total_products": len(m.get("products", [])),
    }


@app.get("/manifest.json")
def manifest() -> JSONResponse:
    return JSONResponse(load_manifest(), headers={"Cache-Control": "no-store"})


@app.get("/api/sounding")
def sounding(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    hour: int = Query(0, ge=0, le=48),
) -> JSONResponse:
    profile_path = SOUNDINGS / f"profile_f{hour:03d}.npz"
    if not profile_path.exists():
        raise HTTPException(status_code=404, detail=f"Perfil Skew-T indisponível para F{hour:03d}. Processe uma rodada WRF real primeiro.")
    try:
        with np.load(profile_path, allow_pickle=False) as data:
            lats = np.asarray(data["lat"], dtype=np.float32)
            lons = np.asarray(data["lon"], dtype=np.float32)
            # Approximate great-circle distance; longitude distance contracts with latitude.
            dlat = lats - lat
            dlon = ((lons - lon + 180.0) % 360.0) - 180.0
            distance = dlat * dlat + (dlon * math.cos(math.radians(lat))) ** 2
            distance[~np.isfinite(distance)] = np.inf
            if not np.isfinite(distance).any():
                raise ValueError("A grade não contém coordenadas válidas.")
            iy, ix = np.unravel_index(np.nanargmin(distance), distance.shape)
            arrays = {}
            for key in ("pressure_hpa", "temperature_c", "dewpoint_c", "height_m", "u_ms", "v_ms"):
                arr = np.asarray(data[key][:, iy, ix], dtype=np.float32)
                arrays[key] = arr
            actual_lat = float(lats[iy, ix])
            actual_lon = float(lons[iy, ix])
        p = arrays["pressure_hpa"]
        good = np.isfinite(p) & (p > 0)
        for key in arrays:
            arrays[key] = arrays[key][good]
        order = np.argsort(arrays["pressure_hpa"])[::-1]
        for key in arrays:
            arrays[key] = arrays[key][order]
        p = arrays["pressure_hpa"]
        t = arrays["temperature_c"]
        td = arrays["dewpoint_c"]
        u = arrays["u_ms"]
        v = arrays["v_ms"]
        wind_speed = np.hypot(u, v)
        wind_dir = (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0
        return JSONResponse({
            "hour": hour,
            "requested": {"lat": lat, "lon": lon},
            "grid_point": {"lat": actual_lat, "lon": actual_lon},
            "levels": [
                {
                    "pressure_hpa": round(float(arrays["pressure_hpa"][i]), 2),
                    "temperature_c": round(float(arrays["temperature_c"][i]), 2),
                    "dewpoint_c": round(float(arrays["dewpoint_c"][i]), 2),
                    "height_m": round(float(arrays["height_m"][i]), 1),
                    "u_ms": round(float(u[i]), 2),
                    "v_ms": round(float(v[i]), 2),
                    "wind_speed_ms": round(float(wind_speed[i]), 2),
                    "wind_direction_deg": round(float(wind_dir[i]), 1),
                } for i in range(len(p))
            ],
            "source": "WRF GIMET 2KM • ICON / perfil mais próximo na grade amostrada",
        })
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Falha ao extrair perfil: {exc}")


if MAPS.exists():
    app.mount("/maps", StaticFiles(directory=str(MAPS)), name="maps")
if (ROOT / "soundings").exists():
    app.mount("/soundings", StaticFiles(directory=str(ROOT / "soundings")), name="soundings")
app.mount("/", StaticFiles(directory=str(PUBLIC), html=True), name="public")
