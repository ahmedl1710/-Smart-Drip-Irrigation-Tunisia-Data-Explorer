"use strict";

// ── Zone colours ──────────────────────────────────────────────────────────
const ZONE_COLOR = { north: "#27ae60", center: "#f39c12", south: "#e74c3c" };

// ── State ─────────────────────────────────────────────────────────────────
let selectedGov = null;
let lastRows    = [];
let dataTable   = null;

// ── Leaflet map ───────────────────────────────────────────────────────────
const map = L.map("map", { zoomControl: true }).setView([33.8, 9.5], 6);

L.tileLayer(
  "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
  {
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> ' +
      'contributors &copy; <a href="https://carto.com/">CARTO</a>',
    subdomains: "abcd",
    maxZoom: 19,
  }
).addTo(map);

// ── Load governorates from API ────────────────────────────────────────────
fetch("/api/governorates")
  .then((r) => r.json())
  .then((govs) => {
    govs.forEach((gov) => {
      const marker = L.circleMarker([gov.lat, gov.lon], markerStyle(gov.zone)).addTo(map);

      marker.bindTooltip(gov.name, {
        direction: "top",
        className: "gov-tooltip",
        offset: [0, -8],
      });

      marker.on("mouseover", function () {
        if (gov !== selectedGov) this.setStyle({ radius: 10, fillOpacity: 1 });
      });
      marker.on("mouseout", function () {
        if (gov !== selectedGov) this.setStyle(markerStyle(gov.zone));
      });
      marker.on("click", () => selectGovernorate(gov, marker));

      gov._marker = marker;
    });
    window._govs = govs;
  })
  .catch((err) => console.error("Failed to load governorates:", err));

// ── Marker style helpers ──────────────────────────────────────────────────
function markerStyle(zone) {
  return {
    radius: 8,
    color: "#fff",
    weight: 2,
    fillColor: ZONE_COLOR[zone] || "#888",
    fillOpacity: 0.85,
  };
}

function selectedStyle() {
  return { radius: 13, color: "#fff", weight: 3, fillColor: "#1565c0", fillOpacity: 0.95 };
}

// ── Select a governorate ──────────────────────────────────────────────────
function selectGovernorate(gov, marker) {
  // Reset previous selection
  if (selectedGov && selectedGov._marker) {
    selectedGov._marker.setStyle(markerStyle(selectedGov.zone));
  }

  selectedGov = gov;
  marker.setStyle(selectedStyle());
  marker.bringToFront();

  // Update info card
  const nameEl   = document.getElementById("region-name");
  const coordEl  = document.getElementById("region-coords");
  const badgeEl  = document.getElementById("zone-badge");
  nameEl.textContent  = gov.name;
  coordEl.textContent = `lat: ${gov.lat}  •  lon: ${gov.lon}`;

  const zoneLabel = gov.zone.charAt(0).toUpperCase() + gov.zone.slice(1);
  badgeEl.textContent = zoneLabel;
  badgeEl.className   = "badge ms-auto " + {
    south: "bg-danger", center: "bg-warning text-dark", north: "bg-success",
  }[gov.zone];

  show("region-card");
  show("params-card");
  hide("placeholder");
  hide("error-alert");
  clearTable();
}

// ── Fetch data ────────────────────────────────────────────────────────────
document.getElementById("btn-fetch").addEventListener("click", fetchData);

async function fetchData() {
  if (!selectedGov) return;

  const start = document.getElementById("start-date").value;
  const end   = document.getElementById("end-date").value;
  const plant = document.getElementById("plant-type").value;
  const soil  = document.getElementById("soil-type").value;

  showLoading(true);
  hide("error-alert");
  clearTable();

  try {
    const resp = await fetch("/api/fetch-region", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        lat:        selectedGov.lat,
        lon:        selectedGov.lon,
        name:       selectedGov.name,
        start_date: start,
        end_date:   end,
        plant_type: plant,
        soil_type:  soil,
      }),
    });
    const data = await resp.json();

    if (!resp.ok || data.error) {
      showError(data.error || `HTTP ${resp.status}`);
      return;
    }

    lastRows = data.rows;
    renderStats(data.rows);
    renderTable(data.rows);
  } catch (err) {
    showError("Network error: " + err.message);
  } finally {
    showLoading(false);
  }
}

// ── Render stats ──────────────────────────────────────────────────────────
function renderStats(rows) {
  if (!rows.length) return;

  const waters   = rows.map((r) => r.water_liters_per_day);
  const tmaxArr  = rows.map((r) => r.temperature_max);
  const tminArr  = rows.map((r) => r.temperature_min);
  const avg      = waters.reduce((a, b) => a + b, 0) / waters.length;

  document.getElementById("stat-rows").textContent      = rows.length.toLocaleString();
  document.getElementById("stat-avg-water").textContent = avg.toFixed(1) + " L";
  document.getElementById("stat-max-temp").textContent  = Math.max(...tmaxArr).toFixed(1) + "°";
  document.getElementById("stat-min-temp").textContent  = Math.min(...tminArr).toFixed(1) + "°";

  show("stats-row");
}

// ── Render table ──────────────────────────────────────────────────────────
const COLUMNS = [
  { title: "Date",         data: "date" },
  { title: "Location",     data: "location" },
  { title: "T Max °C",     data: "temperature_max" },
  { title: "T Min °C",     data: "temperature_min" },
  { title: "Humidity %",   data: "humidity" },
  { title: "Wind km/h",    data: "wind_speed",     defaultContent: "—" },
  { title: "Solar MJ/m²",  data: "solar_radiation", defaultContent: "—" },
  {
    title: "Soil Type",
    data:  "soil_type",
    render: (s) => `<span class="badge ${soilBadge(s)}">${s.replace("_", " ")}</span>`,
  },
  { title: "Moisture %",   data: "soil_moisture" },
  { title: "Plant",        data: "plant_type" },
  { title: "Stage",        data: "plant_age_stage" },
  {
    title:  "Water (L)",
    data:   "water_liters_per_day",
    render: (v) => `<span class="water-cell">${v}</span>`,
  },
  { title: "Freq/day",     data: "irrigation_frequency" },
  {
    title:  "Irr. Time",
    data:   "irrigation_time",
    render: (t) =>
      `<span class="badge ${t === "both" ? "bg-warning text-dark" : "bg-info text-dark"}">${t}</span>`,
  },
];

function renderTable(rows) {
  document.getElementById("table-title").textContent =
    `${selectedGov.name} — ${rows.length.toLocaleString()} records`;

  if (dataTable) {
    dataTable.destroy();
    dataTable = null;
  }
  // Clear old tbody contents
  $("#data-table tbody").empty();

  dataTable = $("#data-table").DataTable({
    data:       rows,
    columns:    COLUMNS,
    pageLength: 25,
    scrollX:    true,
    scrollY:    "320px",
    scrollCollapse: true,
    language: {
      search:    "Filter:",
      lengthMenu: "Show _MENU_ rows",
    },
    order: [[0, "asc"]],
  });

  show("table-container");
}

function soilBadge(soil) {
  return soil === "sandy"      ? "bg-warning text-dark"
       : soil === "loamy_sand" ? "bg-secondary"
                               : "bg-light text-dark border";
}

// ── Clear table ───────────────────────────────────────────────────────────
function clearTable() {
  hide("table-container");
  hide("stats-row");
  if (dataTable) { dataTable.destroy(); dataTable = null; }
  lastRows = [];
}

// ── Export CSV (client-side) ──────────────────────────────────────────────
document.getElementById("btn-export-csv").addEventListener("click", () => {
  if (!lastRows.length) return;
  const fname = `irrigation_${selectedGov.name}_${Date.now()}.csv`;
  downloadCSV(lastRows, fname);
  showToast(`Exported ${lastRows.length.toLocaleString()} rows to ${fname}`);
});

function downloadCSV(rows, filename) {
  const headers = Object.keys(rows[0]);
  const lines = [
    headers.join(","),
    ...rows.map((r) =>
      headers
        .map((h) => {
          const v = r[h] == null ? "" : String(r[h]);
          return v.includes(",") || v.includes('"') ? `"${v.replace(/"/g, '""')}"` : v;
        })
        .join(",")
    ),
  ];
  const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
  const url  = URL.createObjectURL(blob);
  const a    = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}

// ── Append to main dataset ────────────────────────────────────────────────
document.getElementById("btn-append-main").addEventListener("click", appendToMain);

async function appendToMain() {
  if (!lastRows.length) return;
  const btn = document.getElementById("btn-append-main");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span>Appending…';

  try {
    const resp = await fetch("/api/append-csv", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({ rows: lastRows }),
    });
    const data = await resp.json();
    if (data.error) throw new Error(data.error);
    btn.innerHTML = `<i class="bi bi-check-circle me-1"></i>Appended`;
    btn.classList.replace("btn-outline-primary", "btn-success");
    showToast(`${lastRows.length.toLocaleString()} rows appended — dataset now has ${data.total_rows.toLocaleString()} rows`);
  } catch (err) {
    showError("Append failed: " + err.message);
    btn.disabled = false;
    btn.innerHTML = '<i class="bi bi-plus-circle me-1"></i>Append to Main Dataset';
  }
}

// ── UI helpers ────────────────────────────────────────────────────────────
function show(id) { document.getElementById(id).classList.remove("d-none"); }
function hide(id) { document.getElementById(id).classList.add("d-none"); }

function showLoading(on) {
  on ? show("loading") : hide("loading");
  document.getElementById("btn-fetch").disabled = on;
}

function showError(msg) {
  document.getElementById("error-msg").textContent = msg;
  show("error-alert");
}

function showToast(msg) {
  document.getElementById("toast-msg").textContent = msg;
  const el = document.getElementById("toast-success");
  bootstrap.Toast.getOrCreateInstance(el, { delay: 4000 }).show();
}
