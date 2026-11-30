"""Camera image handling (no camera needed)."""

import pytest

from walle import config
from walle.hw.camera import _to_gray, capture_size

cv2 = pytest.importorskip("cv2")
np = pytest.importorskip("numpy")


@pytest.mark.parametrize("rotate, size", [(0, (320, 240)), (90, (240, 320)), (180, (320, 240)), (270, (240, 320))])
def test_capture_size_swaps_for_quarter_turns(rotate, size):
    assert capture_size(rotate) == size


def _portrait_frame():
    """A BGR frame from the sideways camera, with a white dot in its top-left corner."""
    width, height = capture_size(270)
    frame = np.zeros((height, width, 3), dtype=np.uint8)
    frame[:10, :10] = 255
    return frame


def test_rotate_270_turns_the_image_counterclockwise():
    gray = _to_gray(_portrait_frame(), cv2.COLOR_BGR2GRAY, 270)
    assert (gray.shape[1], gray.shape[0]) == config.CAMERA_SIZE
    assert gray[-1, 0] == 255  # top-left moves to bottom-left
    assert gray[0, 0] == 0


def test_rotate_90_turns_the_image_clockwise():
    gray = _to_gray(_portrait_frame(), cv2.COLOR_BGR2GRAY, 90)
    assert gray[0, -1] == 255  # top-left moves to top-right


def test_no_rotation_keeps_the_frame():
    frame = np.zeros((240, 320, 3), dtype=np.uint8)
    frame[0, 0] = 255
    gray = _to_gray(frame, cv2.COLOR_BGR2GRAY)
    assert gray.shape == (240, 320) and gray[0, 0] == 255
