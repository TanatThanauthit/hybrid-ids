import sys
import os
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

import streamlit as st
import pandas as pd
import plotly.express as px
from streamlit_autorefresh import st_autorefresh
from src.db_manager import init_db, fetch_incidents, fetch_stats_summary

st.set_page_config(page_title="Hybrid IDS (Live)", layout="wide", page_icon="🛡️")
init_db()

# 🌟 สั่งให้ Dashboard อัปเดตตัวเองทุกๆ 2,000 มิลลิวินาที (2 วินาที)
count = st_autorefresh(interval=2000, limit=None, key="ids_autorefresh")

st.title("🛡️ Hybrid Intrusion Detection System (Near Real-time)")
st.caption(f"Random Forest + Isolation Forest | CICIDS2017 | อัปเดตล่าสุด: {pd.Timestamp.now().strftime('%H:%M:%S')}")

# --- KPI Cards ---
summary = fetch_stats_summary()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Total Flows", f"{summary['total']:,}")
c2.metric("Normal", f"{summary['normal']:,}")
c3.metric("Known Attack", f"{summary['known']:,}")
c4.metric("Unknown Attack", f"{summary['unknown']:,}")

st.divider()

# --- Charts & Logs ---
incidents = pd.DataFrame(fetch_incidents(limit=500))

if not incidents.empty:
    col1, col2 = st.columns(2)

    with col1:
        st.subheader("Risk Level Distribution")
        fig = px.pie(incidents, names="risk_level",
                     color="risk_level",
                     color_discrete_map={"Low": "#2ecc71",
                                          "Medium": "#f39c12",
                                          "High": "#e74c3c"})
        st.plotly_chart(fig, use_container_width=True)

    with col2:
        st.subheader("Attack Type Breakdown")
        attack_counts = incidents["attack_type"].fillna("Normal").value_counts().reset_index()
        attack_counts.columns = ["Attack Type", "Count"]
        fig = px.bar(attack_counts, x="Attack Type", y="Count", color="Attack Type")
        st.plotly_chart(fig, use_container_width=True)

    st.divider()
    st.subheader("📋 Incident Logs (Live)")
    risk_filter = st.selectbox("Filter by Risk", ["ทั้งหมด", "Low", "Medium", "High"])
    filtered_incidents = incidents.copy()
    if risk_filter != "ทั้งหมด":
        filtered_incidents = filtered_incidents[filtered_incidents["risk_level"] == risk_filter]
    
    st.dataframe(filtered_incidents, use_container_width=True, hide_index=True)
else:
    st.info("ยังไม่มีข้อมูล — กำลังรอ Simulation...")