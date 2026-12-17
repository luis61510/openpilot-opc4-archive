from types import SimpleNamespace

from opendbc.sunnypilot.car.tesla.speed_limit_controller import TeslaSpeedLimitController, create_speed_wheel_frame


def test_fixed_speed_wheel_ticks_are_only_plus_or_minus_five():
  template = bytes((1, 0, 0, 0, 0, 0, 0, 0))
  assert create_speed_wheel_frame(template, 5)[3] == 5
  assert create_speed_wheel_frame(template, -5)[3] == 0x3B


def test_fixed_speed_wheel_rejects_one_and_four_unit_ticks():
  template = bytes((1, 0, 0, 0, 0, 0, 0, 0))
  for tick in (-4, -1, 1, 4):
    try:
      create_speed_wheel_frame(template, tick)
    except ValueError:
      pass
    else:
      raise AssertionError(f"unexpectedly accepted tick {tick}")

def _controller_sends(current_kph, target_kph):
  controller = TeslaSpeedLimitController(SimpleNamespace(flags=0))
  controller.sp_enabled_prev = True
  controller.assist_enabled_prev = True
  controller.planned_target_display = target_kph
  controller.target_stabilizing = False
  now_ns = 10_000_000_000
  car_state = SimpleNamespace(
    tesla_manual_speed_adjustment_counter=0,
    tesla_speed_auto_resume_gesture_counter=0,
    tesla_speed_limit_assist_enabled=True,
    tesla_speed_limit_target_valid=True,
    tesla_speed_limit_target=target_kph / 3.6,
    tesla_speed_units="KPH",
    tesla_autopilot_active=False,
    tesla_speed_button_template=bytes((1, 0, 0, 0, 0, 0, 0, 0)),
    tesla_speed_button_template_nanos=now_ns,
    out=SimpleNamespace(
      brakePressed=False,
      cruiseState=SimpleNamespace(enabled=True, speedCluster=current_kph / 3.6),
    ),
  )
  car_control = SimpleNamespace(enabled=True, cruiseControl=SimpleNamespace(cancel=False))
  return controller.update(car_control, car_state, now_ns)


def test_fixed_step_does_not_send_when_residual_is_smaller_than_five():
  assert _controller_sends(100, 103) == []


def test_fixed_step_sends_exactly_plus_or_minus_five():
  up = _controller_sends(100, 105)
  down = _controller_sends(100, 95)
  assert len(up) == 1 and up[0].dat[3] == 5
  assert len(down) == 1 and down[0].dat[3] == 0x3B
