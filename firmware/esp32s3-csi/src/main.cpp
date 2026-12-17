#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClient.h>
#include <WiFiUdp.h>
#include <ESPmDNS.h>
#include "esp_netif.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "esp_wifi.h"
#include "wifi_secrets.h"

// ESP32-S3 Wi-Fi CSI 采集固件（二进制帧，921600 8N1）
// 帧格式（多字节小端）：
//   magic(2)=A5 5A | version(1)=1 | type(1)=1 | seq(u32) | device_ts(u32)
//   src_mac(6) | channel(u8) | rssi(i8) | rate(u8) | sig_mode(u8) | mcs(u8)
//   noise_floor(i8) | agc_gain(u8) | ant(u8) | csi_len(u16) | csi(csi_len)
//   crc16(u16, CRC-16/CCITT-FALSE over version..csi)
// CSI 字节是 ESP32 约定的有符号 int8 (imag, real) 交错对。
// 若 first_word_invalid=true，固件把 CSI 前 4 字节清零。

namespace {

constexpr uint16_t kHeaderLen = 28;
constexpr uint16_t kCrcLen = 2;
constexpr uint16_t kMaxCsiLen = 1024;
constexpr uint8_t kMaxQueuedFrames = 8;
constexpr uint32_t kSerialBaud = 921600;
constexpr uint16_t kUdpPort = 5000;
constexpr uint16_t kGatewayKnockPort = 80;
constexpr char kHostname[] = "termite-esp32s3";

struct CsiPacket {
  uint16_t len;
  uint8_t data[kHeaderLen + kMaxCsiLen + kCrcLen];
};

QueueHandle_t g_queue = nullptr;
WiFiUDP g_udp;
volatile uint32_t g_callbacks = 0;
volatile uint32_t g_dropped = 0;
uint32_t g_seq = 0;
uint32_t g_last_wifi_check = 0;
bool g_wifi_was_connected = false;

// LM90 等随身 WiFi 的终端管理页只收录“向网关发过真实流量的客户端”；
// 入网后对网关 :80 做一次 TCP 连接并立刻关闭（STM32/ESP8266 老方案同款），
// 让热点把本机记入 ipmonitor/终端列表，避免 DHCP 正常但仍“隐身”。
bool knock_gateway() {
  IPAddress gw = WiFi.gatewayIP();
  if (gw == IPAddress(0, 0, 0, 0)) {
    Serial.println("[esp32csi] gateway_knock=fail gw=none");
    return false;
  }
  WiFiClient client;
  bool ok = client.connect(gw, kGatewayKnockPort, 2000) == 1;
  client.stop();
  Serial.printf("[esp32csi] gateway_knock=%s gw=%s:%u\n",
                ok ? "ok" : "fail", gw.toString().c_str(),
                static_cast<unsigned>(kGatewayKnockPort));
  return ok;
}

uint16_t crc16_ccitt(const uint8_t *data, size_t len) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < len; i++) {
    crc ^= static_cast<uint16_t>(data[i]) << 8;
    for (int bit = 0; bit < 8; bit++) {
      if (crc & 0x8000) {
        crc = static_cast<uint16_t>((crc << 1) ^ 0x1021);
      } else {
        crc = static_cast<uint16_t>(crc << 1);
      }
    }
  }
  return crc;
}

void write_le16(uint8_t *p, uint16_t v) {
  p[0] = static_cast<uint8_t>(v & 0xFF);
  p[1] = static_cast<uint8_t>((v >> 8) & 0xFF);
}

void write_le32(uint8_t *p, uint32_t v) {
  p[0] = static_cast<uint8_t>(v & 0xFF);
  p[1] = static_cast<uint8_t>((v >> 8) & 0xFF);
  p[2] = static_cast<uint8_t>((v >> 16) & 0xFF);
  p[3] = static_cast<uint8_t>((v >> 24) & 0xFF);
}

void csi_callback(void *ctx, wifi_csi_info_t *info) {
  (void)ctx;
  if (!info || !info->buf || info->len == 0) return;
  g_callbacks++;
  if (!g_queue || info->len > kMaxCsiLen) {
    g_dropped++;
    return;
  }
  static CsiPacket pkt;
  const uint16_t n = info->len;
  const uint16_t total = kHeaderLen + n + kCrcLen;
  uint8_t *b = pkt.data;

  b[0] = 0xA5;
  b[1] = 0x5A;
  b[2] = 1;  // version
  b[3] = 1;  // type = CSI
  write_le32(b + 4, g_seq++);
  write_le32(b + 8, static_cast<uint32_t>(info->rx_ctrl.timestamp));
  memcpy(b + 12, info->mac, 6);
  b[18] = static_cast<uint8_t>(info->rx_ctrl.channel);
  b[19] = static_cast<uint8_t>(static_cast<int8_t>(info->rx_ctrl.rssi));
  b[20] = static_cast<uint8_t>(info->rx_ctrl.rate);
  b[21] = static_cast<uint8_t>(info->rx_ctrl.sig_mode);
  b[22] = static_cast<uint8_t>(info->rx_ctrl.mcs);
  b[23] = static_cast<uint8_t>(static_cast<int8_t>(info->rx_ctrl.noise_floor));
  b[24] = 0;  // ESP32-S3 rx_ctrl 无 agc_gain 字段，协议位保留为 0
  b[25] = static_cast<uint8_t>(info->rx_ctrl.ant);
  write_le16(b + 26, n);
  memcpy(b + kHeaderLen, info->buf, n);
  if (info->first_word_invalid && n >= 4) {
    memset(b + kHeaderLen, 0, 4);
  }
  write_le16(b + kHeaderLen + n, crc16_ccitt(b + 2, kHeaderLen + n - 2));

  pkt.len = total;
  if (xQueueSend(g_queue, &pkt, 0) != pdTRUE) {
    g_dropped++;
  }
}

void connect_wifi() {
  // 必须先 setHostname 再 mode(WIFI_STA)：
  // Arduino-ESP32 的 setHostname 只写静态默认名，mode() 才会把它写进 STA netif，
  // 否则 DHCP hostname 仍是默认的 esp32s3-XXXXXX。
  WiFi.setHostname(kHostname);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.printf("[esp32csi] connecting %s host=%s ...\n", WIFI_SSID, kHostname);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - t0 < 25000) {
    delay(250);
    Serial.print(".");
  }
  Serial.println();
  if (WiFi.status() == WL_CONNECTED) {
    esp_wifi_set_ps(WIFI_PS_NONE);
    const char *netif_host = WiFi.getHostname();
    esp_netif_t *sta = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    if (sta) {
      const char *h = nullptr;
      if (esp_netif_get_hostname(sta, &h) == ESP_OK && h) netif_host = h;
    }
    Serial.printf("[esp32csi] connected host=%s ip=%s rssi=%d channel=%d\n",
                  netif_host ? netif_host : "?",
                  WiFi.localIP().toString().c_str(), WiFi.RSSI(), WiFi.channel());
    if (MDNS.begin(kHostname)) {
      Serial.printf("[esp32csi] mdns=%s.local\n", kHostname);
    }
    if (g_udp.begin(kUdpPort)) {
      Serial.printf("[esp32csi] udp listening %u\n", kUdpPort);
    } else {
      Serial.printf("[esp32csi] udp bind failed port=%u\n", kUdpPort);
    }
    knock_gateway();
    g_wifi_was_connected = true;
  } else {
    Serial.printf("[esp32csi] wifi connect failed status=%d\n", (int)WiFi.status());
  }
}

}  // namespace

void setup() {
  // 板载 RGB@IO38：拉低避免悬空时耦合噪声乱亮白灯
  pinMode(38, OUTPUT);
  digitalWrite(38, LOW);

  Serial.begin(kSerialBaud);
  delay(500);
  Serial.printf("\n[esp32csi] boot binary v1 baud=%u\n", (unsigned)kSerialBaud);

  g_queue = xQueueCreate(kMaxQueuedFrames, sizeof(CsiPacket));
  if (!g_queue) {
    Serial.println("[esp32csi] queue alloc failed");
  }

  connect_wifi();

  wifi_csi_config_t cfg = {};
  cfg.lltf_en = true;
  cfg.htltf_en = true;
  cfg.stbc_htltf2_en = true;
  cfg.ltf_merge_en = true;
  cfg.channel_filter_en = false;
  cfg.manu_scale = false;
  cfg.shift = 0;
  esp_err_t rc = esp_wifi_set_csi_rx_cb(csi_callback, nullptr);
  if (rc == ESP_OK) rc = esp_wifi_set_csi_config(&cfg);
  if (rc == ESP_OK) rc = esp_wifi_set_csi(true);
  Serial.printf("[esp32csi] csi=%s rc=%d\n", rc == ESP_OK ? "on" : "error", (int)rc);
}

void loop() {
  // 排空 UDP 触发包（UDP 接收本身会让 AP/PC 向板子发帧，触发 CSI 回调）
  int psz = g_udp.parsePacket();
  if (psz > 0) {
    while (g_udp.available()) g_udp.read();
  }

  if (g_queue) {
    static CsiPacket tx;
    while (xQueueReceive(g_queue, &tx, 0) == pdTRUE) {
      Serial.write(tx.data, tx.len);
    }
  }

  if (WiFi.status() == WL_CONNECTED) {
    if (!g_wifi_was_connected) {
      g_wifi_was_connected = true;
      Serial.printf("[esp32csi] wifi restored ip=%s\n",
                    WiFi.localIP().toString().c_str());
      MDNS.begin(kHostname);
      g_udp.begin(kUdpPort);
      knock_gateway();
    }
  } else {
    if (g_wifi_was_connected) {
      g_wifi_was_connected = false;
      Serial.println("[esp32csi] wifi lost");
    }
    uint32_t now = millis();
    if (now - g_last_wifi_check >= 5000) {
      g_last_wifi_check = now;
      WiFi.reconnect();
    }
  }
  delay(1);
}
