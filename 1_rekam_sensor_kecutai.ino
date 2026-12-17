#include <WiFi.h>
#include <PubSubClient.h>
#include <DHT.h>

const char* ssid        = "BBB";
const char* password    = "BBBBAAAA";
const char* mqtt_server = "broker.hivemq.com";
const char* mqtt_topic  = "umm/kecutai_lokal_01/sensor";

#define PIN_DHT         4   // Kanan
#define PIN_RELAY_ATAS  18  // Kanan
#define PIN_RELAY_BAWAH 19  // Kanan
#define PIN_LDR         32  // Kiri (ADC1)
#define PIN_SOIL_ATAS   34  // Kiri (ADC1)
#define PIN_SOIL_BAWAH  35  // Kiri (ADC1)

// Ubah jadi HIGH/LOW kebalikannya jika modul relay ternyata Active-HIGH
const int RELAY_OFF = HIGH;

// Sesuaikan setelah cek angka raw di mode [PAUSE] Python
const int ADC_KERING = 3000;
const int ADC_BASAH  = 1300;

DHT dht(PIN_DHT, DHT22);
WiFiClient espClient;
PubSubClient client(espClient);

unsigned long lastDhtRead = 0;
float lastSuhu = 26.0;
float lastRhUdara = 70.0;
bool lastDhtOk = false;

void connectWiFi() {
  WiFi.begin(ssid, password);
  Serial.print("Menghubungkan WiFi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.println("\nWiFi Terhubung!");
}

void reconnectMQTT() {
  while (!client.connected()) {
    String clientId = "ESP32-KECUTAI-" + String(random(0xffff), HEX);
    if (client.connect(clientId.c_str())) {
      Serial.println("MQTT Terhubung!");
    } else {
      delay(2000);
    }
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_RELAY_ATAS, OUTPUT);
  pinMode(PIN_RELAY_BAWAH, OUTPUT);
  digitalWrite(PIN_RELAY_ATAS, RELAY_OFF);
  digitalWrite(PIN_RELAY_BAWAH, RELAY_OFF);

  dht.begin();
  connectWiFi();
  client.setServer(mqtt_server, 1883);
}

void loop() {
  if (!client.connected()) reconnectMQTT();
  client.loop();

  if (millis() - lastDhtRead >= 2000 || lastDhtRead == 0) {
    lastDhtRead = millis();
    float t = dht.readTemperature();
    float h = dht.readHumidity();
    if (!isnan(t) && !isnan(h)) {
      lastSuhu = t;
      lastRhUdara = h;
      lastDhtOk = true;
    } else {
      lastDhtOk = false;
      Serial.println("[PERINGATAN] Gagal baca DHT22! Cek kabel DATA di D4.");
    }
  }

  int raw_ldr   = analogRead(PIN_LDR);
  int raw_atas  = analogRead(PIN_SOIL_ATAS);
  int raw_bawah = analogRead(PIN_SOIL_BAWAH);

  // Jika disorot senter persen cahaya malah turun, balik jadi: map(raw_ldr, 0, 4095, 0, 100)
  float cahaya     = constrain(map(raw_ldr, 4095, 0, 0, 100), 0, 100);
  float soil_atas  = constrain(map(raw_atas, ADC_KERING, ADC_BASAH, 0, 100), 0, 100);
  float soil_bawah = constrain(map(raw_bawah, ADC_KERING, ADC_BASAH, 0, 100), 0, 100);

  String payload = "{";
  payload += "\"soil_atas\":" + String(soil_atas, 1) + ",";
  payload += "\"soil_bawah\":" + String(soil_bawah, 1) + ",";
  payload += "\"suhu\":" + String(lastSuhu, 1) + ",";
  payload += "\"rh_udara\":" + String(lastRhUdara, 1) + ",";
  payload += "\"cahaya\":" + String(cahaya, 1) + ",";
  payload += "\"raw_atas\":" + String(raw_atas) + ",";
  payload += "\"raw_bawah\":" + String(raw_bawah) + ",";
  payload += "\"raw_ldr\":" + String(raw_ldr) + ",";
  payload += "\"dht_ok\":" + String(lastDhtOk ? 1 : 0);
  payload += "}";

  client.publish(mqtt_topic, payload.c_str());
  Serial.println(payload);

  delay(1000); // 1 baris/detik
}