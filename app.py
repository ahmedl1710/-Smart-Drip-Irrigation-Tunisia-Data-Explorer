#!/usr/bin/env python3
"""
Smart Drip Irrigation — Web Data Explorer
Flask backend: fetches ERA5-Land weather from Open-Meteo,
applies the irrigation formula, and serves results as JSON.

Formula: W = 0.3·T_max − 0.2·H + Sf
"""

import os
import warnings

import numpy as np
import pandas as pd
import requests as http
from flask import Flask, jsonify, render_template, request

warnings.filterwarnings("ignore")

app = Flask(__name__)
np.random.seed(42)

# ─────────────────────────────────────────────────────────────────────────────
# CONSTANTS
# ─────────────────────────────────────────────────────────────────────────────

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
CSV_PATH = os.path.join(os.path.dirname(__file__), "irrigation_dataset.csv")

GOVERNORATES = [
    {"name": "Tunis",       "lat": 36.82, "lon": 10.17, "zone": "north"},
    {"name": "Ariana",      "lat": 36.86, "lon": 10.19, "zone": "north"},
    {"name": "Ben Arous",   "lat": 36.75, "lon": 10.23, "zone": "north"},
    {"name": "Manouba",     "lat": 36.81, "lon": 10.10, "zone": "north"},
    {"name": "Nabeul",      "lat": 36.45, "lon": 10.73, "zone": "north"},
    {"name": "Zaghouan",    "lat": 36.40, "lon": 10.14, "zone": "north"},
    {"name": "Bizerte",     "lat": 37.27, "lon":  9.87, "zone": "north"},
    {"name": "Béja",        "lat": 36.73, "lon":  9.18, "zone": "north"},
    {"name": "Jendouba",    "lat": 36.50, "lon":  8.78, "zone": "north"},
    {"name": "Le Kef",      "lat": 36.18, "lon":  8.71, "zone": "center"},
    {"name": "Siliana",     "lat": 36.08, "lon":  9.37, "zone": "center"},
    {"name": "Kairouan",    "lat": 35.67, "lon": 10.10, "zone": "center"},
    {"name": "Kasserine",   "lat": 35.17, "lon":  8.83, "zone": "center"},
    {"name": "Sidi Bouzid", "lat": 35.03, "lon":  9.49, "zone": "center"},
    {"name": "Sousse",      "lat": 35.83, "lon": 10.63, "zone": "center"},
    {"name": "Monastir",    "lat": 35.78, "lon": 10.83, "zone": "center"},
    {"name": "Mahdia",      "lat": 35.50, "lon": 11.06, "zone": "center"},
    {"name": "Sfax",        "lat": 34.74, "lon": 10.76, "zone": "south"},
    {"name": "Gafsa",       "lat": 34.42, "lon":  8.78, "zone": "south"},
    {"name": "Tozeur",      "lat": 33.92, "lon":  8.13, "zone": "south"},
    {"name": "Kébili",      "lat": 33.70, "lon":  8.97, "zone": "south"},
    {"name": "Gabès",       "lat": 33.88, "lon": 10.10, "zone": "south"},
    {"name": "Médenine",    "lat": 33.35, "lon": 10.50, "zone": "south"},
    {"name": "Tataouine",   "lat": 32.93, "lon": 10.45, "zone": "south"},
]

SOIL = {
    "sandy":      {"sf": 10, "mu":  8, "sigma": 2},
    "loamy_sand": {"sf":  7, "mu": 12, "sigma": 2},
    "sandy_loam": {"sf":  5, "mu": 16, "sigma": 2},
}

PLANTS = {
    ("palm",  "year_1"):      {"scale": 1.45, "w_min":  8, "w_max": 32, "fs": 2, "fw": 1},
    ("palm",  "established"): {"scale": 0.95, "w_min":  5, "w_max": 22, "fs": 2, "fw": 1},
    ("olive", "year_1"):      {"scale": 0.80, "w_min":  4, "w_max": 16, "fs": 2, "fw": 1},
    ("olive", "established"): {"scale": 0.55, "w_min":  2, "w_max": 11, "fs": 1, "fw": 1},
}

HUMIDITY_NORMALS = {
    1: 68, 2: 63, 3: 55, 4: 48, 5: 40, 6: 30,
    7: 24, 8: 24, 9: 34, 10: 49, 11: 59, 12: 67,
}

VALID_PLANTS = {"both", "palm", "olive"}
VALID_SOILS  = {"all"} | set(SOIL.keys())

# ─────────────────────────────────────────────────────────────────────────────
# IRRIGATION HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _water_need(T: float, H: float, Sf: int, plant: str, stage: str) -> float:
    info = PLANTS[(plant, stage)]
    W = float(np.clip(
        (0.3 * T - 0.2 * H + Sf) * info["scale"],
        info["w_min"] * 0.5,
        info["w_max"] * 1.15,
    ))
    W += float(np.random.normal(0, 0.5))
    return max(0.5, round(W, 2))


def _irr_frequency(plant: str, stage: str, month: int) -> int:
    return PLANTS[(plant, stage)]["fs"] if month in (5, 6, 7, 8, 9) \
        else PLANTS[(plant, stage)]["fw"]


def _irr_time(month: int, freq: int) -> str:
    return "both" if (month in (4, 5, 6, 7, 8, 9, 10) and freq >= 2) else "morning"


def _apply_humidity_fallback(wx: pd.DataFrame) -> pd.DataFrame:
    for col in ("relative_humidity_2m_max", "relative_humidity_2m_min"):
        if col not in wx.columns:
            wx[col] = np.nan
    miss = wx["relative_humidity_2m_max"].isna()
    if miss.any():
        base = wx.loc[miss, "date"].dt.month.map(HUMIDITY_NORMALS).values
        n = int(miss.sum())
        wx.loc[miss, "relative_humidity_2m_max"] = base + np.random.normal(0, 3, n)
        wx.loc[miss, "relative_humidity_2m_min"] = base - 15 + np.random.normal(0, 3, n)
    return wx.ffill().bfill().dropna(subset=["temperature_2m_max", "temperature_2m_min"])


# ─────────────────────────────────────────────────────────────────────────────
# ROUTES
# ─────────────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/governorates")
def api_governorates():
    return jsonify(GOVERNORATES)


@app.route("/api/fetch-region", methods=["POST"])
def api_fetch_region():
    body = request.get_json(force=True)
    if not body or not all(k in body for k in ("lat", "lon", "name")):
        return jsonify({"error": "lat, lon and name are required"}), 400

    try:
        lat  = float(body["lat"])
        lon  = float(body["lon"])
    except (TypeError, ValueError):
        return jsonify({"error": "lat and lon must be numbers"}), 400

    name         = str(body["name"])[:100]
    start        = str(body.get("start_date", "2024-01-01"))[:10]
    end          = str(body.get("end_date",   "2024-12-31"))[:10]
    plant_filter = str(body.get("plant_type", "both"))
    soil_filter  = str(body.get("soil_type",  "all"))

    if plant_filter not in VALID_PLANTS:
        plant_filter = "both"
    if soil_filter not in VALID_SOILS:
        soil_filter = "all"

    # Fetch from Open-Meteo
    params = {
        "latitude":   lat,
        "longitude":  lon,
        "start_date": start,
        "end_date":   end,
        "daily":      ",".join([
            "temperature_2m_max", "temperature_2m_min",
            "relative_humidity_2m_max", "relative_humidity_2m_min",
            "wind_speed_10m_max", "shortwave_radiation_sum",
            "et0_fao_evapotranspiration",
        ]),
        "timezone": "Africa/Tunis",
    }

    try:
        resp = http.get(ARCHIVE_URL, params=params, timeout=120)
        resp.raise_for_status()
        raw = resp.json()
    except http.exceptions.Timeout:
        return jsonify({"error": "Weather API timed out — try a shorter date range"}), 504
    except http.exceptions.HTTPError as exc:
        return jsonify({"error": f"Weather API HTTP error: {exc}"}), 502
    except Exception as exc:
        return jsonify({"error": f"Unexpected error: {exc}"}), 500

    if "daily" not in raw:
        return jsonify({"error": "No daily data returned by the API"}), 500

    wx = pd.DataFrame(raw["daily"])
    wx.rename(columns={"time": "date"}, inplace=True)
    wx["date"] = pd.to_datetime(wx["date"])
    wx = _apply_humidity_fallback(wx)

    plants = ["palm", "olive"] if plant_filter == "both" else [plant_filter]
    soils  = list(SOIL.keys())  if soil_filter  == "all"  else [soil_filter]

    records = []
    for _, row in wx.iterrows():
        dt    = row["date"]
        T_max = float(row["temperature_2m_max"])
        T_min = float(row["temperature_2m_min"])
        H     = float((row["relative_humidity_2m_max"] + row["relative_humidity_2m_min"]) / 2)
        wind  = row.get("wind_speed_10m_max")
        sol   = row.get("shortwave_radiation_sum")
        m     = int(dt.month)

        for plant in plants:
            for stage in ("year_1", "established"):
                for soil in soils:
                    sp    = SOIL[soil]
                    moist = float(np.clip(np.random.normal(sp["mu"], sp["sigma"]), 2.0, 35.0))
                    W     = _water_need(T_max, H, sp["sf"], plant, stage)
                    freq  = _irr_frequency(plant, stage, m)
                    ttime = _irr_time(m, freq)
                    records.append({
                        "date":                  dt.strftime("%Y-%m-%d"),
                        "location":              name,
                        "temperature_max":        round(T_max, 1),
                        "temperature_min":        round(T_min, 1),
                        "humidity":              round(H, 1),
                        "wind_speed":            round(float(wind), 1) if pd.notna(wind) else None,
                        "solar_radiation":       round(float(sol),  2) if pd.notna(sol)  else None,
                        "soil_type":             soil,
                        "soil_moisture":         round(moist, 1),
                        "plant_type":            plant,
                        "plant_age_stage":       stage,
                        "water_liters_per_day":  W,
                        "irrigation_frequency":  freq,
                        "irrigation_time":       ttime,
                    })

    return jsonify({"rows": records, "count": len(records), "location": name})


@app.route("/api/append-csv", methods=["POST"])
def api_append_csv():
    body = request.get_json(force=True)
    if not body or "rows" not in body:
        return jsonify({"error": "No rows provided"}), 400

    rows = body["rows"]
    if not isinstance(rows, list) or not rows:
        return jsonify({"error": "rows must be a non-empty list"}), 400

    try:
        new_df = pd.DataFrame(rows)
        if os.path.exists(CSV_PATH):
            existing = pd.read_csv(CSV_PATH)
            combined = pd.concat([existing, new_df], ignore_index=True)
        else:
            combined = new_df
        combined.to_csv(CSV_PATH, index=False)
        return jsonify({"total_rows": len(combined)})
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


if __name__ == "__main__":
    app.run(debug=True, port=5000)
