# KECUT.AI — Sistem Irigasi Presisi Multi-Zona Terasering (IoT & Machine Learning)

**KECUT.AI** (*Kinetic Elevation & Citrus Underground Telemetry*) adalah sistem irigasi otomatis berbasis siklus tertutup (*closed-loop*) untuk kebun jeruk berundak (terasering) 2 tingkat. Sistem ini menggunakan **ESP32**, sensor lingkungan, **MQTT**, dan model **Random Forest Classifier** untuk membedakan kebutuhan air di teras atas dan teras bawah sekaligus mendeteksi rembesan gravitasi (`delta_rh_bawah`).

## 1. Fitur Utama

* **Kendali *Closed-Loop* Multi-Zona:** Memprediksi 4 kelas aksi (`L0`–`L3`) dan mengendalikan 2 pompa DC secara independen melalui relay 2-channel.

* **Deteksi Rembesan Gravitasi:** Menggunakan fitur `delta_rh_bawah` (perubahan kelembapan tanah teras bawah selama jendela 30 sampel / \~30 detik) untuk mencegah *overwatering* di teras bawah.

* **Pengaman Relay & *Watchdog*:** Dilengkapi *sanity check* input, *debounce* (3 prediksi berturut-turut), *cooldown* jeda resapan, larangan 2 pompa menyala bersamaan, dan *watchdog* keras maksimal 20 detik di ESP32.

* **Monitoring *Real-Time*:** Dilengkapi *dashboard* lokal berbasis **Streamlit** yang membaca log inferensi langsung dari `log_demo_kecutai.csv`.

## 2. Arsitektur Sistem

```
[Sensor: 2x Soil Moisture, DHT22, LDR]
                 │
                 ▼
            [ESP32 DevKit V1] ◄─── (Aksi: L0–L3 via Relay) ───┐
                 │                                              │
                 ▼ (MQTT Publish: 1 detik)                      │
      broker.hivemq.com:1883                                    │
  topik: umm/kecutai_lokal_01/sensor                            │
                 │                                              │
                 ▼                                              │
   [4_inferensi_mqtt_kecutai.py]                                │
   (Random Forest + Debounce + Cooldown)                        │
                 │                                              │
                 ├──► (MQTT Publish: umm/kecutai_lokal_01/aksi)─┘
                 │
                 ▼
       [log_demo_kecutai.csv] ──► [dashboard.py (Streamlit)]

```

## 3. Struktur File Proyek

| Nama File | Fungsi |
| ----- | ----- |
| `1_rekam_sensor_kecutai.ino` | Firmware perekaman: publish pembacaan sensor ke MQTT tiap detik. |
| `2_logger_mysql.py` | Penerima MQTT yang menyimpan pembacaan sensor ke MySQL dan `dataset_kecutai.csv`. |
| `dataset_kecutai.csv` | Data mentah hasil perekaman sensor fisik (`806` baris). |
| `2b_augment_dataset.ipynb` | Notebook pembersihan data (`dataset_kecutai_clean.csv`, `791` baris) dan augmentasi sintetis (`dataset_kecutai_augmented.csv`). |
| `dataset_kecutai_clean.csv` | Dataset bersih hasil pembersihan. |
| `dataset_kecutai_augmented.csv` | Dataset gabungan final (`1.608` baris) siap latih. |
| `3_train_model_kecutai.ipynb` | Notebook pelatihan model **Random Forest Classifier** dan ekspor `model_rf_kecutai.pkl`. |
| `model_rf_kecutai.pkl` | File model hasil pelatihan (dihasilkan oleh `3_train_model_kecutai.ipynb`). |
| `4_inferensi_mqtt_kecutai.py` | Engine inferensi *real-time* MQTT ↔ ESP32 beserta pengaman relay & pencatatan log. |
| `5_kecutai_esp32_closed_loop.ino` | Firmware ESP32 untuk membaca sensor, kirim JSON via MQTT, dan kontrol relay *non-blocking*. |
| `dashboard.py` | Antarmuka monitoring *real-time* berbasis Streamlit. |
| `log_demo_kecutai.csv` | Log otomatis hasil inferensi & perintah pompa (dibuat saat `4_inferensi_mqtt_kecutai.py` berjalan). |

## 4. Perangkat Keras & Pinout (ESP32 DevKit V1)

| Komponen | Pin ESP32 | Keterangan | 
| ----- | ----- | ----- | 
| **DHT22** (Suhu & RH Udara) | `GPIO4` | Dibaca tiap 2 detik | 
| **Soil Moisture Teras Atas** | `GPIO34` (ADC1) | Kalibrasi: kering `3000`, basah `1300` | 
| **Soil Moisture Teras Bawah** | `GPIO35` (ADC1) | Kalibrasi: kering `3000`, basah `1300` | 
| **Modul LDR** (Cahaya) | `GPIO32` (ADC1) | Ruang normal `0%`, senter `~97%` | 
| **Relay Pompa Atas** | `GPIO18` | Umumnya *ACTIVE LOW* (`LOW` = ON) | 
| **Relay Pompa Bawah** | `GPIO19` | Umumnya *ACTIVE LOW* (`LOW` = ON) | 

> **Catatan Daya:** Pisahkan catu daya pompa (4x baterai AA / adaptor eksternal) dari daya USB 5V ESP32 untuk mencegah *brownout* (ESP32 *reset*) saat pompa aktif.

## 5. Instalasi & Persiapan

### A. Software Python (Laptop/Server)

Pastikan Python 3.9+ sudah terpasang, lalu instal seluruh dependensi:

```
pip install pandas numpy scikit-learn joblib paho-mqtt pymysql streamlit jupyter

```

### B. Arduino IDE (ESP32)

Install library berikut melalui **Library Manager**:

1. `PubSubClient` (Nick O'Leary)

2. `DHT sensor library` (Adafruit) + `Adafruit Unified Sensor`

3. `ArduinoJson` (**versi 7.x**)

## 6. Panduan Penggunaan (Langkah demi Langkah)

### Langkah 1: Persiapan Dataset (Opsional jika sudah ada CSV final)

Jika ingin mereproduksi pembersihan data dan augmentasi dari awal:

```
jupyter notebook 2b_augment_dataset.ipynb

```

Output: `dataset_kecutai_clean.csv` (`791` baris) dan `dataset_kecutai_augmented.csv` (`1.608` baris).

### Langkah 2: Latih & Simpan Model AI

Jalankan pelatihan model langsung di lingkungan Python lokal agar versi `scikit-learn` dan `joblib` sesuai:

```
jupyter notebook 3_train_model_kecutai.ipynb

```

Output: `model_rf_kecutai.pkl` beserta ringkasan metrik uji dan *5-Fold Cross-Validation*.

### Langkah 3: *Upload* Firmware ke ESP32

1. Buka `5_kecutai_esp32_closed_loop.ino` di Arduino IDE.

2. Sesuaikan `WIFI_SSID` dan `WIFI_PASSWORD`.

3. Pastikan topik MQTT sama dengan Python:

   * Broker: `broker.hivemq.com` (Port `1883`)

   * Topik sensor: `umm/kecutai_lokal_01/sensor`

   * Topik aksi: `umm/kecutai_lokal_01/aksi`

4. *Upload* ke ESP32 dan buka **Serial Monitor (`115200` baud)** untuk memastikan koneksi WiFi & MQTT `OK`.
   *(Jika saat boot LED relay langsung menyala terus tanpa perintah, tukar nilai `RELAY_ON` dan `RELAY_OFF`).*

### Langkah 4: Jalankan Sistem Inferensi *Closed-Loop*

Di **Terminal 1**, jalankan:

```
python 4_inferensi_mqtt_kecutai.py

```

Setiap paket sensor dari ESP32 akan diprediksi, ditampilkan ke terminal, dan dicatat ke `log_demo_kecutai.csv`.

### Langkah 5: Buka Dashboard Monitoring

Di **Terminal 2**, jalankan:

```
streamlit run dashboard.py

```

Browser akan terbuka otomatis dan menampilkan metrik sensor, prediksi kelas, status relay/cooldown, grafik tren 100 data terakhir, serta tabel log terbaru setiap 2 detik.

## 7. Daftar Kelas Aksi Model

| Label | Aksi | Zona | Durasi Pompa | Jeda Resapan (*Cooldown*) | 
| ----- | ----- | ----- | ----- | ----- | 
| **`L0`** | `TAHAN` | — | `0 detik` | `0 detik` | 
| **`L1`** | `ATAS_RINGAN` | Atas | `6 detik` | `10 detik` | 
| **`L2`** | `ATAS_INTENSIF` | Atas | `14 detik` | `15 detik` | 
| **`L3`** | `SIRAM_BAWAH` | Bawah | `10 detik` | `12 detik` | 

## 8. Transparansi Dataset & Catatan Akademik

* Dataset `dataset_kecutai_augmented.csv` (`1.608` baris) terdiri atas:

  * **`768` baris** data sensor fisik asli (`sumber_data = sensor_asli`).

  * **`840` baris** data augmentasi sintetis berbasis aturan fisik (`sumber_data = augmentasi_sintetis`, `session_id = 99`).

* Augmentasi dilakukan secara transparan menggunakan `2b_augment_dataset.ipynb` (`numpy.random.default_rng(42)`) dengan tetap mempertahankan korelasi negatif suhu–RH dari sensor DHT22 asli dan karakter biner LDR asli, untuk menutup celah rentang kelembapan yang belum terekam akibat kendala cuaca hujan.

* Karena sebagian data merupakan augmentasi berbasis aturan dan pembacaan sensor 1 Hz mengandung pengulangan, **akurasi `~100%` pada data uji gabungan bukan klaim akurasi lapangan murni**. Evaluasi performa nyata dilakukan melalui uji *closed-loop* secara langsung.

## 9. Tim Pengembang

Program Studi Informatika, Universitas Muhammadiyah Malang:

* **Muhammad Aditya Wibawa** (202410370110407)

* **Muhammad Nazril Irham**	(202410370110395)
* **Anggi Jogo Kurniawan**	(202410370110389)

