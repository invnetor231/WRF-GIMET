#!/usr/bin/env python3
"""Post-process real WRF NetCDF output into map overlays + interactive sounding grids.

This script does not run WRF. It expects genuine wrfout_d01_* files produced by
an external WRF run configured for a 2-km grid and up to 48 forecast hours.
"""
from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import math
import os
import re
import sys
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import netCDF4
import numpy as np
from scipy.ndimage import zoom

ROOT = Path(__file__).resolve().parents[1]
MAP_DIR = ROOT / "maps" / "latest"
SOUNDING_DIR = ROOT / "soundings" / "latest"
MANIFEST_PATH = ROOT / "manifest.json"
PRODUCTS = json.loads((ROOT / "config" / "products.json").read_text(encoding="utf-8"))
G = 9.80665
RD = 287.05
CP = 1004.0
P0 = 100000.0
EPSILON = 0.622

STYLE: dict[str, tuple[str, float | None, float | None]] = {
    "refl": ("turbo", -10, 75), "stp": ("magma", 0, 8), "scp": ("magma", 0, 20),
    "ehi": ("magma", 0, 5), "srh": ("RdBu_r", -300, 500), "cape": ("magma", 0, 5000),
    "cin": ("PuBu", -500, 0), "precip": ("YlGnBu", 0, 100), "hail": ("plasma", 0, 20),
    "wind": ("viridis", 0, 60), "humidity": ("BrBG", 0, 100), "specific_humidity": ("YlGnBu", 0, 30), "pw": ("YlGnBu", 0, 70),
    "omega": ("RdBu_r", -3, 3), "temp": ("coolwarm", -40, 45), "echo": ("turbo", 0, 18),
    "vil": ("turbo", 0, 80), "vertical": ("RdBu_r", -30, 30), "shear": ("viridis", 0, 50),
    "lcl": ("viridis", 0, 4000),
}


def as_float(a: Any) -> np.ndarray:
    return np.asarray(np.ma.filled(a, np.nan), dtype=np.float32)


def read_time(ds: netCDF4.Dataset, index: int) -> dt.datetime:
    if "Times" in ds.variables:
        raw = ds.variables["Times"][index]
        text = b"".join(raw).decode("ascii", errors="ignore") if getattr(raw, "dtype", None) is not None else str(raw)
        text = text.replace("\x00", "").strip()
        try:
            return dt.datetime.strptime(text, "%Y-%m-%d_%H:%M:%S")
        except ValueError:
            pass
    for key in ("XTIME",):
        if key in ds.variables:
            minutes = float(ds.variables[key][index])
            start = ds.getncattr("START_DATE") if "START_DATE" in ds.ncattrs() else None
            if start:
                return dt.datetime.strptime(str(start), "%Y-%m-%d_%H:%M:%S") + dt.timedelta(minutes=minutes)
    raise RuntimeError("Não foi possível identificar o horário em Times/XTIME.")


def field_at(ds: netCDF4.Dataset, names: str | tuple[str, ...], ti: int, required: bool = False) -> np.ndarray | None:
    if isinstance(names, str):
        names = (names,)
    for name in names:
        if name not in ds.variables:
            continue
        var = ds.variables[name]
        arr = var[:]
        if arr.ndim >= 1 and var.dimensions and var.dimensions[0].lower() in ("time", "times"):
            arr = arr[ti]
        arr = as_float(arr)
        while arr.ndim > 3:
            arr = arr[0]
        return arr
    if required:
        raise KeyError(f"Variável obrigatória ausente: {' / '.join(names)}")
    return None


def destagger(a: np.ndarray, axis: int) -> np.ndarray:
    if a.shape[axis] < 2:
        return a
    lo = [slice(None)] * a.ndim
    hi = [slice(None)] * a.ndim
    lo[axis] = slice(0, -1)
    hi[axis] = slice(1, None)
    return 0.5 * (a[tuple(lo)] + a[tuple(hi)])


def pressure_and_temperature(ds: netCDF4.Dataset, ti: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    ppert = field_at(ds, "P", ti, True)
    pbase = field_at(ds, "PB", ti, True)
    tpert = field_at(ds, "T", ti, True)
    qv = field_at(ds, "QVAPOR", ti, True)
    u = field_at(ds, "U", ti, True)
    v = field_at(ds, "V", ti, True)
    ph = field_at(ds, "PH", ti, True)
    phb = field_at(ds, "PHB", ti, True)
    p = ppert + pbase
    theta = tpert + 300.0
    temp_k = theta * np.power(np.maximum(p, 1000.0) / P0, RD / CP)
    z_stag = (ph + phb) / G
    z = destagger(z_stag, 0)
    u = destagger(u, 2)
    v = destagger(v, 1)
    if u.shape[0] != p.shape[0]:
        u = u[:p.shape[0]]
    if v.shape[0] != p.shape[0]:
        v = v[:p.shape[0]]
    if z.shape[0] != p.shape[0]:
        z = z[:p.shape[0]]
    return p, temp_k, qv, z, u, v


def dewpoint_from_q(q: np.ndarray, p_pa: np.ndarray) -> np.ndarray:
    mixing = np.maximum(q, 0.0)
    vapor_pa = mixing * p_pa / (0.622 + mixing)
    vapor_hpa = np.maximum(vapor_pa / 100.0, 0.001)
    ln = np.log(vapor_hpa / 6.112)
    return (243.5 * ln / (17.67 - ln)).astype(np.float32)


def relative_humidity(temp_k: np.ndarray, td_c: np.ndarray) -> np.ndarray:
    t_c = temp_k - 273.15
    es = 6.112 * np.exp((17.67 * t_c) / (t_c + 243.5))
    e = 6.112 * np.exp((17.67 * td_c) / (td_c + 243.5))
    return np.clip(100.0 * e / np.maximum(es, 0.01), 0, 100).astype(np.float32)


def interpolate_pressure(field: np.ndarray, pressure_pa: np.ndarray, target_hpa: float) -> np.ndarray:
    delta = np.abs(pressure_pa - target_hpa * 100.0)
    delta = np.where(np.isfinite(delta), delta, np.inf)
    idx = np.argmin(delta, axis=0)
    result = np.take_along_axis(field, idx[None, :, :], axis=0)[0]
    pmin = np.nanmin(np.where(np.isfinite(pressure_pa), pressure_pa, np.nan), axis=0)
    pmax = np.nanmax(np.where(np.isfinite(pressure_pa), pressure_pa, np.nan), axis=0)
    outside = (target_hpa * 100.0 < pmin) | (target_hpa * 100.0 > pmax) | ~np.isfinite(pmin) | ~np.isfinite(pmax)
    return np.where(outside, np.nan, result)


def interp_sampled(sample: np.ndarray, stride: int, shape: tuple[int, int]) -> np.ndarray:
    ny, nx = shape
    sample = np.asarray(sample, dtype=np.float32)
    sy = np.arange(0, ny, stride)[:sample.shape[0]]
    sx = np.arange(0, nx, stride)[:sample.shape[1]]
    if sample.size == 0:
        return np.full(shape, np.nan, dtype=np.float32)
    if sample.shape == shape:
        return sample
    # Zoom gives a smooth display field without claiming native diagnostic resolution.
    out = zoom(sample, (ny / sample.shape[0], nx / sample.shape[1]), order=1)
    fixed = np.full(shape, np.nan, dtype=np.float32)
    fixed[:min(ny, out.shape[0]), :min(nx, out.shape[1])] = out[:ny, :nx]
    return fixed


def metpy_diagnostics(p: np.ndarray, t_k: np.ndarray, q: np.ndarray, z: np.ndarray,
                      u: np.ndarray, v: np.ndarray, stride: int) -> dict[str, np.ndarray]:
    ny, nx = p.shape[1:]
    fields = {k: np.full((ny, nx), np.nan, dtype=np.float32) for k in
              ("cape", "mucape", "mlcape", "cin", "srh01", "srh03", "shear06", "stp", "scp", "ehi", "lcl")}
    try:
        from metpy.units import units
        import metpy.calc as mpcalc
    except Exception as exc:
        print(f"[WARN] MetPy indisponível; índices termodinâmicos não serão criados: {exc}", file=sys.stderr)
        return fields

    for j in range(0, ny, stride):
        for i in range(0, nx, stride):
            pp = p[:, j, i] / 100.0
            tt = t_k[:, j, i] - 273.15
            td = dewpoint_from_q(q[:, j, i], p[:, j, i])
            zz = z[:, j, i]
            uu, vv = u[:, j, i], v[:, j, i]
            good = np.isfinite(pp) & np.isfinite(tt) & np.isfinite(td) & np.isfinite(zz) & np.isfinite(uu) & np.isfinite(vv)
            if np.count_nonzero(good) < 7:
                continue
            pp, tt, td, zz, uu, vv = [x[good] for x in (pp, tt, td, zz, uu, vv)]
            order = np.argsort(pp)[::-1]
            pp, tt, td, zz, uu, vv = [x[order] for x in (pp, tt, td, zz, uu, vv)]
            unique = np.concatenate(([True], np.diff(pp) < -0.05))
            pp, tt, td, zz, uu, vv = [x[unique] for x in (pp, tt, td, zz, uu, vv)]
            try:
                pq = pp * units.hPa
                tq = tt * units.degC
                tdq = td * units.degC
                zq = zz * units.meter
                uq, vq = uu * units("m/s"), vv * units("m/s")
                sbcape, sbcin = mpcalc.surface_based_cape_cin(pq, tq, tdq)
                mlcape, _ = mpcalc.mixed_layer_cape_cin(pq, tq, tdq, depth=100 * units.hPa)
                mucape, _ = mpcalc.most_unstable_cape_cin(pq, tq, tdq, depth=300 * units.hPa)
                lcl_p, lcl_t = mpcalc.lcl(pq[0], tq[0], tdq[0])
                lcl_height = float(np.interp(float(lcl_p.m), pp[::-1], zz[::-1])) if len(pp) > 1 else np.nan
                right, left, mean = mpcalc.bunkers_storm_motion(pq, uq, vq, zq)
                srh01 = mpcalc.storm_relative_helicity(zq, uq, vq, depth=1 * units.km,
                                                       storm_u=right[0], storm_v=right[1])[2]
                srh03 = mpcalc.storm_relative_helicity(zq, uq, vq, depth=3 * units.km,
                                                       storm_u=right[0], storm_v=right[1])[2]
                sh_u, sh_v = mpcalc.bulk_shear(pq, uq, vq, height=zq, depth=6 * units.km)
                sh06 = mpcalc.wind_speed(sh_u, sh_v)
                c = max(float(sbcape.m), 0.0)
                mc = max(float(mucape.m), 0.0)
                mcl = max(float(mlcape.m), 0.0)
                h1, h3, shear = float(srh01.m), float(srh03.m), float(sh06.m)
                # Fixed-layer STP approximation (not a tornado probability).
                lcl_factor = np.clip((2000.0 - lcl_height) / 1000.0, 0.0, 1.0) if np.isfinite(lcl_height) else 0.0
                stp = (mcl / 1500.0) * (h1 / 150.0) * (shear / 20.0) * lcl_factor
                scp = max(0.0, (mc / 1000.0) * (h3 / 50.0) * (shear / 20.0))
                ehi = c * h1 / 160000.0
                vals = (c, mc, mcl, float(sbcin.m), h1, h3, shear, stp, scp, ehi, lcl_height)
                for key, val in zip(fields, vals):
                    fields[key][j, i] = val
            except Exception:
                continue

    for key, grid in list(fields.items()):
        fields[key] = interp_sampled(grid[::stride, ::stride], stride, (ny, nx))
    return fields


def wind_direction_from(u: np.ndarray, v: np.ndarray) -> np.ndarray:
    # Meteorological direction FROM which the wind blows; 0=N, 90=E.
    return (np.degrees(np.arctan2(-u, -v)) + 360.0) % 360.0


def safe_field(a: np.ndarray | None) -> np.ndarray | None:
    if a is None:
        return None
    return np.asarray(a, dtype=np.float32)


def parse_domain(ds: netCDF4.Dataset, lat: np.ndarray, lon: np.ndarray) -> dict[str, Any]:
    attrs = {}
    for k in ("DX", "DY", "MAP_PROJ", "TRUELAT1", "TRUELAT2", "CEN_LAT", "CEN_LON"):
        if k in ds.ncattrs():
            attrs[k.lower()] = float(ds.getncattr(k)) if k != "MAP_PROJ" else int(ds.getncattr(k))
    attrs["ny"], attrs["nx"] = int(lat.shape[0]), int(lat.shape[1])
    attrs["bounds"] = [float(np.nanmin(lon)), float(np.nanmin(lat)), float(np.nanmax(lon)), float(np.nanmax(lat))]
    return attrs


def make_overlay(field: np.ndarray, lat: np.ndarray, lon: np.ndarray, out: Path, style_key: str) -> tuple[float, float] | None:
    data = np.asarray(field, dtype=np.float32)
    valid = np.isfinite(data)
    if not np.any(valid):
        return None
    cmap, vmin, vmax = STYLE.get(style_key, ("viridis", None, None))
    if vmin is None:
        vmin = float(np.nanpercentile(data, 2))
    if vmax is None:
        vmax = float(np.nanpercentile(data, 98))
    if not np.isfinite(vmin) or not np.isfinite(vmax) or vmax <= vmin:
        vmin = float(np.nanmin(data))
        vmax = float(np.nanmax(data) + 1e-5)
    # Downsample drawing only; numeric diagnostics are retained in the source grid.
    stride = max(1, int(math.ceil(max(data.shape) / 800)))
    fig = plt.figure(figsize=(8, 8), dpi=120)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_axis_off()
    mesh = ax.pcolormesh(lon[::stride, ::stride], lat[::stride, ::stride], data[::stride, ::stride],
                         cmap=cmap, vmin=vmin, vmax=vmax, shading="auto", rasterized=True)
    ax.set_xlim(float(np.nanmin(lon)), float(np.nanmax(lon)))
    ax.set_ylim(float(np.nanmin(lat)), float(np.nanmax(lat)))
    fig.savefig(out, transparent=True, dpi=120, pad_inches=0)
    plt.close(fig)
    return float(np.nanmin(data)), float(np.nanmax(data))


def compute_echo_tops(refl: np.ndarray, height_km: np.ndarray, threshold: float) -> np.ndarray:
    good = refl >= threshold
    return np.max(np.where(good, height_km, 0.0), axis=0).astype(np.float32)


def compute_vil(refl: np.ndarray, height_m: np.ndarray) -> np.ndarray:
    # Approximate VIL from radar reflectivity; standard Z-R liquid-water relationship.
    zlin = np.power(10.0, np.clip(refl, -20, 80) / 10.0)
    z47 = np.power(np.maximum(zlin, 0.0), 4.0 / 7.0)
    dz = np.diff(height_m, axis=0)
    layer = 0.5 * (z47[:-1] + z47[1:]) * np.maximum(dz, 0.0)
    return (3.44e-6 * np.nansum(layer, axis=0)).astype(np.float32)


def read_records(files: list[Path], max_hours: float) -> list[tuple[Path, int, dt.datetime]]:
    records: list[tuple[Path, int, dt.datetime]] = []
    for file in files:
        try:
            with netCDF4.Dataset(file) as ds:
                count = len(ds.dimensions.get("Time", [])) or 1
                for ti in range(count):
                    records.append((file, ti, read_time(ds, ti)))
        except Exception as exc:
            print(f"[WARN] Falha lendo tempos de {file.name}: {exc}", file=sys.stderr)
    records.sort(key=lambda x: x[2])
    if not records:
        raise RuntimeError("Nenhum registro de tempo válido foi encontrado nos arquivos WRF.")
    base = records[0][2]
    records = [r for r in records if 0 <= (r[2] - base).total_seconds() / 3600.0 <= max_hours + 0.01]
    # Remove duplicated valid times (common in restart output) keeping the later file.
    dedup: dict[dt.datetime, tuple[Path, int, dt.datetime]] = {}
    for r in records:
        dedup[r[2]] = r
    return sorted(dedup.values(), key=lambda x: x[2])


def main() -> int:
    ap = argparse.ArgumentParser(description="Gera mapas WRF GIMET 2 km e perfis Skew-T a partir de wrfout reais.")
    ap.add_argument("--input", required=True, help="Arquivo wrfout_d01_* ou diretório contendo arquivos WRF.")
    ap.add_argument("--max-hours", type=int, default=48, choices=range(1, 49), help="Horizonte máximo da rodada (padrão: 48h).")
    ap.add_argument("--diagnostic-stride", type=int, default=8, help="Passo de amostragem para CAPE/SRH/STP (padrão: 8 pontos).")
    ap.add_argument("--sounding-stride", type=int, default=3, help="Passo de amostragem horizontal do banco Skew-T (padrão: 3 pontos).")
    ap.add_argument("--hail-variable", default=os.getenv("WRF_HAIL_ACCUM_VAR", "HAIL_ACCUM"), help="Variável WRF de acumulação de granizo em mm; padrão HAIL_ACCUM.")
    ap.add_argument("--clean", action="store_true", help="Apaga mapas e perfis antigos antes de publicar.")
    args = ap.parse_args()

    src = Path(args.input)
    if src.is_file():
        files = [src]
    elif src.is_dir():
        files = sorted(Path(p) for p in glob.glob(str(src / "wrfout_d01_*")))
        if not files:
            files = sorted(src.glob("*.nc"))
    else:
        files = [Path(p) for p in sorted(glob.glob(args.input))]
    files = [p for p in files if p.is_file()]
    if not files:
        ap.error("Nenhum arquivo NetCDF WRF encontrado em --input.")

    MAP_DIR.mkdir(parents=True, exist_ok=True)
    SOUNDING_DIR.mkdir(parents=True, exist_ok=True)
    if args.clean:
        for p in MAP_DIR.glob("*.png"): p.unlink()
        for p in SOUNDING_DIR.glob("*.npz"): p.unlink()

    records = read_records(files, args.max_hours)
    base_time = records[0][2]
    rain_history: list[tuple[float, np.ndarray]] = []
    hail_history: list[tuple[float, np.ndarray]] = []
    product_frames: dict[str, list[dict[str, Any]]] = {p["id"]: [] for p in PRODUCTS}
    domain = None
    all_hours: list[int] = []
    previous_rain: np.ndarray | None = None
    previous_hail: np.ndarray | None = None
    previous_hour: float | None = None
    first_shape = None

    for rec_i, (file, ti, valid_time) in enumerate(records):
        lead = (valid_time - base_time).total_seconds() / 3600.0
        lead_int = int(round(lead))
        if lead_int > args.max_hours:
            continue
        print(f"[{rec_i + 1}/{len(records)}] {file.name} time={valid_time.isoformat()} F{lead_int:03d}", flush=True)
        with netCDF4.Dataset(file) as ds:
            p, temp_k, qv, z, u, v = pressure_and_temperature(ds, ti)
            lat = field_at(ds, ("XLAT", "XLAT_M"), ti, True)
            lon = field_at(ds, ("XLONG", "XLONG_M"), ti, True)
            if lat.ndim == 3: lat = lat[0]
            if lon.ndim == 3: lon = lon[0]
            if domain is None:
                domain = parse_domain(ds, lat, lon)
                first_shape = lat.shape
            ny, nx = lat.shape
            # Normalize vertical wind to mass levels when W exists.
            w = field_at(ds, "W", ti)
            if w is not None and w.ndim == 3 and w.shape[0] == p.shape[0] + 1:
                w = destagger(w, 0)
            if w is not None and w.shape[0] != p.shape[0]:
                w = w[:p.shape[0]]

            refl3d = field_at(ds, ("REFL_10CM", "DBZ"), ti)
            mdbz = field_at(ds, ("MDBZ", "mdbz", "REFL_COMPOSITE"), ti)
            t2 = field_at(ds, "T2", ti)
            q2 = field_at(ds, "Q2", ti)
            u10 = field_at(ds, "U10", ti)
            v10 = field_at(ds, "V10", ti)
            rainc = field_at(ds, "RAINC", ti)
            rainnc = field_at(ds, "RAINNC", ti)
            rain = None
            if rainc is not None or rainnc is not None:
                rain = (np.zeros((ny, nx), dtype=np.float32) if rainc is None else rainc) + \
                       (np.zeros((ny, nx), dtype=np.float32) if rainnc is None else rainnc)
            if rain is not None:
                rain_history.append((lead, rain.copy()))
                rain_history = [(h, a) for h, a in rain_history if h >= lead - 25.0]
            hail = field_at(ds, args.hail_variable)
            if hail is not None:
                hail_history.append((lead, hail.copy()))
                hail_history = [(h, a) for h, a in hail_history if h >= lead - 25.0]

            temp_c3d = temp_k - 273.15
            td_c3d = dewpoint_from_q(qv, p)
            rh3d = relative_humidity(temp_k, td_c3d)
            z_km = z / 1000.0
            diag = metpy_diagnostics(p, temp_k, qv, z, u, v, max(1, args.diagnostic_stride))

            fields: dict[str, tuple[np.ndarray, str]] = {}
            styles: dict[str, str] = {}
            if refl3d is not None and refl3d.ndim == 3:
                fields["refl_native"] = (refl3d[0], "refl")
                composite = np.nanmax(refl3d, axis=0)
                if mdbz is not None:
                    composite = mdbz if mdbz.ndim == 2 else np.nanmax(mdbz, axis=0)
                fields["refl_composite"] = (composite, "refl")
                fields["refl_maxcol"] = (np.nanmax(refl3d, axis=0), "refl")
                for thr in (18, 30, 40, 50):
                    fields[f"echo_top_{thr}"] = (compute_echo_tops(refl3d, z_km, thr), "echo")
                fields["vil"] = (compute_vil(refl3d, z), "vil")
            for key in ("stp", "scp", "ehi", "srh01", "srh03", "cape", "mucape", "mlcape", "cin", "shear06", "lcl"):
                if key in diag:
                    fields[key if key not in ("shear06", "lcl") else ("shear_0_6" if key == "shear06" else "lcl")] = (diag[key], STYLE_KEY_FOR_DIAG[key])
            if "cape" in diag:
                fields["sbcape"] = (diag["cape"], "cape")
            if t2 is not None:
                t2c = t2 - 273.15 if np.nanmean(t2) > 150 else t2
                fields["temperature"] = (t2c, "temp")
                if q2 is not None:
                    p_sfc = field_at(ds, "PSFC", ti)
                    if p_sfc is None: p_sfc = np.nanmean(p, axis=0)
                    td2 = dewpoint_from_q(q2, p_sfc)
                    fields["dewpoint"] = (td2, "temp")
                    fields["relative_humidity"] = (relative_humidity(t2c + 273.15, td2), "humidity")
                    fields["humidity"] = ((np.maximum(q2, 0.0) / (1.0 + np.maximum(q2, 0.0))) * 1000.0, "specific_humidity")
            if u10 is not None and v10 is not None:
                speed10 = np.hypot(u10, v10)
                direction = wind_direction_from(u10, v10)
                fields["wind_speed_10m"] = (speed10, "wind")
                sectors = {
                    "nw": (292.5, 337.5), "ne": (22.5, 67.5), "se": (112.5, 157.5),
                    "sw": (202.5, 247.5), "w": (247.5, 292.5), "e": (67.5, 112.5),
                    "n": None, "s": (157.5, 202.5)
                }
                for sector, bounds in sectors.items():
                    if sector == "n": mask = (direction >= 337.5) | (direction < 22.5)
                    else: mask = (direction >= bounds[0]) & (direction < bounds[1])
                    fields[f"wind_direction_{sector}"] = (np.where(mask, speed10, np.nan), "wind")
            if w is not None:
                fields["updraft_max"] = (np.nanmax(np.maximum(w, 0.0), axis=0), "vertical")
                fields["downdraft_max"] = (np.nanmin(np.minimum(w, 0.0), axis=0), "vertical")
                rho = p / np.maximum(RD * temp_k * (1.0 + 0.61 * qv), 1.0)
                omega = -rho * G * w
                fields["omega"] = (np.nanmean(omega, axis=0), "omega")
            # Column-integrated precipitable water in mm (kg/m² ~= mm).
            dp = np.abs(np.diff(p, axis=0))
            qmid = 0.5 * (qv[:-1] + qv[1:])
            fields["precipitable_water"] = (np.nansum(qmid * dp / G, axis=0), "pw")
            for lev, pid in ((850, "temp_850"), (700, "temp_700"), (500, "temp_500"), (300, "temp_300")):
                fields[pid] = (interpolate_pressure(temp_c3d, p, lev), "temp")
            for lev, pid in ((850, "wind_ft_050"), (700, "wind_ft_100"), (500, "wind_ft_180"),
                             (400, "wind_ft_250"), (300, "wind_ft_300"), (250, "wind_ft_350")):
                uu = interpolate_pressure(u, p, lev)
                vv = interpolate_pressure(v, p, lev)
                fields[pid] = (np.hypot(uu, vv), "wind")

            if rain is not None:
                fields["rain_total"] = (rain, "precip")
                if previous_rain is not None and previous_hour is not None:
                    delta_h = max(lead - previous_hour, 1e-6)
                    fields["precip_rate"] = (np.maximum(rain - previous_rain, 0.0) / delta_h, "precip")
                for hours in range(2, 25, 2):
                    if hours == 24: pid = "precip_24h_max"
                    else: pid = f"precip_{hours}h"
                    earlier = [(h, a) for h, a in rain_history if abs(h - (lead - hours)) <= 0.51]
                    if earlier:
                        old = earlier[-1][1]
                        fields[pid] = (np.maximum(rain - old, 0.0), "precip")
            if hail is not None:
                fields["hail_accum"] = (hail, "hail")
                if previous_hail is not None:
                    fields["hail_24h"] = (np.maximum(hail - previous_hail, 0.0), "hail")
            # Optional storm/aviation diagnostics supplied by WRF or user extensions.
            up_heli = field_at(ds, ("UP_HELI_MAX", "UP_HELI"), ti)
            if up_heli is not None: fields["updraft_helicity"] = (up_heli, "vertical")

            # Save an interpolatable Skew-T profile subset for each forecast hour.
            ss = max(1, args.sounding_stride)
            np.savez_compressed(
                SOUNDING_DIR / f"profile_f{lead_int:03d}.npz",
                lat=lat[::ss, ::ss], lon=lon[::ss, ::ss],
                pressure_hpa=p[:, ::ss, ::ss] / 100.0,
                temperature_c=temp_c3d[:, ::ss, ::ss],
                dewpoint_c=td_c3d[:, ::ss, ::ss],
                height_m=z[:, ::ss, ::ss], u_ms=u[:, ::ss, ::ss], v_ms=v[:, ::ss, ::ss]
            )

            for pid, (field, stylekey) in fields.items():
                if field is None or np.ndim(field) != 2 or field.shape != lat.shape:
                    continue
                out = MAP_DIR / f"{pid}_f{lead_int:03d}.png"
                stats = make_overlay(field, lat, lon, out, stylekey)
                if stats is None:
                    continue
                meta = next((x for x in PRODUCTS if x["id"] == pid), None)
                if meta is None:
                    # Optional extras have a compact generated description below.
                    meta = {"id": pid, "name": pid.replace("_", " ").title(), "unit": "", "group": "Extras", "description": "Campo opcional disponibilizado pelo wrfout."}
                    PRODUCTS.append(meta)
                    product_frames.setdefault(pid, [])
                product_frames.setdefault(pid, []).append({
                    "hour": lead_int,
                    "valid_time": valid_time.replace(tzinfo=dt.timezone.utc).isoformat(),
                    "url": f"maps/latest/{pid}_f{lead_int:03d}.png",
                    "min": round(stats[0], 3), "max": round(stats[1], 3)
                })
            previous_rain = None if rain is None else rain.copy()
            previous_hail = None if hail is None else hail.copy()
            previous_hour = lead
        all_hours.append(lead_int)

    catalog = []
    for pmeta in PRODUCTS:
        pid = pmeta["id"]
        frames = sorted(product_frames.get(pid, []), key=lambda f: f["hour"])
        catalog.append({**pmeta, "available": bool(frames), "frame_count": len(frames), "frames": frames,
                        "unavailable_reason": None if frames else "Sem campo de origem suficiente nesta rodada; veja a descrição do produto."})

    manifest = {
        "schema_version": "1.0.0", "id": "wrf-gimet-2km-icon", "name": "WRF GIMET 2KM • ICON",
        "model": "WRF-ARW", "initial_conditions": "ICON (GRIB de entrada configurado fora deste portal)",
        "horizontal_resolution_km": (round((domain.get("dx", 0.0) + domain.get("dy", 0.0)) / 2000.0, 3)
                                     if domain and domain.get("dx") and domain.get("dy") else None),
        "target_horizontal_resolution_km": 2.0,
        "resolution_verified": bool(domain and abs(domain.get("dx", 0.0) - 2000.0) <= 1.0 and abs(domain.get("dy", 0.0) - 2000.0) <= 1.0),
        "forecast_length_hours": args.max_hours,
        "status": "ready" if any(p["available"] for p in catalog) else "partial",
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "run": base_time.replace(tzinfo=dt.timezone.utc).isoformat(), "domain": domain,
        "bounds": domain["bounds"] if domain else None,
        "forecast_hours": sorted(set(all_hours)), "products": catalog,
        "soundings": {"available": any(SOUNDING_DIR.glob("profile_f*.npz")), "url_pattern": "soundings/latest/profile_f{hour:03d}.npz", "horizontal_stride": args.sounding_stride},
        "quality_notes": [
            "STP, SCP, EHI, CAPE, MUCAPE, CINH e SRH são diagnósticos calculados a partir dos perfis WRF e dependem da qualidade dos campos de entrada.",
            "STP/SCP são índices ambientais, não probabilidades de tornado ou supercélula.",
            "VIL é estimado a partir da refletividade simulada.",
            "A resolução publicada é lida dos atributos DX/DY do wrfout; confira resolution_verified antes de tratar a rodada como 2 km.",
            "Granizo acumulado só é válido quando o usuário fornece uma variável de acumulação de granizo real em milímetros."
        ]
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Manifesto escrito: {MANIFEST_PATH}")
    print(f"Horas processadas: {manifest['forecast_hours']}")
    print(f"Produtos disponíveis: {sum(1 for p in catalog if p['available'])}/{len(catalog)}")
    return 0


STYLE_KEY_FOR_DIAG = {
    "stp": "stp", "scp": "scp", "ehi": "ehi", "srh01": "srh", "srh03": "srh",
    "cape": "cape", "mucape": "cape", "mlcape": "cape", "cin": "cin", "shear06": "shear", "lcl": "lcl"
}

if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except Exception as exc:
        print(f"ERRO: {exc}", file=sys.stderr)
        raise
