#pragma once
// Camera wiring is picked from the board you compile for. To override, define a
// CAMERA_MODEL_... here (the full list is in camera_pins.h, from Espressif's example).
#if defined(ARDUINO_XIAO_ESP32S3)
#define CAMERA_MODEL_XIAO_ESP32S3  // Seeed XIAO ESP32S3 Sense
#elif CONFIG_IDF_TARGET_ESP32S3
#define CAMERA_MODEL_ESP32S3_EYE   // most generic "ESP32-S3 CAM" boards
#else
#define CAMERA_MODEL_AI_THINKER    // classic ESP32-CAM
#endif
#include "camera_pins.h"
