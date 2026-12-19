"""Onroad traffic-light status overlay driven by trafficRadarState."""

import time

import raylib_nb as rl

from openpilot.common.constants import CV
from openpilot.selfdrive.ui.ui_state import ui_state
from openpilot.system.ui.lib.application import gui_app, FontWeight


class TrafficLightRenderer:
  """Render fresh Tesla traffic-light state without affecting longitudinal control."""

  def __init__(self):
    self._font = gui_app.font(FontWeight.SEMI_BOLD)
    self._font_small = gui_app.font(FontWeight.MEDIUM)
    self._speed_font = gui_app.font(FontWeight.BOLD)

  def _render_cruise_speed_sign(self, rect: rl.Rectangle) -> None:
    """Show only Tesla's current cruise set-speed digits above the traffic-light card."""
    sm = ui_state.sm
    service = "carState"
    if not (sm.seen[service] and sm.alive[service] and sm.valid[service]):
      return

    cruise = sm[service].cruiseState
    cruise_speed = float(cruise.speedCluster)
    if not bool(cruise.enabled) or cruise_speed <= 0.0:
      return

    speed_conversion = CV.MS_TO_KPH if ui_state.is_metric else CV.MS_TO_MPH
    speed_text = str(round(cruise_speed * speed_conversion))

    card_w = 452.0
    card_x = rect.x + (rect.width - card_w) / 2.0
    card_y = rect.y + 80.0
    font_size = 48.0 if len(speed_text) <= 2 else 40.0
    text_size = rl.measure_text_ex(self._speed_font, speed_text, font_size, 0)
    text_position = rl.Vector2(
      card_x + card_w / 2.0 - text_size.x / 2.0,
      card_y - text_size.y - 10.0,
    )
    rl.draw_text_ex(self._speed_font, speed_text, text_position, font_size, 0, rl.Color(255, 255, 255, 255))

  def render(self, rect: rl.Rectangle) -> None:
    # Cruise-speed display is independent of traffic-light recognition and
    # remains visible above the card whenever Tesla cruise control is enabled.
    self._render_cruise_speed_sign(rect)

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
    x = rect.x + (rect.width - card_w) / 2
    y = rect.y + 80
    card = rl.Rectangle(x, y, card_w, card_h)
    rl.draw_rectangle_rounded(card, 0.16, 8, rl.Color(0, 0, 0, 190))
    rl.draw_rectangle_rounded_lines_ex(card, 0.16, 16, 4, rl.Color(255, 255, 255, 70))

    # Three horizontally aligned circular lamps at the top-center of the screen.
    # Existing CAN/detection state continues to drive the active/inactive colors.
    lamp_radius = 26
    lamp_centers = (x + 92, x + card_w / 2, x + card_w - 92)
    for cx, color in zip(lamp_centers, (red, yellow, green)):
      rl.draw_circle(int(cx), int(y + 62), lamp_radius, color)

    if light_state == 1 or (light_state == 0 and target_present):
      label = "RED  ·  STOP"
      label_color = rl.Color(255, 95, 95, 255)
    elif light_state == 2:
      label = "GREEN  ·  GO"
      label_color = rl.Color(95, 240, 145, 255)
    else:
      label = "YELLOW  ·  CAUTION"
      label_color = rl.Color(255, 205, 90, 255)

    rl.draw_text_ex(self._font, label, rl.Vector2(x + 28, y + 112), 34, 0, label_color)
    distance = float(state.distanceToStopPoint)
    if target_present and 0.0 < distance < 250.0:
      detail = f"STOP LINE  {distance:.0f} m"
    elif bool(state.rawObservationFresh):
      detail = "SIGNAL DETECTED"
    else:
      detail = "SIGNAL STATUS"
    rl.draw_text_ex(self._font_small, detail, rl.Vector2(x + 28, y + 158), 28, 0,
                    rl.Color(235, 235, 235, 220))
