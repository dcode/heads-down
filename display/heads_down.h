// Small helpers for ui.yaml lambdas. Plain C++ with no ESPHome types, so the same file serves the
// board and the desktop simulator. Included through `esphome: includes:` in ui.yaml.
#pragma once

#include <cstdio>
#include <ctime>
#include <string>

namespace heads_down {

// Seconds since the Unix epoch for a UTC calendar date. A portable timegm(), which newlib lacks.
inline long long epoch_from_utc(int year, int month, int day, int hour, int minute, int second) {
  year -= month <= 2;
  const long long era = (year >= 0 ? year : year - 399) / 400;
  const long long yoe = year - era * 400;
  const long long doy = (153 * (month + (month > 2 ? -3 : 9)) + 2) / 5 + day - 1;
  const long long doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  const long long days = era * 146097 + doe - 719468;
  return days * 86400 + hour * 3600 + minute * 60 + second;
}

// Parses the contract's UTC instant, "YYYY-MM-DDTHH:MM:SSZ". Returns 0 when it does not match.
inline long long parse_utc(const std::string &text) {
  int y, mo, d, h, mi, s;
  if (std::sscanf(text.c_str(), "%4d-%2d-%2dT%2d:%2d:%2dZ", &y, &mo, &d, &h, &mi, &s) != 6)
    return 0;
  return epoch_from_utc(y, mo, d, h, mi, s);
}

// Parses a local wall-clock "YYYY-MM-DDTHH:MM" (the Meeting fields) in the display's time zone.
inline long long parse_local_minute(const std::string &text) {
  struct tm t = {};
  if (std::sscanf(text.c_str(), "%4d-%2d-%2dT%2d:%2d", &t.tm_year, &t.tm_mon, &t.tm_mday,
                  &t.tm_hour, &t.tm_min) != 5)
    return 0;
  t.tm_year -= 1900;
  t.tm_mon -= 1;
  t.tm_isdst = -1;
  return (long long) std::mktime(&t);
}

// Minutes since local midnight for "HH:MM", or -1 when it does not match.
inline int minutes_of_day(const std::string &text) {
  int h, m;
  if (std::sscanf(text.c_str(), "%2d:%2d", &h, &m) != 2)
    return -1;
  return h * 60 + m;
}

// Local minutes since midnight right now.
inline int now_minutes_of_day() {
  std::time_t now = std::time(nullptr);
  struct tm t;
  localtime_r(&now, &t);
  return t.tm_hour * 60 + t.tm_min;
}

// The agenda timeline starts at y = 90 and runs 104 px per hour from the `base_hour` rule.
inline int agenda_y(int minute_of_day, int base_hour) {
  return 92 + (minute_of_day - base_hour * 60) * 104 / 60;
}

// Height of an agenda entry, never shorter than a one-line row.
inline int agenda_h(int start_minute, int end_minute) {
  int h = (end_minute - start_minute) * 104 / 60 - 4;
  return h < 48 ? 48 : h;
}

// Whole seconds left on a countdown: from ends_at while running, else the paused remainder.
inline int seconds_left(bool running, long long ends_at, int remaining) {
  if (!running)
    return remaining;
  long long left = ends_at - (long long) std::time(nullptr);
  return left < 0 ? 0 : (int) left;
}

// "m:ss", with minutes growing past 59 rather than wrapping.
inline std::string clock_text(int seconds) {
  if (seconds < 0)
    seconds = 0;
  char buf[16];
  std::snprintf(buf, sizeof(buf), "%d:%02d", seconds / 60, seconds % 60);
  return buf;
}

inline std::string json_escape(const std::string &text) {
  std::string out;
  for (char c : text) {
    if (c == '"' || c == '\\')
      out += '\\';
    out += c;
  }
  return out;
}

// Builds a contract Command. `task_id` is empty for every command except start_pomodoro.
inline std::string command_json(const std::string &name, const std::string &task_id) {
  std::time_t now = std::time(nullptr);
  struct tm t;
  gmtime_r(&now, &t);
  char stamp[24];
  std::strftime(stamp, sizeof(stamp), "%Y-%m-%dT%H:%M:%SZ", &t);
  std::string out = "{\"v\":1,\"command\":\"" + name + "\",\"sent_at\":\"" + stamp + "\"";
  if (!task_id.empty())
    out += ",\"task_id\":\"" + json_escape(task_id) + "\"";
  return out + "}";
}

}  // namespace heads_down
