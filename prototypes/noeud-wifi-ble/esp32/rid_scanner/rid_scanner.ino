#include <Arduino.h>
#include <WiFi.h>
#include <esp_wifi.h>
#include <BLEDevice.h>
#include <BLEScan.h>
#include <BLEAdvertisedDevice.h>

static const uint32_t SERIAL_BAUD = 115200;
static const uint8_t HOP_CHANNELS[] = {6, 1, 6, 11, 6, 3, 6, 9};
static const uint32_t HOP_DWELL_MS = 250;
static const size_t MAX_FRAME = 400;
static const size_t QUEUE_DEPTH = 24;
static const size_t AP_TABLE_SIZE = 48;
static const uint32_t AP_REPEAT_MS = 3000;
static const uint8_t ASTM_VENDOR_PATTERN[] = {0xFA, 0x0B, 0xBC, 0x0D};
static const uint8_t NAN_SERVICE_ID[] = {0x88, 0x69, 0x19, 0x9D, 0x92, 0x09};
static const uint8_t BEACON_SUBTYPE = 0x80;
static const uint8_t ACTION_SUBTYPE = 0xD0;
static const size_t MAC_HEADER = 24;
static const size_t BEACON_FIXED = 12;
static const uint8_t AD_SERVICE_DATA_16 = 0x16;

enum class Source : uint8_t { Ble, Wifi, AccessPoint };

struct Capture {
  Source source;
  int8_t rssi;
  uint8_t channel;
  uint8_t mac[6];
  uint16_t length;
  uint8_t data[MAX_FRAME];
};

struct SeenAccessPoint {
  uint8_t bssid[6];
  uint32_t lastMs;
};

static QueueHandle_t captures;
static SeenAccessPoint seenAccessPoints[AP_TABLE_SIZE];
static size_t nextAccessPointSlot = 0;
static BLEScan *bleScan;

static bool contains(const uint8_t *data, size_t length, const uint8_t *pattern, size_t patternLength) {
  if (length < patternLength) return false;
  for (size_t i = 0; i + patternLength <= length; i++) {
    if (memcmp(data + i, pattern, patternLength) == 0) return true;
  }
  return false;
}

static bool accessPointRecentlySeen(const uint8_t *bssid, uint32_t nowMs) {
  for (auto &entry : seenAccessPoints) {
    if (memcmp(entry.bssid, bssid, 6) != 0) continue;
    if (nowMs - entry.lastMs < AP_REPEAT_MS) return true;
    entry.lastMs = nowMs;
    return false;
  }
  memcpy(seenAccessPoints[nextAccessPointSlot].bssid, bssid, 6);
  seenAccessPoints[nextAccessPointSlot].lastMs = nowMs;
  nextAccessPointSlot = (nextAccessPointSlot + 1) % AP_TABLE_SIZE;
  return false;
}

static void enqueue(Source source, int8_t rssi, uint8_t channel, const uint8_t *mac, const uint8_t *data, size_t length) {
  Capture capture;
  capture.source = source;
  capture.rssi = rssi;
  capture.channel = channel;
  memcpy(capture.mac, mac, 6);
  capture.length = min(length, MAX_FRAME);
  memcpy(capture.data, data, capture.length);
  xQueueSend(captures, &capture, 0);
}

static void onWifiPacket(void *buffer, wifi_promiscuous_pkt_type_t type) {
  if (type != WIFI_PKT_MGMT) return;
  const auto *packet = static_cast<const wifi_promiscuous_pkt_t *>(buffer);
  const uint8_t *frame = packet->payload;
  size_t length = packet->rx_ctrl.sig_len > 4 ? packet->rx_ctrl.sig_len - 4 : 0;
  if (length < MAC_HEADER) return;
  const uint8_t *source = frame + 10;
  int8_t rssi = packet->rx_ctrl.rssi;
  uint8_t channel = packet->rx_ctrl.channel;
  if (frame[0] == BEACON_SUBTYPE && contains(frame, length, ASTM_VENDOR_PATTERN, sizeof(ASTM_VENDOR_PATTERN))) {
    enqueue(Source::Wifi, rssi, channel, source, frame, length);
  } else if (frame[0] == ACTION_SUBTYPE && contains(frame, length, NAN_SERVICE_ID, sizeof(NAN_SERVICE_ID))) {
    enqueue(Source::Wifi, rssi, channel, source, frame, length);
  } else if (frame[0] == BEACON_SUBTYPE && length > MAC_HEADER + BEACON_FIXED + 2) {
    if (accessPointRecentlySeen(source, millis())) return;
    const uint8_t *elements = frame + MAC_HEADER + BEACON_FIXED;
    if (elements[0] != 0) return;
    size_t ssidLength = min<size_t>(elements[1], 32);
    enqueue(Source::AccessPoint, rssi, channel, source, elements + 2, ssidLength);
  }
}

class RemoteIdAdvertisements : public BLEAdvertisedDeviceCallbacks {
  void onResult(BLEAdvertisedDevice device) override {
    uint8_t *payload = device.getPayload();
    size_t length = device.getPayloadLength();
    size_t offset = 0;
    while (offset + 1 < length) {
      uint8_t fieldLength = payload[offset];
      if (fieldLength == 0 || offset + 1 + fieldLength > length) return;
      const uint8_t *field = payload + offset + 1;
      bool isRemoteId = field[0] == AD_SERVICE_DATA_16 && fieldLength >= 4 && field[1] == 0xFA && field[2] == 0xFF;
      if (isRemoteId) {
        uint8_t mac[6] = {0};
        sscanf(device.getAddress().toString().c_str(), "%hhx:%hhx:%hhx:%hhx:%hhx:%hhx", &mac[0], &mac[1], &mac[2], &mac[3], &mac[4], &mac[5]);
        enqueue(Source::Ble, device.getRSSI(), 0, mac, field + 3, fieldLength - 3);
        return;
      }
      offset += 1 + fieldLength;
    }
  }
};

static void printMac(const uint8_t *mac) {
  Serial.printf("%02x:%02x:%02x:%02x:%02x:%02x", mac[0], mac[1], mac[2], mac[3], mac[4], mac[5]);
}

static void printHex(const uint8_t *data, size_t length) {
  for (size_t i = 0; i < length; i++) Serial.printf("%02x", data[i]);
}

static void printSsid(const uint8_t *data, size_t length) {
  for (size_t i = 0; i < length; i++) {
    char c = static_cast<char>(data[i]);
    bool printable = c >= 0x20 && c < 0x7F && c != '"' && c != '\\';
    Serial.print(printable ? c : '?');
  }
}

static void printCapture(const Capture &capture) {
  static const char *names[] = {"ble", "wifi", "ap"};
  Serial.printf("{\"src\":\"%s\",\"mac\":\"", names[static_cast<uint8_t>(capture.source)]);
  printMac(capture.mac);
  Serial.printf("\",\"rssi\":%d,\"ch\":%u,", capture.rssi, capture.channel);
  if (capture.source == Source::AccessPoint) {
    Serial.print("\"ssid\":\"");
    printSsid(capture.data, capture.length);
  } else {
    Serial.print("\"hex\":\"");
    printHex(capture.data, capture.length);
  }
  Serial.println("\"}");
}

static void startWifiSniffer() {
  WiFi.mode(WIFI_STA);
  WiFi.disconnect();
  wifi_promiscuous_filter_t filter = {.filter_mask = WIFI_PROMIS_FILTER_MASK_MGMT};
  esp_wifi_set_promiscuous_filter(&filter);
  esp_wifi_set_promiscuous_rx_cb(&onWifiPacket);
  esp_wifi_set_promiscuous(true);
  esp_wifi_set_channel(HOP_CHANNELS[0], WIFI_SECOND_CHAN_NONE);
}

static void startBleScanner() {
  BLEDevice::init("");
  bleScan = BLEDevice::getScan();
  bleScan->setAdvertisedDeviceCallbacks(new RemoteIdAdvertisements(), true);
  bleScan->setActiveScan(false);
  bleScan->setInterval(100);
  bleScan->setWindow(99);
  bleScan->start(0, nullptr, false);
}

static void hopChannel() {
  static uint32_t lastHopMs = 0;
  static size_t hopIndex = 0;
  if (millis() - lastHopMs < HOP_DWELL_MS) return;
  lastHopMs = millis();
  hopIndex = (hopIndex + 1) % sizeof(HOP_CHANNELS);
  esp_wifi_set_channel(HOP_CHANNELS[hopIndex], WIFI_SECOND_CHAN_NONE);
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  captures = xQueueCreate(QUEUE_DEPTH, sizeof(Capture));
  startWifiSniffer();
  startBleScanner();
  Serial.println("{\"src\":\"boot\",\"fw\":\"rid_scanner\"}");
}

void loop() {
  Capture capture;
  while (xQueueReceive(captures, &capture, pdMS_TO_TICKS(20)) == pdTRUE) {
    printCapture(capture);
  }
  hopChannel();
  if (!bleScan->isScanning()) bleScan->start(0, nullptr, false);
}
