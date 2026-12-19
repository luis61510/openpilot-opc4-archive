from opendbc.sunnypilot.car.tesla.carstate_ext import CarStateExt


def _car_state_ext():
  state = CarStateExt.__new__(CarStateExt)
  state.tesla_speed_button_template = None
  state.tesla_speed_button_template_nanos = 0
  state.tesla_manual_speed_adjustment_counter = 0
  state.tesla_speed_auto_resume_gesture_counter = 0
  state._tesla_speed_resume_up_nanos = 0
  state._tesla_speed_resume_down_nanos = 0
  state._tesla_speed_resume_wait_idle = False
  return state


def _wheel_frame(tick):
  data = bytearray((1, 0, 0, 0, 0, 0, 0, 0))
  data[3] = tick & 0x3F
  return bytes(data)


def test_only_supported_wheel_ticks_count_as_manual_adjustments():
  state = _car_state_ext()
  for tick in (2, -2, 4, -4, 6, -6, 31, -32):
    state.update_speed_button_template(_wheel_frame(tick), 1_000_000_000)
  assert state.tesla_manual_speed_adjustment_counter == 0
  assert state.tesla_speed_auto_resume_gesture_counter == 0


def test_opposite_direction_gesture_is_consumed_until_idle_frame():
  state = _car_state_ext()
  state.update_speed_button_template(_wheel_frame(1), 1_000_000_000)
  state.update_speed_button_template(_wheel_frame(-1), 2_000_000_000)
  assert state.tesla_manual_speed_adjustment_counter == 2
  assert state.tesla_speed_auto_resume_gesture_counter == 1
  assert state._tesla_speed_resume_wait_idle

  state.update_speed_button_template(_wheel_frame(1), 2_100_000_000)
  assert state.tesla_manual_speed_adjustment_counter == 2
  assert state.tesla_speed_auto_resume_gesture_counter == 1

  state.update_speed_button_template(_wheel_frame(0), 2_200_000_000)
  assert not state._tesla_speed_resume_wait_idle
  assert state.tesla_speed_button_template == _wheel_frame(0)
  assert state.tesla_speed_button_template_nanos == 2_200_000_000


def test_opposite_direction_outside_gesture_window_does_not_resume():
  state = _car_state_ext()
  state.update_speed_button_template(_wheel_frame(1), 1_000_000_000)
  state.update_speed_button_template(_wheel_frame(-1), 2_600_000_001)
  assert state.tesla_manual_speed_adjustment_counter == 2
  assert state.tesla_speed_auto_resume_gesture_counter == 0
  assert not state._tesla_speed_resume_wait_idle


def test_non_monotonic_wheel_timestamps_do_not_form_resume_gesture():
  state = _car_state_ext()
  state.update_speed_button_template(_wheel_frame(1), 2_000_000_000)
  state.update_speed_button_template(_wheel_frame(-1), 1_000_000_000)
  assert state.tesla_manual_speed_adjustment_counter == 2
  assert state.tesla_speed_auto_resume_gesture_counter == 0
