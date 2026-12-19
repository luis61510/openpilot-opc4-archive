from types import SimpleNamespace

from opendbc.sunnypilot.car.tesla.carstate_ext import CarStateExt
from opendbc.sunnypilot.car.tesla.speed_limit_controller import TeslaSpeedLimitController, create_speed_wheel_frame
from opendbc.sunnypilot.car.tesla.values import TeslaFlagsSP


def test_speed_wheel_frame_supports_coarse_five_and_fine_one_ticks():
  template = bytes((1, 0, 0, 0, 0, 0, 0, 0))
  assert create_speed_wheel_frame(template, 5)[3] == 5
  assert create_speed_wheel_frame(template, -5)[3] == 0x3B
  assert create_speed_wheel_frame(template, 1)[3] == 1
  assert create_speed_wheel_frame(template, -1)[3] == 0x3F


def test_speed_wheel_frame_rejects_non_supported_ticks():
  template = bytes((1, 0, 0, 0, 0, 0, 0, 0))
  for tick in (-4, -2, 0, 2, 4):
    try:
      create_speed_wheel_frame(template, tick)
    except ValueError:
      pass
    else:
      raise AssertionError(f"unexpectedly accepted tick {tick}")


def _controller_sends(current_kph, target_kph, configured=True, v_ego=10.0, gas_pressed=False):
  flags = TeslaFlagsSP.AUTO_SPEED_LIMIT if configured else 0
  controller = TeslaSpeedLimitController(SimpleNamespace(flags=flags))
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
      gasPressed=gas_pressed,
      vEgo=v_ego,
      cruiseState=SimpleNamespace(enabled=True, speedCluster=current_kph / 3.6),
    ),
  )
  car_control = SimpleNamespace(enabled=True, cruiseControl=SimpleNamespace(cancel=False))
  return controller.update(car_control, car_state, now_ns)


def test_controller_does_not_send_while_driver_accelerator_is_pressed():
  assert _controller_sends(100, 105, gas_pressed=True) == []


def _template_state():
  state = CarStateExt.__new__(CarStateExt)
  state.tesla_speed_button_template = None
  state.tesla_speed_button_template_nanos = 0
  state._tesla_speed_resume_wait_idle = False
  state.tesla_manual_speed_adjustment_counter = 0
  state.tesla_speed_auto_resume_gesture_counter = 0
  state._tesla_speed_resume_up_nanos = 0
  state._tesla_speed_resume_down_nanos = 0
  return state


def test_template_requires_right_wheel_released_and_idle():
  state = _template_state()
  pressed_idle = bytes((1, 0x20, 0, 0, 0, 0, 0, 0))
  released_idle = bytes((1, 0x10, 0, 0, 0, 0, 0, 0))

  state.update_speed_button_template(pressed_idle, 1_000_000_000)
  assert state.tesla_speed_button_template is None

  state.update_speed_button_template(released_idle, 1_100_000_000)
  assert state.tesla_speed_button_template == released_idle
  assert state.tesla_speed_button_template_nanos == 1_100_000_000


def test_physical_wheel_tick_invalidates_python_template():
  state = _template_state()
  released_idle = bytes((1, 0x10, 0, 0, 0, 0, 0, 0))
  physical_tick = bytes((1, 0x10, 0, 5, 0, 0, 0, 0))

  state.update_speed_button_template(released_idle, 1_000_000_000)
  assert state.tesla_speed_button_template == released_idle

  state.update_speed_button_template(physical_tick, 1_100_000_000)
  assert state.tesla_speed_button_template is None
  assert state.tesla_speed_button_template_nanos == 0
  assert state.tesla_manual_speed_adjustment_counter == 1

def test_residual_gap_uses_single_unit_ticks_instead_of_stalling():
  up = _controller_sends(100, 103)
  down = _controller_sends(100, 97)
  assert len(up) == 1 and up[0].dat[3] == 1
  assert len(down) == 1 and down[0].dat[3] == 0x3F


def test_gaps_of_five_or_more_use_five_unit_ticks():
  up = _controller_sends(100, 105)
  down = _controller_sends(100, 95)
  assert len(up) == 1 and up[0].dat[3] == 5
  assert len(down) == 1 and down[0].dat[3] == 0x3B

def test_controller_requires_vehicle_capability_and_waits_until_moving_for_up_ticks():
  assert _controller_sends(100, 105, configured=False) == []
  assert _controller_sends(0, 80, v_ego=0.0) == []
  up = _controller_sends(100, 105, v_ego=3.0)
  assert len(up) == 1 and up[0].dat[3] == 5


def test_controller_waits_for_speed_feedback_before_each_next_tick():
  controller = TeslaSpeedLimitController(SimpleNamespace(flags=TeslaFlagsSP.AUTO_SPEED_LIMIT))
  controller.sp_enabled_prev = True
  controller.assist_enabled_prev = True
  controller.planned_target_display = 113
  controller.target_stabilizing = False
  now_ns = 10_000_000_000

  car_state = SimpleNamespace(
    tesla_manual_speed_adjustment_counter=0,
    tesla_speed_auto_resume_gesture_counter=0,
    tesla_speed_limit_assist_enabled=True,
    tesla_speed_limit_target_valid=True,
    tesla_speed_limit_target=113 / 3.6,
    tesla_speed_units="KPH",
    tesla_autopilot_active=False,
    tesla_speed_button_template=bytes((1, 0, 0, 0, 0, 0, 0, 0)),
    tesla_speed_button_template_nanos=now_ns,
    out=SimpleNamespace(
      brakePressed=False,
      gasPressed=False,
      vEgo=10.0,
      cruiseState=SimpleNamespace(enabled=True, speedCluster=100 / 3.6),
    ),
  )
  car_control = SimpleNamespace(enabled=True, cruiseControl=SimpleNamespace(cancel=False))

  first = controller.update(car_control, car_state, now_ns)
  assert len(first) == 1
  assert first[0].address == 0x3C2 and first[0].src == 1
  assert first[0].dat[3] == 5

  # No vehicle speed feedback yet: never send a second press.
  assert controller.update(car_control, car_state, now_ns + 600_000_000) == []

  # The cluster set speed moved by five; only now may the next press be sent.
  car_state.out.cruiseState.speedCluster = 105 / 3.6
  second = controller.update(car_control, car_state, now_ns + 700_000_000)
  assert len(second) == 1 and second[0].dat[3] == 5

  car_state.out.cruiseState.speedCluster = 110 / 3.6
  third = controller.update(car_control, car_state, now_ns + 1_300_000_000)
  assert len(third) == 1 and third[0].dat[3] == 1

  car_state.out.cruiseState.speedCluster = 113 / 3.6
  assert controller.update(car_control, car_state, now_ns + 1_900_000_000) == []


def _manual_override_fixture():
  controller = TeslaSpeedLimitController(SimpleNamespace(flags=TeslaFlagsSP.AUTO_SPEED_LIMIT))
  controller.planned_target_display = 105
  controller.target_stabilizing = False
  controller.sp_enabled_prev = True
  controller.assist_enabled_prev = True
  controller.manual_adjustment_counter_seen = 0
  controller.resume_gesture_counter_seen = 0
  now_ns = 20_000_000_000
  car_state = SimpleNamespace(
    tesla_manual_speed_adjustment_counter=0,
    tesla_speed_auto_resume_gesture_counter=0,
    tesla_speed_limit_assist_enabled=True,
    tesla_speed_limit_target_valid=True,
    tesla_speed_limit_target=105 / 3.6,
    tesla_speed_units="KPH",
    tesla_autopilot_active=False,
    tesla_speed_button_template=bytes((1, 0, 0, 0, 0, 0, 0, 0)),
    tesla_speed_button_template_nanos=now_ns,
    out=SimpleNamespace(
      brakePressed=False,
      vEgo=10.0,
      cruiseState=SimpleNamespace(enabled=True, speedCluster=100 / 3.6),
    ),
  )
  car_control = SimpleNamespace(enabled=True, cruiseControl=SimpleNamespace(cancel=False))
  return controller, car_state, car_control, now_ns


def test_manual_wheel_input_cancels_pending_press_and_latches_override():
  controller, car_state, car_control, now_ns = _manual_override_fixture()
  controller.pending_direction = 1
  controller.pending_since_nanos = now_ns - 100_000_000
  controller.pending_speed_display = 100
  car_state.tesla_manual_speed_adjustment_counter = 1

  assert controller.update(car_control, car_state, now_ns) == []
  assert controller.manual_override_active
  assert controller.pending_direction == 0
  assert controller.pending_since_nanos == 0
  assert controller.remaining_steps == 0


def test_manual_wheel_input_on_op_engagement_cycle_wins_over_start_reset():
  controller, car_state, car_control, now_ns = _manual_override_fixture()
  controller.sp_enabled_prev = False
  car_state.tesla_manual_speed_adjustment_counter = 1

  assert controller.update(car_control, car_state, now_ns) == []
  assert controller.manual_override_active


def test_opposite_direction_resume_gesture_clears_override_with_feedback_guard():
  controller, car_state, car_control, now_ns = _manual_override_fixture()
  controller.manual_override_active = True
  car_state.tesla_manual_speed_adjustment_counter = 2
  car_state.tesla_speed_auto_resume_gesture_counter = 1
  car_state.tesla_speed_limit_target_valid = False

  assert controller.update(car_control, car_state, now_ns) == []
  assert not controller.manual_override_active
  assert controller.manual_resume_feedback_guard_until_nanos == now_ns + 1_200_000_000


def test_additional_manual_wheel_input_does_not_clear_existing_override():
  controller, car_state, car_control, now_ns = _manual_override_fixture()
  controller.manual_override_active = True
  car_state.tesla_manual_speed_adjustment_counter = 1

  assert controller.update(car_control, car_state, now_ns) == []
  assert controller.manual_override_active
