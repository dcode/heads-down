#pragma once

// ESPHome's `sdl` touchscreen samples "is the button down now?". SDL's queue is drained all at once,
// so a click whose press and release arrive together (a trackpad tap) is never seen. This one watches
// the events as they are queued and holds each press long enough for the UI to see it.

#include "esphome/components/sdl/sdl_esphome.h"
#include "esphome/components/touchscreen/touchscreen.h"
#include "esphome/core/hal.h"

namespace esphome::sdl_tap {

class SdlTapTouchscreen final : public touchscreen::Touchscreen, public Parented<sdl::Sdl> {
 public:
  void setup() override {
    this->x_raw_max_ = this->display_->get_width();
    this->y_raw_max_ = this->display_->get_height();
    SDL_AddEventWatch(&SdlTapTouchscreen::watch_, this);
  }

  void update_touches() override {
    if (this->tapped_) {
      if (this->first_seen_ == 0)
        this->first_seen_ = millis();
      if (millis() - this->first_seen_ < MIN_PRESS_MS) {
        this->add_raw_touch_position_(0, this->tap_x_, this->tap_y_);
        return;
      }
      this->tapped_ = false;
    }
    if (this->parent_->mouse_down)
      this->add_raw_touch_position_(0, this->parent_->mouse_x, this->parent_->mouse_y);
  }

 protected:
  static constexpr uint32_t MIN_PRESS_MS = 80;

  static int watch_(void *self, SDL_Event *event) {
    if (event->type == SDL_MOUSEBUTTONDOWN && event->button.button == SDL_BUTTON_LEFT) {
      auto *touch = static_cast<SdlTapTouchscreen *>(self);
      touch->tap_x_ = event->button.x;
      touch->tap_y_ = event->button.y;
      touch->first_seen_ = 0;
      touch->tapped_ = true;
    }
    return 0;
  }

  int tap_x_{};
  int tap_y_{};
  uint32_t first_seen_{};
  bool tapped_{};
};

}  // namespace esphome::sdl_tap
