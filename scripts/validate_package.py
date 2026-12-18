#!/usr/bin/env python3
"""Quick consistency checks for the WRF GIMET web package."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
products = json.loads((root / "config" / "products.json").read_text(encoding="utf-8"))
required = {"refl_native", "refl_composite", "refl_maxcol", "stp", "scp", "ehi", "srh01", "cape", "sbcape", "mucape", "cin", "precip_2h", "precip_24h_max", "hail_accum", "hail_24h", "precipitable_water", "omega", "temperature", "wind_ft_050"}
ids = {p["id"] for p in products}
missing = sorted(required - ids)
assert not missing, f"Produtos principais ausentes: {missing}"
assert manifest["id"] == "wrf-gimet-2km-icon"
assert manifest["forecast_length_hours"] == 48
assert (root / "server.py").exists()
assert (root / "public" / "index.html").exists()
assert (root / "scripts" / "process_wrf.py").exists()
print(f"OK: {len(products)} produtos cadastrados; estrutura e manifesto válidos.")
