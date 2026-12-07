"""ESPHome config for the `sdl_tap` touchscreen platform."""

import esphome.codegen as cg
import esphome.config_validation as cv
from esphome.components import touchscreen
from esphome.components.sdl.display import CONF_SDL_ID, Sdl
from esphome.const import CONF_ID
from esphome.types import ConfigType  # noqa: TC002 - ESPHome runs on 3.13, which evaluates it

SdlTapTouchscreen = cg.esphome_ns.namespace("sdl_tap").class_(
    "SdlTapTouchscreen", touchscreen.Touchscreen
)

CONFIG_SCHEMA = touchscreen.TOUCHSCREEN_SCHEMA.extend(
    {
        cv.GenerateID(): cv.declare_id(SdlTapTouchscreen),
        cv.GenerateID(CONF_SDL_ID): cv.use_id(Sdl),
    }
)


async def to_code(config: ConfigType) -> None:
    """Generate the C++ that creates the touchscreen."""
    var = cg.new_Pvariable(config[CONF_ID])
    await cg.register_parented(var, config[CONF_SDL_ID])
    await touchscreen.register_touchscreen(var, config)
