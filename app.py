"""EcoRoute dashboard (Streamlit). Semua data titik, volume, dan fasilitas adalah SIMULASI."""
import json
from pathlib import Path

import pandas as pd
import pydeck as pdk
import streamlit as st

st.set_page_config(page_title="EcoRoute dashboard", page_icon="🚛", layout="wide")

DATA = Path(__file__).parent / "data"
FACILITY = {"latitude": -6.94024, "longitude": 107.65366}  # simulasi
BASEMAP = "https://basemaps.cartocdn.com/gl/positron-gl-style/style.json"
PRIORITY_COLOR = {"High": [214, 39, 40], "Medium": [230, 180, 30], "Low": [60, 200, 150]}
BLUE, ORANGE = [43, 89, 166], [201, 98, 10]


def read_csv(path):
    try:
        df = pd.read_csv(path, sep=None, engine="python", dtype=str, encoding="utf-8-sig")
    except UnicodeDecodeError:
        df = pd.read_csv(path, sep=None, engine="python", dtype=str, encoding="cp1252")
    df.columns = [c.strip() for c in df.columns]
    for c in df.columns:
        try:
            df[c] = pd.to_numeric(df[c].str.replace(",", ".", regex=False))
        except (ValueError, AttributeError):
            pass
    return df


@st.cache_data
def load_all():
    points = read_csv(DATA / "collection_points.csv")
    kpi = read_csv(DATA / "kpi.csv")
    routes = json.loads((DATA / "routes_comparison.geojson").read_text(encoding="utf-8"))
    boundary = json.loads((DATA / "kiaracondong_boundary.geojson").read_text(encoding="utf-8"))
    boundary["features"] = [f for f in boundary["features"]
                            if f["geometry"]["type"] in ("Polygon", "MultiPolygon")]
    return points, kpi, routes, boundary


def flatten(coords):
    if coords and isinstance(coords[0], (int, float)):
        yield coords
    else:
        for c in coords:
            yield from flatten(c)


points, kpi, routes, boundary = load_all()
points["color"] = points["priority_level"].map(PRIORITY_COLOR).apply(
    lambda c: c if isinstance(c, list) else [120, 120, 120])

xs, ys = zip(*[p[:2] for f in boundary["features"] for p in flatten(f["geometry"]["coordinates"])])
CENTER = ((min(ys) + max(ys)) / 2, (min(xs) + max(xs)) / 2)

scenarios = sorted({f["properties"]["scenario"] for f in routes["features"]})
opt_key = next((s for s in scenarios if any(k in s.lower() for k in ("sesudah", "optim"))), scenarios[-1])
base_options = [s for s in scenarios if s != opt_key]
default_base = next((i for i, s in enumerate(base_options) if any(k in s.lower() for k in ("sapuan", "sweep"))), 0)

st.title("EcoRoute: route optimization results")
st.caption("Kiaracondong, Bandung. Collection points, volumes, and the transfer station are simulated; "
           "the road network is from OpenStreetMap.")

with st.sidebar:
    st.header("Compare")
    base_key = st.selectbox("Baseline", base_options, index=default_base)
    show_points = st.checkbox("Show collection points", value=True)

is_sweep = any(k in base_key.lower() for k in ("sapuan", "sweep"))
b, o = kpi.iloc[1 if is_sweep else 0], kpi.iloc[2]
base_label = "Sweep route (baseline)" if is_sweep else "Random order (upper bound)"

# ---- KPI ----
saved = lambda col: b[col] - o[col]
c1, c2, c3, c4 = st.columns(4)
c1.metric("Distance reduction", f"{(1 - o['jarak_km'] / b['jarak_km']) * 100:.1f}%",
          f"-{saved('jarak_km'):.1f} km", delta_color="inverse")
c2.metric("Fuel saved", f"{saved('bbm_liter'):.1f} L")
c3.metric("CO₂ saved", f"{saved('co2_kg'):.1f} kg")
c4.metric("Fuel cost saved", f"Rp {saved('biaya_rp'):,.0f}")
st.caption("Fuel, CO₂, and cost are calculated from distance with fixed factors, so they change by the "
           "same percentage as distance. They are impact estimates, not separate findings.")

# ---- Maps ----
def deck(scenario, color):
    feats = [f for f in routes["features"] if f["properties"]["scenario"] == scenario]
    layers = [
        pdk.Layer("GeoJsonLayer", boundary, stroked=True, filled=True,
                  get_fill_color=[141, 181, 150, 60], get_line_color=[40, 90, 60, 220], line_width_min_pixels=2),
        pdk.Layer("GeoJsonLayer", {"type": "FeatureCollection", "features": feats},
                  get_line_color=color, line_width_min_pixels=3),
    ]
    if show_points:
        layers.append(pdk.Layer("ScatterplotLayer", points, get_position="[longitude, latitude]",
                                get_fill_color="color", get_radius=35, pickable=True,
                                stroked=True, get_line_color=[255, 255, 255], line_width_min_pixels=1))
    layers.append(pdk.Layer("ScatterplotLayer", pd.DataFrame([FACILITY]), get_position="[longitude, latitude]",
                            get_fill_color=[20, 20, 20], get_radius=70, stroked=True,
                            get_line_color=[255, 215, 0], line_width_min_pixels=3))
    return pdk.Deck(layers=layers, map_style=BASEMAP,
                    initial_view_state=pdk.ViewState(latitude=CENTER[0], longitude=CENTER[1], zoom=12.2),
                    tooltip={"text": "{point_id}: {waste_volume_kg} kg, {priority_level}"})


left, right = st.columns(2)
with left:
    st.subheader(f"Before: {base_label}")
    st.caption(f"{int(b['jumlah_trip'])} trips, {b['jarak_km']:.1f} km")
    st.pydeck_chart(deck(base_key, BLUE), height=520)
with right:
    st.subheader("After: Optimized route")
    st.caption(f"{int(o['jumlah_trip'])} trips, {o['jarak_km']:.1f} km")
    st.pydeck_chart(deck(opt_key, ORANGE), height=520)
st.caption("Black dot with gold ring: simulated transfer station. Dots: collection points by priority "
           "(red high, yellow medium, green low).")

# ---- Charts and table ----
st.subheader("Scenario comparison")
names = ["Random order", "Sweep route", "Optimized"]
table = kpi.iloc[:3].copy()
table.insert(0, "Scenario", names)
cols = {"jumlah_trip": "Trips", "jarak_km": "Distance (km)", "bbm_liter": "Fuel (L)",
        "co2_kg": "CO₂ (kg)", "biaya_rp": "Fuel cost (Rp)"}
table = table.drop(columns=["skenario"], errors="ignore").rename(columns=cols)
st.bar_chart(table.set_index("Scenario")["Distance (km)"], horizontal=True)
st.dataframe(table.set_index("Scenario"))

with st.expander("Assumptions and limits"):
    st.markdown(
        "- 30 simulated collection points, one vehicle type with 1,000 kg capacity.\n"
        "- Fuel efficiency 5 km/L, 2.68 kg CO₂ per litre, fuel price Rp 6,800 per litre (assumption).\n"
        "- The sweep baseline needs 6 trips and the optimized plan 5, so part of the saving comes from load packing.\n"
        "- One-way streets follow OpenStreetMap tags that were not verified in the field.\n"
        "- Results describe potential savings in a simulation, not measured operations.\n\n"
        "Road network © OpenStreetMap contributors.")
