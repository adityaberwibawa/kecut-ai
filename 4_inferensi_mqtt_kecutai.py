import csv
import json
import math
import os
import time
from collections import deque
from datetime import datetime

import joblib
import paho.mqtt.client as mqtt
import pandas as pd

# ==========================================================
# KONFIGURASI (SUDAH SINKRON DENGAN KODE ESP32)
# ==========================================================
MODEL_PATH = "model_rf_kecutai.pkl"
LOG_FILE = "log_demo_kecutai.csv"

MQTT_BROKER = "broker.hivemq.com"
MQTT_PORT = 1883
MQTT_USER = ""
MQTT_PASS = ""

TOPIC_SENSOR = "umm/kecutai_lokal_01/sensor"
TOPIC_AKSI = "umm/kecutai_lokal_01/aksi"

FITUR = ["soil_atas", "soil_bawah", "delta_rh_bawah", "suhu", "rh_udara", "cahaya"]
FITUR_DARI_ESP = ["soil_atas", "soil_bawah", "suhu", "rh_udara", "cahaya"]

AKSI_MAP = {
    0: {"nama": "TAHAN",         "zona": "none",  "durasi_dtk": 0,  "jeda_resapan_dtk": 0},
    1: {"nama": "ATAS_RINGAN",   "zona": "atas",  "durasi_dtk": 6,  "jeda_resapan_dtk": 10},
    2: {"nama": "ATAS_INTENSIF", "zona": "atas",  "durasi_dtk": 14, "jeda_resapan_dtk": 15},
    3: {"nama": "SIRAM_BAWAH",   "zona": "bawah", "durasi_dtk": 10, "jeda_resapan_dtk": 12},
}

GAP_RESET_DETIK = 5.0
DEBOUNCE_COUNT = 3


# ==========================================================
# ENGINE INFERENSI + PENGAMAN RELAY
# ==========================================================
class KecutAIEngine:
    def __init__(self, model_path: str, log_file: str):
        self.model = joblib.load(model_path)
        self.log_file = log_file
        self.buf_bawah = deque(maxlen=30)
        self.last_rx_ts = None
        self.cooldown_until = 0.0
        self.streak_label = 0
        self.streak_count = 0
        self._init_log()

    def _init_log(self):
        if not os.path.exists(self.log_file):
            with open(self.log_file, "w", newline="", encoding="utf-8") as f:
                csv.writer(f).writerow([
                    "timestamp", *FITUR, "pred_label", "confidence_pct",
                    "status", "aksi_nama", "zona", "durasi_dtk",
                ])

    def _validasi(self, data):
        if not isinstance(data, dict):
            return None, "payload_bukan_objek"

        vals = {}
        for k in FITUR_DARI_ESP:
            if k not in data:
                return None, f"key_hilang:{k}"
            try:
                v = float(data[k])
            except (TypeError, ValueError):
                return None, f"bukan_angka:{k}"
            if math.isnan(v) or math.isinf(v):
                return None, f"nan_inf:{k}"
            vals[k] = v

        for k in ["soil_atas", "soil_bawah", "rh_udara", "cahaya"]:
            if not (0.0 <= vals[k] <= 100.0):
                return None, f"out_of_range:{k}={vals[k]}"
        if not (0.0 <= vals["suhu"] <= 60.0):
            return None, f"out_of_range:suhu={vals['suhu']}"
        return vals, None

    def proses(self, payload_dict) -> dict:
        now = time.monotonic()
        ts_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

        vals, err = self._validasi(payload_dict)
        if err is not None:
            self.streak_label, self.streak_count = 0, 0
            status = f"REJECT:{err}"
            self._catat(ts_str, None, 0, 0.0, status, AKSI_MAP[0])
            return {"ok": False, "cmd": None, "status": status, "row": None, "pred": 0, "conf": 0.0}

        if self.last_rx_ts is not None and (now - self.last_rx_ts) > GAP_RESET_DETIK:
            self.buf_bawah.clear()
        self.last_rx_ts = now

        delta_bawah = round(vals["soil_bawah"] - self.buf_bawah[0], 2) if self.buf_bawah else 0.0
        self.buf_bawah.append(vals["soil_bawah"])

        row = {
            "soil_atas": vals["soil_atas"],
            "soil_bawah": vals["soil_bawah"],
            "delta_rh_bawah": delta_bawah,
            "suhu": vals["suhu"],
            "rh_udara": vals["rh_udara"],
            "cahaya": vals["cahaya"],
        }
        X_in = pd.DataFrame([row], columns=FITUR)
        pred = int(self.model.predict(X_in)[0])
        conf = float(self.model.predict_proba(X_in)[0][pred]) * 100.0

        if now < self.cooldown_until:
            sisa = round(self.cooldown_until - now, 1)
            self.streak_label, self.streak_count = 0, 0
            status = f"COOLDOWN:{sisa}s"
            self._catat(ts_str, row, pred, conf, status, AKSI_MAP[0])
            return {"ok": True, "cmd": None, "status": status, "row": row, "pred": pred, "conf": conf}

        if pred == self.streak_label:
            self.streak_count += 1
        else:
            self.streak_label = pred
            self.streak_count = 1

        if pred == 0:
            self._catat(ts_str, row, pred, conf, "TAHAN", AKSI_MAP[0])
            return {"ok": True, "cmd": None, "status": "TAHAN", "row": row, "pred": pred, "conf": conf}

        if self.streak_count < DEBOUNCE_COUNT:
            status = f"DEBOUNCE:{self.streak_count}/{DEBOUNCE_COUNT}"
            self._catat(ts_str, row, pred, conf, status, AKSI_MAP[0])
            return {"ok": True, "cmd": None, "status": status, "row": row, "pred": pred, "conf": conf}

        aksi = AKSI_MAP[pred]
        cmd = {
            "label": pred,
            "aksi": aksi["nama"],
            "zona": aksi["zona"],
            "durasi_dtk": aksi["durasi_dtk"],
            "confidence": round(conf, 1),
            "ts": ts_str,
        }
        self.cooldown_until = now + aksi["durasi_dtk"] + aksi["jeda_resapan_dtk"]
        self.streak_label, self.streak_count = 0, 0
        self._catat(ts_str, row, pred, conf, "PUBLISH", aksi)
        return {"ok": True, "cmd": cmd, "status": "PUBLISH", "row": row, "pred": pred, "conf": conf}

    def _catat(self, ts_str, row, pred, conf, status, aksi):
        vals = [row[k] for k in FITUR] if row else [""] * len(FITUR)
        with open(self.log_file, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([
                ts_str, *vals, pred, round(conf, 1),
                status, aksi["nama"], aksi["zona"], aksi["durasi_dtk"],
            ])


# ==========================================================
# CALLBACK MQTT (KOMPATIBEL paho-mqtt v1 & v2)
# ==========================================================
engine = KecutAIEngine(MODEL_PATH, LOG_FILE)


def on_connect(client, userdata, flags, reason_code, properties=None):
    rc = reason_code.value if hasattr(reason_code, "value") else reason_code
    if rc == 0:
        print(f"[MQTT] Terhubung ke {MQTT_BROKER}:{MQTT_PORT} | Subscribe: {TOPIC_SENSOR}")
        client.subscribe(TOPIC_SENSOR)
    else:
        print(f"[MQTT] Gagal terhubung, kode: {reason_code}")


def on_message(client, userdata, msg):
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        print(f"[ERR] Payload bukan JSON valid: {e}")
        return

    res = engine.proses(payload)
    if not res["ok"]:
        print(f"[SKIP] {res['status']}")
        return

    if payload.get("dht_ok", 1) in (0, False):
        print("[WARN] DHT22 gagal baca (dht_ok=0), prediksi pakai suhu/RH terakhir.")

    r = res["row"]
    raw_info = ""
    if "raw_atas" in payload and "raw_bawah" in payload and "raw_ldr" in payload:
        raw_info = f" | raw=({payload['raw_atas']},{payload['raw_bawah']},{payload['raw_ldr']})"

    print(
        f"A={r['soil_atas']:5.1f}% | B={r['soil_bawah']:5.1f}% (d={r['delta_rh_bawah']:+5.1f}) | "
        f"T={r['suhu']:4.1f}C RH={r['rh_udara']:4.1f}% L={r['cahaya']:5.1f}%{raw_info} -> "
        f"L{res['pred']} ({res['conf']:5.1f}%) [{res['status']}]"
    )
    if res["cmd"] is not None:
        client.publish(TOPIC_AKSI, json.dumps(res["cmd"]), qos=1)
        print(f"  >>> PUBLISH {TOPIC_AKSI}: {res['cmd']}")


def main():
    if hasattr(mqtt, "CallbackAPIVersion"):
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    else:
        client = mqtt.Client()

    if MQTT_USER:
        client.username_pw_set(MQTT_USER, MQTT_PASS)

    client.reconnect_delay_set(min_delay=1, max_delay=10)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    print(f"[START] KECUT.AI Inferensi Aktif | Log: {LOG_FILE} | Ctrl+C untuk berhenti")
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\n[STOP] Inferensi dihentikan.")
        client.disconnect()


if __name__ == "__main__":
    main()