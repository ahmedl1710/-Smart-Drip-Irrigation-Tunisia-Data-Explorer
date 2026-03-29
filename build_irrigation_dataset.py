#!/usr/bin/env python3
"""
=====================================================================
Smart Drip Irrigation Dataset Builder
Desert / Saharan Climate — Southern Tunisia
Crops : Date Palm (Phoenix dactylifera) & Olive (Olea europaea)
=====================================================================
Formula  : W = 0.3·T_max − 0.2·H + Sf  (litres / plant / day)
Source 1 : Open-Meteo Archive API — ERA5-Land reanalysis 2020-2024
           https://open-meteo.com
Source 2 : FAO crop coefficients (Kc) for date palm & olive
           https://www.fao.org/land-water/databases-and-software/cropwat/en/
Source 3 : Scientific literature irrigation benchmarks
           Palm  year-1: 20-30 L/day × 2/day
           Olive year-1: 10-15 L/day × 1-2/day
           Established : reduce 30-50 %
=====================================================================
Output   : irrigation_dataset.csv  (≥ 500 rows, typically ~65 000)
"""

import time
import warnings
import numpy as np
import pandas as pd
import requests

warnings.filterwarnings("ignore")
np.random.seed(42)

# ─────────────────────────────────────────────────────────────────────────────
# CONFIGURATION
# ─────────────────────────────────────────────────────────────────────────────

# Three representative arid/Saharan stations in southern Tunisia
LOCATIONS: dict[str, tuple[float, float]] = {
    "Gabes":     (33.88, 10.10),
    "Tataouine": (32.93, 10.45),
    "Kebili":    (33.70,  8.97),
}

START_DATE = "2020-01-01"
END_DATE   = "2024-12-31"

# Climatological monthly mean relative-humidity (%) for southern Tunisia
# Used as fallback if the ERA5 archive does not return hourly humidity fields
HUMIDITY_NORMALS: dict[int, float] = {
    1: 68, 2: 63, 3: 55, 4: 48, 5: 40, 6: 30,
    7: 24, 8: 24, 9: 34, 10: 49, 11: 59, 12: 67,
}

# ── Soil types ────────────────────────────────────────────────────────────────
# sf      : soil factor used directly in the irrigation formula
# mu/sigma: soil-moisture (%) distribution (Gaussian)
SOIL: dict[str, dict] = {
    "sandy":      {"sf": 10, "mu": 8,  "sigma": 2},
    "loamy_sand": {"sf":  7, "mu": 12, "sigma": 2},
    "sandy_loam": {"sf":  5, "mu": 16, "sigma": 2},
}

# ── Plant parameters ──────────────────────────────────────────────────────────
# scale  : applied to raw W so the output matches literature benchmarks
#          ERA5-Land T_max for Saharan Tunisia peaks ~40-42 °C in summer;
#          W_raw ≈ 18 L → scale 1.45 maps this to ~26 L (lit. target 20-30 L).
# w_min  : hard lower bound (litres) — used for clip floor
# w_max  : hard upper bound (litres)
# fs / fw: irrigation frequency (times/day) in summer / winter
PLANTS: dict[tuple[str, str], dict] = {
    ("palm",  "year_1"):      {"scale": 1.45, "w_min":  8, "w_max": 32, "fs": 2, "fw": 1},
    ("palm",  "established"): {"scale": 0.95, "w_min":  5, "w_max": 22, "fs": 2, "fw": 1},
    ("olive", "year_1"):      {"scale": 0.80, "w_min":  4, "w_max": 16, "fs": 2, "fw": 1},
    ("olive", "established"): {"scale": 0.55, "w_min":  2, "w_max": 11, "fs": 1, "fw": 1},
}

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"

# ─────────────────────────────────────────────────────────────────────────────
# WEATHER DATA FROM OPEN-METEO
# ─────────────────────────────────────────────────────────────────────────────

def fetch_weather(lat: float, lon: float) -> pd.DataFrame:
    """
    Download daily aggregated weather from Open-Meteo Archive (ERA5-Land).
    Variables requested:
        temperature_2m_max / min     — °C
        relative_humidity_2m_max/min — %
        wind_speed_10m_max           — km/h
        shortwave_radiation_sum      — MJ/m²
        et0_fao_evapotranspiration   — mm (FAO-56 Penman-Monteith ETo)
    """
    daily_vars = [
        "temperature_2m_max",
        "temperature_2m_min",
        "relative_humidity_2m_max",
        "relative_humidity_2m_min",
        "wind_speed_10m_max",
        "shortwave_radiation_sum",
        "et0_fao_evapotranspiration",
    ]
    params = {
        "latitude":   lat,
        "longitude":  lon,
        "start_date": START_DATE,
        "end_date":   END_DATE,
        "daily":      ",".join(daily_vars),
        "timezone":   "Africa/Tunis",
    }
    resp = requests.get(ARCHIVE_URL, params=params, timeout=120)
    resp.raise_for_status()
    raw = resp.json()

    if "daily" not in raw:
        raise ValueError(f"Unexpected API response: {list(raw.keys())}")

    df = pd.DataFrame(raw["daily"])
    df.rename(columns={"time": "date"}, inplace=True)
    df["date"] = pd.to_datetime(df["date"])
    return df


def apply_fallbacks(df: pd.DataFrame) -> pd.DataFrame:
    """
    Fill missing or NaN climate values:
      • Humidity → monthly climatological normals ± small noise
      • Other columns → forward-fill then back-fill
    Returns a clean DataFrame with no NaN in key columns.
    """
    df = df.copy()

    # ── Humidity fallback ──
    month_series = df["date"].dt.month
    for col in ("relative_humidity_2m_max", "relative_humidity_2m_min"):
        if col not in df.columns:
            df[col] = np.nan
    rh_missing = df["relative_humidity_2m_max"].isna()
    if rh_missing.any():
        base_rh = month_series[rh_missing].map(HUMIDITY_NORMALS)
        df.loc[rh_missing, "relative_humidity_2m_max"] = base_rh + np.random.normal(0, 3, rh_missing.sum())
        df.loc[rh_missing, "relative_humidity_2m_min"] = base_rh - 15 + np.random.normal(0, 3, rh_missing.sum())

    rh_min_missing = df["relative_humidity_2m_min"].isna()
    if rh_min_missing.any():
        df.loc[rh_min_missing, "relative_humidity_2m_min"] = (
            df.loc[rh_min_missing, "relative_humidity_2m_max"] - 15
        )

    # ── Generic forward/back-fill for remaining NaN ──
    df = df.ffill().bfill()

    # ── Drop rows where temperature is still NaN (unusable) ──
    df = df.dropna(subset=["temperature_2m_max", "temperature_2m_min"])
    return df


# ─────────────────────────────────────────────────────────────────────────────
# IRRIGATION DECISION LOGIC
# ─────────────────────────────────────────────────────────────────────────────

def water_need(T: float, H: float, Sf: float,
               plant: str, stage: str) -> float:
    """
    Core irrigation formula:  W_raw = 0.3·T − 0.2·H + Sf
    Then scale to plant-specific literature range and add Gaussian noise
    to simulate natural variability (± 0.5 L).
    """
    W_raw = 0.3 * T - 0.2 * H + Sf          # thesis formula (litres)
    info  = PLANTS[(plant, stage)]
    W     = W_raw * info["scale"]
    W     = np.clip(W, info["w_min"] * 0.5, info["w_max"] * 1.15)
    W    += np.random.normal(0, 0.5)         # realistic noise
    return max(0.5, round(float(W), 2))


def irr_frequency(plant: str, stage: str, month: int) -> int:
    """
    Irrigation frequency (times / day).
    Summer months (May-Sept): higher frequency for young plants.
    """
    info = PLANTS[(plant, stage)]
    return info["fs"] if month in (5, 6, 7, 8, 9) else info["fw"]


def irr_time(month: int, freq: int) -> str:
    """
    Optimal irrigation window.
    Peak summer → avoid noon heat → both morning & evening.
    Shoulder / winter → morning only (or single session).
    """
    if month in (6, 7, 8):          # peak summer
        return "both" if freq >= 2 else "morning"
    elif month in (4, 5, 9, 10):    # shoulder seasons
        return "both" if freq >= 2 else "morning"
    else:                            # winter
        return "morning"


# ─────────────────────────────────────────────────────────────────────────────
# DATASET CONSTRUCTION
# ─────────────────────────────────────────────────────────────────────────────

def build_dataset() -> pd.DataFrame:
    records: list[dict] = []

    for loc_name, (lat, lon) in LOCATIONS.items():
        print(f"\n  [{loc_name}]  lat={lat}, lon={lon}")
        print(f"   Requesting Open-Meteo ERA5-Land  {START_DATE} → {END_DATE} …")

        try:
            wx = fetch_weather(lat, lon)
        except requests.HTTPError as exc:
            print(f"   HTTP error: {exc}  — skipping location.")
            continue
        except Exception as exc:
            print(f"   Unexpected error: {exc}  — skipping location.")
            continue

        wx = apply_fallbacks(wx)
        print(f"   Received {len(wx):,} daily records after cleaning.")
        time.sleep(0.8)   # polite rate-limiting

        for _, row in wx.iterrows():
            dt    = row["date"]
            T_max = float(row["temperature_2m_max"])
            T_min = float(row["temperature_2m_min"])
            H     = float(
                (row["relative_humidity_2m_max"] + row["relative_humidity_2m_min"]) / 2
            )
            wind  = row.get("wind_speed_10m_max")
            sol   = row.get("shortwave_radiation_sum")
            m     = int(dt.month)

            for plant in ("palm", "olive"):
                for stage in ("year_1", "established"):
                    for soil_name, soil_props in SOIL.items():

                        # Soil moisture: Gaussian around type-specific mean
                        moisture = float(np.clip(
                            np.random.normal(soil_props["mu"], soil_props["sigma"]),
                            2.0, 35.0
                        ))

                        W    = water_need(T_max, H, soil_props["sf"], plant, stage)
                        freq = irr_frequency(plant, stage, m)
                        t    = irr_time(m, freq)

                        records.append({
                            "date":                  dt.strftime("%Y-%m-%d"),
                            "location":              loc_name,
                            "temperature_max":        round(T_max, 1),
                            "temperature_min":        round(T_min, 1),
                            "humidity":              round(H, 1),
                            "wind_speed":            round(float(wind), 1)
                                                       if pd.notna(wind) else None,
                            "solar_radiation":       round(float(sol), 2)
                                                       if pd.notna(sol)  else None,
                            "soil_type":             soil_name,
                            "soil_moisture":         round(moisture, 1),
                            "plant_type":            plant,
                            "plant_age_stage":       stage,
                            "water_liters_per_day":  W,
                            "irrigation_frequency":  freq,
                            "irrigation_time":       t,
                        })

    df = pd.DataFrame(records)
    return df


# ─────────────────────────────────────────────────────────────────────────────
# ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    print("=" * 65)
    print("  Smart Drip Irrigation — Training Dataset Builder")
    print("  Region : Southern Tunisia (Gabès / Tataouine / Kébili)")
    print("  Formula: W = 0.3·T − 0.2·H + Sf")
    print("=" * 65)

    df = build_dataset()

    if df.empty:
        print("\nERROR: No records generated. Check API connectivity.")
        return

    # ── Summary statistics ──────────────────────────────────────────────────
    print(f"\n{'─'*65}")
    print(f"  Total rows        : {len(df):,}")
    print(f"  Date range        : {df['date'].min()}  →  {df['date'].max()}")
    print(f"  Plant types       : {sorted(df['plant_type'].unique())}")
    print(f"  Growth stages     : {sorted(df['plant_age_stage'].unique())}")
    print(f"  Soil types        : {sorted(df['soil_type'].unique())}")
    print(f"  Irrigation times  : {sorted(df['irrigation_time'].unique())}")

    print(f"\n  Water need (L/plant/day) — mean ± std:")
    summary = (
        df.groupby(["plant_type", "plant_age_stage", "soil_type"])
          ["water_liters_per_day"]
          .agg(mean="mean", std="std", min="min", max="max")
          .round(2)
    )
    print(summary.to_string())

    # ── Season coverage check ────────────────────────────────────────────────
    df["_month"] = pd.to_datetime(df["date"]).dt.month
    summer = df[df["_month"].isin([6, 7, 8, 9])]
    winter = df[df["_month"].isin([12, 1, 2])]
    print(f"\n  Summer rows (Jun-Sep) : {len(summer):,}")
    print(f"  Winter rows (Dec-Feb) : {len(winter):,}")
    df.drop(columns=["_month"], inplace=True)

    # ── Save ─────────────────────────────────────────────────────────────────
    out_path = "irrigation_dataset.csv"
    df.to_csv(out_path, index=False)
    print(f"\n  Dataset saved → {out_path}")
    print("=" * 65)


if __name__ == "__main__":
    main()
