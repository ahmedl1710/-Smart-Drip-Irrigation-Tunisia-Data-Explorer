import pandas as pd

df = pd.read_csv("irrigation_dataset.csv")
df["month"] = pd.to_datetime(df["date"]).dt.month

print("=== COLUMNS ===")
print(list(df.columns))

print("\n=== FIRST 3 ROWS ===")
print(df.head(3).to_string())

print("\n=== NULL COUNT ===")
print(df.isnull().sum())

# Summer palm year_1 sandy — literature target: 20-30 L
sp = df[
    (df["month"].isin([6, 7, 8, 9])) &
    (df["plant_type"] == "palm") &
    (df["plant_age_stage"] == "year_1") &
    (df["soil_type"] == "sandy")
]
print("\n=== SUMMER | Palm year_1 | Sandy (target 20-30 L) ===")
print(sp["water_liters_per_day"].describe().round(2))

# Summer olive year_1 sandy — target 10-15 L
so = df[
    (df["month"].isin([6, 7, 8, 9])) &
    (df["plant_type"] == "olive") &
    (df["plant_age_stage"] == "year_1") &
    (df["soil_type"] == "sandy")
]
print("\n=== SUMMER | Olive year_1 | Sandy (target 10-15 L) ===")
print(so["water_liters_per_day"].describe().round(2))

print("\n=== IRRIGATION FREQUENCY ===")
print(df["irrigation_frequency"].value_counts())

print("\n=== IRRIGATION TIME ===")
print(df["irrigation_time"].value_counts())

print("\nTotal rows:", len(df))
print("Date range:", df["date"].min(), "to", df["date"].max())
