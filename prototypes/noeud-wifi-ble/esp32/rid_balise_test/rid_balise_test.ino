#include <Arduino.h>
#include <BLEDevice.h>
#include <BLEAdvertising.h>

static const uint32_t SERIAL_BAUD = 115200;
static const size_t MESSAGE_SIZE = 25;
static const size_t MAX_MESSAGES = 6;
static const uint32_t ROTATE_MS = 100;
static const uint16_t ADVERTISING_INTERVAL = 0x40;
#if defined(CONFIG_NIMBLE_ENABLED)
static const uint8_t NON_CONNECTABLE = BLE_GAP_CONN_MODE_NON;
#else
static const uint8_t NON_CONNECTABLE = ADV_TYPE_NONCONN_IND;
#endif

static uint8_t messages[MAX_MESSAGES][MESSAGE_SIZE];
static size_t messageCount = 0;
static size_t pendingCount = 0;
static uint8_t pending[MAX_MESSAGES][MESSAGE_SIZE];
static uint8_t counter = 0;
static BLEAdvertising *advertising;
static String line;

static int hexValue(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static bool parseMessage(const String &text, uint8_t *out) {
  if (text.length() != MESSAGE_SIZE * 2) return false;
  for (size_t i = 0; i < MESSAGE_SIZE; i++) {
    int high = hexValue(text[2 * i]);
    int low = hexValue(text[2 * i + 1]);
    if (high < 0 || low < 0) return false;
    out[i] = static_cast<uint8_t>(high << 4 | low);
  }
  return true;
}

static void handleLine(const String &text) {
  if (text == "commit") {
    memcpy(messages, pending, sizeof(pending));
    messageCount = pendingCount;
    pendingCount = 0;
    Serial.printf("ok %u\n", static_cast<unsigned>(messageCount));
    return;
  }
  if (pendingCount < MAX_MESSAGES && parseMessage(text, pending[pendingCount])) pendingCount++;
}

static void advertise(const uint8_t *message) {
  char body[6 + MESSAGE_SIZE] = {static_cast<char>(5 + MESSAGE_SIZE), 0x16, static_cast<char>(0xFA), static_cast<char>(0xFF), 0x0D};
  body[5] = static_cast<char>(counter++);
  memcpy(body + 6, message, MESSAGE_SIZE);
  BLEAdvertisementData data;
  data.addData(body, sizeof(body));
  advertising->stop();
  advertising->setAdvertisementData(data);
  advertising->start();
}

void setup() {
  Serial.begin(SERIAL_BAUD);
  BLEDevice::init("");
  advertising = BLEDevice::getAdvertising();
  advertising->setAdvertisementType(NON_CONNECTABLE);
  advertising->setMinInterval(ADVERTISING_INTERVAL);
  advertising->setMaxInterval(ADVERTISING_INTERVAL);
  Serial.println("balise prete");
}

void loop() {
  while (Serial.available()) {
    char c = static_cast<char>(Serial.read());
    if (c == '\n') {
      line.trim();
      handleLine(line);
      line = "";
    } else if (line.length() < 128) {
      line += c;
    }
  }
  static uint32_t lastRotateMs = 0;
  static size_t index = 0;
  if (messageCount == 0 || millis() - lastRotateMs < ROTATE_MS) return;
  lastRotateMs = millis();
  advertise(messages[index]);
  index = (index + 1) % messageCount;
}
