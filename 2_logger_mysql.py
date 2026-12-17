import csv
import json
import threading
from collections import deque
from datetime import datetime
import paho.mqtt.client as mqtt
import pymysql

BROKER = "broker.hivemq.com"
TOPIC = "umm/kecutai_lokal_01/sensor"

MYSQL_HOST = "127.0.0.1"
MYSQL_PORT = 3306
MYSQL_USER = "root"
MYSQL_PASS = ""  # Default Laragon kosong
MYSQL_DB = "kecutai_db"

CSV_FILE = "dataset_kecutai.csv"
lock = threading.Lock()


def init_db():
    conn_init = pymysql.connect(
        host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER,
        password=MYSQL_PASS, charset="utf8mb4",
    )
    with conn_init.cursor() as cur:
        cur.execute(f"CREATE DATABASE IF NOT EXISTS `{MYSQL_DB}`")
    conn_init.commit()
    conn_init.close()

    conn = pymysql.connect(
        host=MYSQL_HOST, port=MYSQL_PORT, user=MYSQL_USER,
        password=MYSQL_PASS, database=MYSQL_DB,
        charset="utf8mb4", autocommit=False,
    )
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS sensor_data (
                id INT AUTO_INCREMENT PRIMARY KEY,
                session_id INT NOT NULL,
                timestamp DATETIME NOT NULL,
                soil_atas DOUBLE NOT NULL,
                soil_bawah DOUBLE NOT NULL,
                delta_rh_bawah DOUBLE NOT NULL,
                suhu DOUBLE NOT NULL,
                rh_udara DOUBLE NOT NULL,
                cahaya DOUBLE NOT NULL,
                raw_atas INT NOT NULL,
                raw_bawah INT NOT NULL,
                raw_ldr INT NOT NULL,
                label INT NOT NULL
            )
        """)
    conn.commit()
    return conn


conn = init_db()

with lock:
    with conn.cursor() as cur:
        cur.execute("SELECT MAX(session_id) FROM sensor_data")
        row_max = cur.fetchone()[0]
session_id = 1 if row_max is None else int(row_max) + 1

riwayat_bawah = deque(maxlen=30)  # 30 sampel x 1 dtk = jendela 30 dtk
is_recording = False
label_aktif = 0
stop_flag = False


def pastikan_koneksi():
    conn.ping(reconnect=True)


def tampilkan_status():
    with lock:
        pastikan_koneksi()
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM sensor_data")
            total = cur.fetchone()[0]
            cur.execute("SELECT label, COUNT(*) FROM sensor_data GROUP BY label ORDER BY label")
            per_label = dict(cur.fetchall())
            cur.execute("SELECT session_id, COUNT(*) FROM sensor_data GROUP BY session_id ORDER BY session_id")
            per_sesi = dict(cur.fetchall())

    print(f"\n--- STATUS MYSQL ({MYSQL_DB}.sensor_data) ---")
    print(f"Total tersimpan : {total} baris")
    print(f"Per Label       : {per_label}")
    print(f"Per Sesi        : {per_sesi}")
    print(f"Posisi aktif    : Sesi {session_id} | {'REKAM L' + str(label_aktif) if is_recording else 'PAUSE'}\n")


def hapus_terakhir(n=10):
    with lock:
        pastikan_koneksi()
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id FROM sensor_data WHERE session_id = %s ORDER BY id DESC LIMIT %s",
                (session_id, n),
            )
            rows = cur.fetchall()
            if not rows:
                print(">>> Belum ada data di sesi ini untuk dihapus.")
                return
            ids = [r[0] for r in rows]
            placeholders = ",".join(["%s"] * len(ids))
            cur.execute(f"DELETE FROM sensor_data WHERE id IN ({placeholders})", tuple(ids))
        conn.commit()
    print(f">>> {len(ids)} baris terakhir di Sesi {session_id} dihapus.")


def export_csv():
    with lock:
        pastikan_koneksi()
        with conn.cursor() as cur:
            cur.execute("""
                SELECT timestamp, session_id, soil_atas, soil_bawah, delta_rh_bawah,
                       suhu, rh_udara, cahaya, label
                FROM sensor_data
                ORDER BY id ASC
            """)
            rows = cur.fetchall()

    with open(CSV_FILE, mode="w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow([
            "timestamp", "session_id", "soil_atas", "soil_bawah", "delta_rh_bawah",
            "suhu", "rh_udara", "cahaya", "label"
        ])
        writer.writerows(rows)
    print(f">>> Ekspor selesai: {len(rows)} baris disimpan ke '{CSV_FILE}'.")


def input_thread(client):
    global is_recording, label_aktif, session_id, stop_flag
    print("\n=== KONTROL TERMINAL ===")
    print("  0 / 1 / 2 / 3  : Mulai / ganti REKAM ke kelas tersebut")
    print("  p              : PAUSE (sensor live tetap tampil, tidak masuk MySQL)")
    print("  s              : SESI BARU + reset Δ (wajib habis tukar sensor / cabut ESP32)")
    print("  u / u 20       : Undo 10 (atau N) baris terakhir di sesi aktif")
    print("  status         : Cek jumlah baris per kelas & sesi")
    print("  e              : Ekspor CSV sekarang")
    print("  q              : Ekspor CSV & keluar\n")

    while not stop_flag:
        try:
            cmd = input().strip().lower()
        except EOFError:
            break

        if cmd in ["0", "1", "2", "3"]:
            with lock:
                label_aktif = int(cmd)
                is_recording = True
            print(f">>> [REKAM AKTIF] Sesi {session_id} | Label = {label_aktif}")
        elif cmd == "p":
            with lock:
                is_recording = False
            print(">>> [PAUSE] Aman buat nyiram / tukar sensor / cabut ESP32.")
        elif cmd == "s":
            with lock:
                is_recording = False
                session_id += 1
                riwayat_bawah.clear()
            print(f">>> [SESI BARU] Masuk Sesi {session_id} (PAUSE, riwayat Δ direset).")
        elif cmd == "u":
            hapus_terakhir(10)
        elif cmd.startswith("u ") and cmd.split()[1].isdigit():
            hapus_terakhir(int(cmd.split()[1]))
        elif cmd == "status":
            tampilkan_status()
        elif cmd == "e":
            export_csv()
        elif cmd == "q":
            stop_flag = True
            client.disconnect()
            break
        else:
            print(">>> Perintah: 0/1/2/3, p, s, u, status, e, atau q.")


def on_connect(client, userdata, flags, reason_code, properties=None):
    print(f"Terhubung ke {BROKER} | Topik: {TOPIC}")
    client.subscribe(TOPIC)


def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode())
        if int(data.get("dht_ok", 1)) == 0:
            print("[SKIP] DHT22 gagal terbaca (cek kabel D4).")
            return

        soil_atas = float(data["soil_atas"])
        soil_bawah = float(data["soil_bawah"])
        suhu = float(data["suhu"])
        rh_udara = float(data["rh_udara"])
        cahaya = float(data["cahaya"])
        raw_atas = int(data.get("raw_atas", 0))
        raw_bawah = int(data.get("raw_bawah", 0))
        raw_ldr = int(data.get("raw_ldr", 0))

        with lock:
            delta_rh_bawah = round(soil_bawah - riwayat_bawah[0], 2) if riwayat_bawah else 0.0
            riwayat_bawah.append(soil_bawah)

            if is_recording:
                pastikan_koneksi()
                waktu = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO sensor_data (
                            session_id, timestamp, soil_atas, soil_bawah, delta_rh_bawah,
                            suhu, rh_udara, cahaya, raw_atas, raw_bawah, raw_ldr, label
                        ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """, (
                        session_id, waktu, soil_atas, soil_bawah, delta_rh_bawah,
                        suhu, rh_udara, cahaya, raw_atas, raw_bawah, raw_ldr, label_aktif
                    ))
                    cur.execute("SELECT COUNT(*) FROM sensor_data")
                    total = cur.fetchone()[0]
                conn.commit()
                status_txt = f"REKAM L{label_aktif} [#{total:03d}]"
                raw_info = ""
            else:
                status_txt = "PAUSE       "
                raw_info = f" | raw(A:{raw_atas} B:{raw_bawah} L:{raw_ldr})"

        print(
            f"[S{session_id} | {status_txt}] Atas:{soil_atas:5.1f}% | "
            f"Bawah:{soil_bawah:5.1f}% (Δ:{delta_rh_bawah:+5.1f}) | "
            f"T:{suhu:4.1f}°C | RH:{rh_udara:4.1f}% | Cahaya:{cahaya:5.1f}%{raw_info}"
        )
    except Exception as e:
        print("Error data masuk:", e)


try:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
except AttributeError:
    client = mqtt.Client()

client.on_connect = on_connect
client.on_message = on_message

tampilkan_status()
threading.Thread(target=input_thread, args=(client,), daemon=True).start()

try:
    client.connect(BROKER, 1883, 60)
    client.loop_forever()
except KeyboardInterrupt:
    print("\nDihentikan dengan Ctrl+C.")
finally:
    export_csv()
    conn.close()