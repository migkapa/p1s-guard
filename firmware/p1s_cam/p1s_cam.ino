// Still-photo camera for the P1S guard.
//   GET /capture  one fresh JPEG
//   GET /health   JSON: uptime, Wi-Fi signal, free memory
// There is no password: anyone on your Wi-Fi can see the picture.
#include <Arduino.h>
#include <ESPmDNS.h>
#include <WebServer.h>
#include <WiFi.h>
#include "esp_camera.h"
#include "board_config.h"
#include "secrets.h"

static WebServer server(80);
static uint32_t wifiLostAt = 0;

static bool startCamera() {
  camera_config_t c = {};
  c.ledc_channel = LEDC_CHANNEL_0;
  c.ledc_timer = LEDC_TIMER_0;
  c.pin_d0 = Y2_GPIO_NUM;
  c.pin_d1 = Y3_GPIO_NUM;
  c.pin_d2 = Y4_GPIO_NUM;
  c.pin_d3 = Y5_GPIO_NUM;
  c.pin_d4 = Y6_GPIO_NUM;
  c.pin_d5 = Y7_GPIO_NUM;
  c.pin_d6 = Y8_GPIO_NUM;
  c.pin_d7 = Y9_GPIO_NUM;
  c.pin_xclk = XCLK_GPIO_NUM;
  c.pin_pclk = PCLK_GPIO_NUM;
  c.pin_vsync = VSYNC_GPIO_NUM;
  c.pin_href = HREF_GPIO_NUM;
  c.pin_sccb_sda = SIOD_GPIO_NUM;
  c.pin_sccb_scl = SIOC_GPIO_NUM;
  c.pin_pwdn = PWDN_GPIO_NUM;
  c.pin_reset = RESET_GPIO_NUM;
  c.xclk_freq_hz = 20000000;
  c.pixel_format = PIXFORMAT_JPEG;
  c.grab_mode = CAMERA_GRAB_LATEST;
  if (psramFound()) {
    c.frame_size = FRAMESIZE_XGA;  // 1024x768
    c.jpeg_quality = 10;
    c.fb_count = 2;
    c.fb_location = CAMERA_FB_IN_PSRAM;
  } else {
    c.frame_size = FRAMESIZE_SVGA;  // 800x600
    c.jpeg_quality = 12;
    c.fb_count = 1;
    c.fb_location = CAMERA_FB_IN_DRAM;
  }

  esp_err_t err = esp_camera_init(&c);
  if (err != ESP_OK) {
    Serial.printf("Camera failed: 0x%x. Check the ribbon cable and board choice.\n", err);
    return false;
  }
  sensor_t *s = esp_camera_sensor_get();
  if (s->id.PID == OV3660_PID) s->set_vflip(s, 1);
  return true;
}

static void handleCapture() {
  // The first frame may have been waiting in the buffer; drop it and take a new one.
  camera_fb_t *fb = esp_camera_fb_get();
  if (fb) esp_camera_fb_return(fb);
  fb = esp_camera_fb_get();
  if (!fb) {
    server.send(503, "text/plain", "camera returned no picture");
    return;
  }
  server.sendHeader("Cache-Control", "no-store");
  server.setContentLength(fb->len);
  server.send(200, "image/jpeg", "");
  server.client().write(fb->buf, fb->len);
  esp_camera_fb_return(fb);
}

static void handleHealth() {
  char body[128];
  snprintf(body, sizeof(body), "{\"uptime_s\":%lu,\"rssi\":%d,\"free_heap\":%u}",
           millis() / 1000, WiFi.RSSI(), ESP.getFreeHeap());
  server.send(200, "application/json", body);
}

void setup() {
  Serial.begin(115200);
#if defined(CAMERA_MODEL_AI_THINKER)
  pinMode(LED_GPIO_NUM, OUTPUT);  // keep the very bright flash LED off
  digitalWrite(LED_GPIO_NUM, LOW);
#endif
  if (!startCamera()) {
    delay(10000);
    ESP.restart();
  }

  WiFi.mode(WIFI_STA);
  WiFi.setHostname(CAM_NAME);
  WiFi.setSleep(false);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Joining Wi-Fi");
  for (int i = 0; WiFi.status() != WL_CONNECTED; i++) {
    if (i == 60) ESP.restart();
    delay(500);
    Serial.print('.');
  }
  MDNS.begin(CAM_NAME);
  server.on("/capture", HTTP_GET, handleCapture);
  server.on("/health", HTTP_GET, handleHealth);
  server.begin();
  Serial.printf("\nReady: http://%s/capture  or  http://%s.local/capture\n",
                WiFi.localIP().toString().c_str(), CAM_NAME);
}

void loop() {
  server.handleClient();
  if (WiFi.status() == WL_CONNECTED) {
    wifiLostAt = 0;
  } else if (!wifiLostAt) {
    wifiLostAt = millis() | 1;
  } else if (millis() - wifiLostAt > 60000) {
    ESP.restart();
  }
  delay(2);
}
