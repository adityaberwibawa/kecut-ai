import os
import time
import pandas as pd
import streamlit as st

LOG_FILE = "log_demo_kecutai.csv"
REFRESH_DTK = 2

LABEL_MAP = {
    0: "L0 — Tahan (Optimal)",
    1: "L1 — Siram Atas Ringan (6 dtk)",
    2: "L2 — Siram Atas Intensif (14 dtk)",
    3: "L3 — Siram Bawah (10 dtk)",
}

st.set_page_config(page_title="KECUT.AI Dashboard", layout="wide")
st.title("KECUT.AI — Monitoring Irigasi Terasering")

auto_refresh = st.sidebar.toggle("Auto-refresh", value=True)
if not os.path.exists(LOG_FILE):
    st.warning(f"File `{LOG_FILE}` belum ada. Jalankan `4_inferensi_mqtt_kecutai.py` terlebih dahulu.")
    st.stop()

df = pd.read_csv(LOG_FILE)
if df.empty:
    st.info("Menunggu data masuk dari sensor...")
    if auto_refresh:
        time.sleep(REFRESH_DTK)
        st.rerun()
    st.stop()

# Baris terakhir yang valid (bukan REJECT kosong)
valid_df = df.dropna(subset=["soil_atas", "soil_bawah"])
latest = valid_df.iloc[-1] if not valid_df.empty else df.iloc[-1]
pred = int(latest["pred_label"]) if pd.notna(latest["pred_label"]) else 0

# Kartu Metrik Sensor
c1, c2, c3, c4 = st.columns(4)
c1.metric("Soil Atas", f"{latest['soil_atas']:.1f}%" if pd.notna(latest["soil_atas"]) else "-")
c2.metric(
    "Soil Bawah",
    f"{latest['soil_bawah']:.1f}%" if pd.notna(latest["soil_bawah"]) else "-",
    delta=f"{latest['delta_rh_bawah']:+.1f}% (Δ30s)" if pd.notna(latest["delta_rh_bawah"]) else None,
)
c3.metric("Suhu / RH Udara", f"{latest['suhu']:.1f}°C / {latest['rh_udara']:.1f}%" if pd.notna(latest["suhu"]) else "-")
c4.metric("Cahaya (LDR)", f"{latest['cahaya']:.0f}%" if pd.notna(latest["cahaya"]) else "-")

# Status Model & Pompa
s1, s2, s3 = st.columns([2, 1, 1])
s1.info(f"**Prediksi:** {LABEL_MAP.get(pred, f'L{pred}')} ({latest['confidence_pct']:.1f}%)")
s2.success(f"**Status:** {latest['status']}")
s3.warning(f"**Aksi:** {latest['aksi_nama']} ({int(latest['durasi_dtk'])} dtk)")

# Grafik Tren Kelembapan Tanah (100 data terakhir)
st.subheader("Tren Kelembapan Tanah (100 Pembacaan Terakhir)")
if not valid_df.empty:
    chart_df = valid_df.tail(100).set_index("timestamp")[["soil_atas", "soil_bawah"]]
    st.line_chart(chart_df, height=300)

# Log Terbaru
st.subheader("Log Inferensi Terbaru")
st.dataframe(df.tail(15).iloc[::-1], use_container_width=True, hide_index=True)

if auto_refresh:
    time.sleep(REFRESH_DTK)
    st.rerun()