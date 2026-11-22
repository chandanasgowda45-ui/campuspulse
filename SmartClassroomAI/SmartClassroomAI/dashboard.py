"""Streamlit dashboard.  Run:  streamlit run dashboard.py"""
import json
import os

import pandas as pd
import plotly.express as px
import streamlit as st

from config import settings as S
from decision import energy_estimate

st.set_page_config(page_title="Smart Classroom AI", layout="wide")
st.title("Smart Classroom Energy Monitoring")
st.caption("AI-based occupancy and potential energy-waste monitoring. "
           "Estimates only - not verified electrical measurements.")

if st.sidebar.button("Refresh"):
    st.rerun()
auto = st.sidebar.checkbox("Auto-refresh every 5 s", value=False)

# ---- Live status ----
st.subheader("Live status")
if os.path.exists(S.STATUS_JSON):
    with open(S.STATUS_JSON) as f:
        stt = json.load(f)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Room", stt["room"])
    c2.metric("People", stt["people"])
    c3.metric("Occupancy", stt["occupancy"])
    c4.metric("Empty for", f'{stt["empty_seconds"]} s')
    d1, d2, d3 = st.columns(3)
    d1.metric("Decision", stt["decision"])
    d2.metric("Lights (visual)", stt["lights"])
    d3.metric("Fans (visual)", stt["fans"])
    st.caption(f'Last update: {stt["time"]}')
else:
    st.info("Start main.py first - no live status yet.")

# ---- Alerts ----
st.subheader("Alerts")
if os.path.exists(S.ALERTS_CSV) and os.path.getsize(S.ALERTS_CSV) > 0:
    alerts = pd.read_csv(S.ALERTS_CSV)
    if alerts.empty:
        st.success("No alerts recorded.")
    else:
        st.dataframe(alerts.sort_values("timestamp", ascending=False))
else:
    st.success("No alerts recorded.")

# ---- Energy estimate ----
st.subheader("Estimated potential wastage")
st.caption("Theoretical estimate from nameplate ratings x the hours you enter below.")
cols = st.columns(len(S.APPLIANCES))
hours = {}
for col, name in zip(cols, S.APPLIANCES):
    hours[name] = col.number_input(f"{name}: hours ON unnecessarily",
                                   min_value=0.0, value=0.0, step=0.25)
kwh, cost, per = energy_estimate(S.APPLIANCES, hours, S.TARIFF_PER_UNIT)
m1, m2 = st.columns(2)
m1.metric("Estimated energy", f"{kwh} kWh")
m2.metric("Illustrative cost", f"Rs {cost}")

# ---- History ----
st.subheader("Event history")
if os.path.exists(S.EVENTS_CSV) and os.path.getsize(S.EVENTS_CSV) > 0:
    df = pd.read_csv(S.EVENTS_CSV)
    if not df.empty:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
        st.dataframe(df.sort_values("timestamp", ascending=False))
        st.plotly_chart(px.line(df, x="timestamp", y="people_count", markers=True,
                                title="Detected people over time"))
        st.plotly_chart(px.histogram(df, x="decision", color="decision",
                                     title="Decision distribution"))
else:
    st.info("Waiting for classroom data.")

if auto:
    import time
    time.sleep(5)
    st.rerun()
