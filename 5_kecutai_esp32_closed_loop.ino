#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>
#include <ArduinoJson.h>

// ==========================================================
// 1. KONFIGURASI WIFI & MQTT
// ==========================================================
const char* WIFI_SSID     = "BBBB";
const char* WIFI_PASSWORD = "BBBBAAAA";

const char* MQTT_BROKER   = "broker.hivemq.com";
const int   MQTT_PORT     = 1883;
const char* TOPIC_SENSOR  = "umm/kecutai_lokal_01/sensor";
const char* TOPIC_AKSI    = "umm/kecutai_lokal_01/aksi";

// ==========================================================
// 2. PINOUT & KALIBRASI (SESUAIKAN JIKA WIRING BERBEDA)
// ==========================================================
#define PIN_DHT         4    // DHT22
#define DHTTYPE         DHT22

#define PIN_SOIL_ATAS   34   // Soil moisture atas (ADC1)
#define PIN_SOIL_BAWAH  35   // Soil moisture bawah (ADC1)
#define PIN_LDR         32   // Modul LDR (ADC1)

#define PIN_RELAY_ATAS  18   // Relay pompa atas (ganti 26 jika pakai wiring lama)
#define PIN_RELAY_BAWAH 19   // Relay pompa bawah (ganti 27 jika pakai wiring lama)

// Umumnya modul relay optocoupler = ACTIVE LOW (balik ke HIGH/LOW jika active HIGH)
const int RELAY_ON  = LOW;
const int RELAY_OFF = HIGH;

// Kalibrasi kelembapan tanah (cek Serial Monitor jika perlu geser)
const int ADC_KERING = 3000;
const int ADC_BASAH  = 1300;

// Kalibrasi LDR: sesuaikan agar ruang normal ~0% dan senter ~95-98%
const int LDR_GELAP  = 3500;
const int LDR_TERANG = 200;

// Interval & batas aman pompa
const unsigned long INTERVAL_PUBLISH_MS = 1000; // 1 detik (sesuai dataset training)
const unsigned long INTERVAL_DHT_MS     = 2000; // DHT22 ideal dibaca >= 2 detik
const unsigned long INTERVAL_RECONN_MS  = 3000; // reconnect MQTT non-blocking
const int MAX_DURASI_DTK                = 20;   // watchdog agar pompa tak nyala terus

// ==========================================================
// 3. OBJEK & STATE
// ==========================================================
WiFiClient espClient;
PubSubClient mqtt(espClient);
DHT dht(PIN_DHT, DHTTYPE);

unsigned long lastPublishMs = 0;
unsigned long lastDhtMs     = 0;
unsigned long lastReconnMs  = 0;

float lastSuhu = 30.0;
float lastRh   = 74.0;
bool  dhtOk    = false;

bool pumpAtasAktif          = false;
bool pumpBawahAktif         = false;
unsigned long pumpAtasEnd   = 0;
unsigned long pumpBawahEnd  = 0;

// ==========================================================
// 4. HELPER SENSOR & POMPA
// ==========================================================
int bacaAdcRata(int pin, int n = 8) {
  long sum = 0;
  for (int i = 0; i < n; i++) {
    sum += analogRead(pin);
    delay(2);
  }
  return (int)(sum / n);
}

int mapPersen(int raw, int valMin, int valMax) {
  return constrain(map(raw, valMin, valMax, 0, 100), 0, 100);
}

void updatePompa() {
  unsigned long now = millis();
  if (pumpAtasAktif && (long)(now - pumpAtasEnd) >= 0) {
    digitalWrite(PIN_RELAY_ATAS, RELAY_OFF);
    pumpAtasAktif = false;
    Serial.println("[POMPA] Atas OFF");
  }
  if (pumpBawahAktif && (long)(now - pumpBawahEnd) >= 0) {
    digitalWrite(PIN_RELAY_BAWAH, RELAY_OFF);
    pumpBawahAktif = false;
    Serial.println("[POMPA] Bawah OFF");
  }
}

void jalankanAksi(const char* zona, int durasiDtk) {
  if (durasiDtk <= 0) return;
  if (durasiDtk > MAX_DURASI_DTK) durasiDtk = MAX_DURASI_DTK;

  unsigned long durasiMs = (unsigned long)durasiDtk * 1000UL;
  unsigned long now = millis();

  if (strcmp(zona, "atas") == 0) {
    digitalWrite(PIN_RELAY_ATAS, RELAY_ON);
    pumpAtasAktif = true;
    pumpAtasEnd = now + durasiMs;
    Serial.printf("[POMPA] Atas ON (%d dtk)\n", durasiDtk);
  } else if (strcmp(zona, "bawah") == 0) {
    digitalWrite(PIN_RELAY_BAWAH, RELAY_ON);
    pumpBawahAktif = true;
    pumpBawahEnd = now + durasiMs;
    Serial.printf("[POMPA] Bawah ON (%d dtk)\n", durasiDtk);
  }
}

// ==========================================================
// 5. CALLBACK & KONEKSI MQTT
// ==========================================================
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (strcmp(topic, TOPIC_AKSI) != 0) return;

  JsonDocument doc;
  DeserializationError err = deserializeJson(doc, payload, length);
  if (err) {
    Serial.printf("[MQTT] JSON aksi gagal diparse: %s\n", err.c_str());
    return;
  }

  const char* zona = doc["zona"] | "none";
  const char* aksi = doc["aksi"] | "TAHAN";
  int durasiDtk    = doc["durasi_dtk"] | 0;

  Serial.printf("[AKSI] %s | zona=%s | durasi=%d dtk\n", aksi, zona, durasiDtk);
  jalankanAksi(zona, durasiDtk);
}

void cekKoneksiWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.printf("[WIFI] Menghubungkan ke %s", WIFI_SSID);
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 10000) {
    updatePompa(); // tetap jaga timer pompa saat WiFi putus
    delay(250);
    Serial.print(".");
  }
  if (WiFi.status() == WL_CONNECTED) {
    Serial.printf("\n[WIFI] Terhubung! IP: %s\n", WiFi.localIP().toString().c_str());
  } else {
    Serial.println("\n[WIFI] Belum terhubung, coba lagi di loop.");
  }
}

void cekKoneksiMqtt() {
  if (mqtt.connected() || WiFi.status() != WL_CONNECTED) return;
  unsigned long now = millis();
  if (now - lastReconnMs < INTERVAL_RECONN_MS) return;
  lastReconnMs = now;

  String clientId = "kecutai-esp32-" + String((uint32_t)ESP.getEfuseMac(), HEX);
  Serial.printf("[MQTT] Connect sebagai %s ... ", clientId.c_str());
  if (mqtt.connect(clientId.c_str())) {
    Serial.println("OK");
    mqtt.subscribe(TOPIC_AKSI);
  } else {
    Serial.printf("GAGAL (rc=%d)\n", mqtt.state());
  }
}

// ==========================================================
// 6. SETUP & LOOP
// ==========================================================
void setup() {
  Serial.begin(115200);

  // Set relay OFF lebih dulu agar pompa tidak menyentak saat boot
  digitalWrite(PIN_RELAY_ATAS, RELAY_OFF);
  digitalWrite(PIN_RELAY_BAWAH, RELAY_OFF);
  pinMode(PIN_RELAY_ATAS, OUTPUT);
  pinMode(PIN_RELAY_BAWAH, OUTPUT);

  analogReadResolution(12);
  dht.begin();

  cekKoneksiWifi();
  mqtt.setServer(MQTT_BROKER, MQTT_PORT);
  mqtt.setCallback(onMqttMessage);
  mqtt.setBufferSize(512);
}

void loop() {
  updatePompa(); // prioritas utama: pastikan pompa mati tepat waktu
  cekKoneksiWifi();
  cekKoneksiMqtt();
  mqtt.loop();

  unsigned long now = millis();

  // 1) Update DHT22 setiap 2 detik (jaga agar tidak muncul NaN)
  if (now - lastDhtMs >= INTERVAL_DHT_MS) {
    lastDhtMs = now;
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) {
      lastSuhu = t;
      lastRh   = h;
      dhtOk    = true;
    } else {
      dhtOk = false;
      Serial.println("[DHT] Baca gagal, pakai nilai terakhir.");
    }
  }

  // 2) Baca ADC & publish JSON setiap 1 detik
  if (now - lastPublishMs >= INTERVAL_PUBLISH_MS) {
    lastPublishMs = now;

    int rawAtas  = bacaAdcRata(PIN_SOIL_ATAS);
    int rawBawah = bacaAdcRata(PIN_SOIL_BAWAH);
    int rawLdr   = bacaAdcRata(PIN_LDR);

    int soilAtas  = mapPersen(rawAtas, ADC_KERING, ADC_BASAH);
    int soilBawah = mapPersen(rawBawah, ADC_KERING, ADC_BASAH);
    int cahaya    = mapPersen(rawLdr, LDR_GELAP, LDR_TERANG);

    char payload[256];
    snprintf(
      payload, sizeof(payload),
      "{\"soil_atas\":%d,\"soil_bawah\":%d,\"suhu\":%.1f,\"rh_udara\":%.1f,"
      "\"cahaya\":%d,\"raw_atas\":%d,\"raw_bawah\":%d,\"raw_ldr\":%d,\"dht_ok\":%s}",
      soilAtas, soilBawah, lastSuhu, lastRh,
      cahaya, rawAtas, rawBawah, rawLdr, dhtOk ? "true" : "false"
    );

    if (mqtt.connected()) {
      mqtt.publish(TOPIC_SENSOR, payload);
    }
    Serial.println(payload);
  }
}