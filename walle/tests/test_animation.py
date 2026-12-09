import pytest

from walle.animation import IDLE_ANIMATIONS, TALKING_SYMBOLS, Frame, animation, frame_index, view, wave
from walle.hw.display import SYMBOLS


def test_every_symbol_has_an_animation():
    assert set(IDLE_ANIMATIONS) == set(SYMBOLS)


@pytest.mark.parametrize("symbol", SYMBOLS)
def test_animations_loop_through_several_frames_of_their_symbol(symbol):
    steps = animation(symbol)
    assert len(steps) > 1
    assert all(frame.symbol == symbol and seconds > 0 for frame, seconds in steps)
    assert len({frame for frame, _ in steps}) > 1  # something actually moves


def test_faces_blink_and_rest_with_open_eyes():
    for symbol in TALKING_SYMBOLS:
        steps = animation(symbol)
        assert steps[0] == (Frame(symbol), steps[0][1])
        assert any(frame.eyes == 0 for frame, _ in steps)
        open_time = sum(seconds for frame, seconds in steps if frame.eyes == 1)
        assert open_time > 0.9 * sum(seconds for _, seconds in steps)  # blinks are short


def test_talking_moves_only_the_mouth():
    for symbol in TALKING_SYMBOLS:
        steps = animation(symbol, talking=True)
        mouths = [frame.mouth for frame, _ in steps]
        assert mouths[0] == 0.0 and max(mouths) == 1.0  # starts closed, opens fully
        assert len(set(mouths)) >= 4  # in-between frames keep it smooth
        assert all(frame.eyes == 1 for frame, _ in steps)


def test_symbols_without_a_mouth_keep_their_animation_while_talking():
    assert animation("stars", talking=True) == animation("stars")
    assert view("stars", speaking=True) == ("stars", False)
    assert view("smile", speaking=True) == ("smile", True)
    assert view("smile", speaking=False) == ("smile", False)


def test_unknown_symbol_is_rejected():
    with pytest.raises(ValueError):
        animation("heart")


def test_frame_index_follows_the_durations_and_loops():
    durations = (1.0, 0.5, 0.25)
    assert frame_index(durations, 0.0) == 0
    assert frame_index(durations, 0.99) == 0
    assert frame_index(durations, 1.0) == 1
    assert frame_index(durations, 1.6) == 2
    assert frame_index(durations, 1.75) == 0  # starts over
    assert frame_index(durations, 1.75 * 3 + 1.2) == 1


def test_frame_index_handles_a_single_frame():
    assert frame_index((0.5,), 12.3) == 0


def test_wave_goes_from_zero_to_one_and_back():
    assert wave(0.0) == pytest.approx(0.0)
    assert wave(0.5) == pytest.approx(1.0)
    assert wave(0.25, offset=0.25) == pytest.approx(1.0)
    assert wave(1.0) == pytest.approx(0.0)


def test_thinking_face_fills_its_dots_one_by_one_then_blinks():
    steps = animation("thinking_face")
    dots = [round(frame.phase * 4) for frame, _ in steps if frame.eyes == 1]
    assert dots[:8] == [0, 1, 2, 3, 0, 1, 2, 3]
    assert any(frame.eyes == 0 for frame, _ in steps)
    assert "thinking_face" not in TALKING_SYMBOLS
