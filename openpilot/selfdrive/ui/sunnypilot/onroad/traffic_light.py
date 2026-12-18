"""Onroad traffic-light status overlay driven by trafficRadarState."""

import time

import raylib_nb as rl

from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight


class TrafficLightRenderer:
  """Render fresh Tesla traffic-light state without affecting longitudinal control."""

  def __init__(self):
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_small = gui_app.font(FontWeight.MEDIUM)

  def render(self, rect: rl.Rectangle) -> None:
    sm = ui_state.sm
    service = "trafficRadarState"
    if not (sm.seen[service] and sm.alive[service] and sm.valid[service]):
      return

    state = sm[service]
    now_ns = time.monotonic_ns()
    published_ns = int(state.publishMonoTime)
    if published_ns <= 0 or now_ns < published_ns or now_ns - published_ns > 1_500_000_000:
      return

    light_state = int(state.lightState)
    target_present = bool(state.targetPresent)
    if light_state not in (1, 2, 3) and not target_present:
      return

    # Tesla CAN light-state values: 1=red, 2=green, 3=yellow.
    red = rl.Color(255, 48, 48, 255) if light_state == 1 or (light_state == 0 and target_present) else rl.Color(75, 35, 35, 255)
    yellow = rl.Color(255, 190, 35, 255) if light_state == 3 else rl.Color(75, 62, 35, 255)
    green = rl.Color(40, 220, 105, 255) if light_state == 2 else rl.Color(35, 70, 48, 255)

    card_w, card_h = 452, 208
    x = rect.x + rect.width - card_w - 34
    y = rect.y + 235
    card = rl.Rectangle(x, y, card_w, card_h)
    rl.draw_rectangle_rounded(card, 0.16, 8, rl.Color(0, 0, 0, 190))
    rl.draw_rectangle_rounded_lines_ex(card, 0.16, 16, 4, rl.Color(255, 255, 255, 70))

    # Compact vertical traffic signal, with inactive lamps deliberately dimmed.
    lamp_x = x + 48
    for cy, color in ((y + 48, red), (y + 104, yellow), (y + 160, green)):
      lamp = rl.Rectangle(lamp_x, cy - 18, 36, 36)
      rl.draw_rectangle_rounded(lamp, 1.0, 24, color)

    if light_state == 1 or (light_state == 0 and target_present):
      label = "RED  ·  STOP"
      label_color = rl.Color(255, 95, 95, 255)
    elif light_state == 2:
      label = "GREEN  ·  GO"
      label_color = rl.Color(95, 240, 145, 255)
    else:
      label = "YELLOW  ·  CAUTION"
      label_color = rl.Color(255, 205, 90, 255)

    rl.draw_text_ex(self._font, label, rl.Vector2(x + 112, y + 36), 44, 0, label_color)
    distance = float(state.distanceToStopPoint)
    if target_present and 0.0 < distance < 250.0:
      detail = f"STOP LINE  {distance:.0f} m"
    elif bool(state.rawObservationFresh):
      detail = "SIGNAL DETECTED"
    else:
      detail = "SIGNAL STATUS"
    rl.draw_text_ex(self._font_small, detail, rl.Vector2(x + 112, y + 110), 34, 0,
                    rl.Color(235, 235, 235, 220))
