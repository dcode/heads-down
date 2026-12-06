# Use ESPHome and LVGL for the display firmware, not openHASP

The display runs ESPHome with LVGL on the Waveshare ESP32-P4-WIFI6-Touch-LCD-7B. We first planned
openHASP, but it doesn't support the ESP32-P4. ESPHome also gives Home Assistant, Music Assistant
(Sendspin) and MQTT in one firmware, and lets the same `ui.yaml` run on the board and in a desktop
simulator.

## Considered Options

- **openHASP**: simple JSONL page definitions, but no ESP32-P4 support and no native Music Assistant
  player.
