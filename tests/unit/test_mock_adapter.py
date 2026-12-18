import math

import pytest

from helpers import FakeClock
from robot_bridge.adapters.mock import MockAdapter


def test_starts_at_origin_and_is_ready() -> None:
    adapter = MockAdapter(clock=FakeClock())
    assert adapter.name == "mock"
    assert adapter.is_ready()
    odometry = adapter.read_odometry()
    assert (odometry.x_m, odometry.y_m, odometry.theta_rad) == (0.0, 0.0, 0.0)


def test_straight_line_integration() -> None:
    clock = FakeClock()
    adapter = MockAdapter(clock=clock)
    adapter.start_motion(0.1, 0.0)
    clock.advance(2.0)
    adapter.stop()
    clock.advance(5.0)
    odometry = adapter.read_odometry()
    assert odometry.x_m == pytest.approx(0.2)
    assert odometry.y_m == pytest.approx(0.0)
    assert odometry.linear_mps == 0.0


def test_rotation_in_place_wraps_heading() -> None:
    clock = FakeClock()
    adapter = MockAdapter(clock=clock)
    adapter.start_motion(0.0, 1.0)
    clock.advance(math.pi + 0.5)
    odometry = adapter.read_odometry()
    assert odometry.theta_rad == pytest.approx(-math.pi + 0.5)
    assert odometry.x_m == pytest.approx(0.0)
    assert odometry.angular_radps == 1.0


def test_arc_integration_matches_closed_form() -> None:
    clock = FakeClock()
    adapter = MockAdapter(clock=clock)
    adapter.start_motion(0.1, 0.5)
    clock.advance(1.0)
    odometry = adapter.read_odometry()
    assert odometry.x_m == pytest.approx(0.2 * math.sin(0.5))
    assert odometry.y_m == pytest.approx(0.2 * (1 - math.cos(0.5)))
    assert odometry.theta_rad == pytest.approx(0.5)
