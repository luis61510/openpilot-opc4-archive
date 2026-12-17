from opendbc.sunnypilot.car.tesla.speed_limit_controller import create_speed_wheel_frame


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
