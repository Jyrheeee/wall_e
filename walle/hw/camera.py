"""Camera on the head. Only the vision process uses this. Frames are grayscale CAMERA_SIZE arrays."""

import logging
import sys

from walle import config

log = logging.getLogger(__name__)


ROTATIONS = (0, 90, 180, 270)


def capture_size(rotate):
    """Size to capture so the image is CAMERA_SIZE after turning it `rotate` degrees."""
    width, height = config.CAMERA_SIZE
    return (height, width) if rotate in (90, 270) else (width, height)


def _to_gray(frame, conversion, rotate=0):
    import cv2

    gray = cv2.cvtColor(frame, conversion)
    if rotate:
        turns = {90: cv2.ROTATE_90_CLOCKWISE, 180: cv2.ROTATE_180, 270: cv2.ROTATE_90_COUNTERCLOCKWISE}
        gray = cv2.rotate(gray, turns[rotate])
    if (gray.shape[1], gray.shape[0]) != config.CAMERA_SIZE:
        gray = cv2.resize(gray, config.CAMERA_SIZE)
    return gray


class PiCamera:
    """Raspberry Pi Camera Module 3 (on the head) through picamera2, turned by CAMERA_ROTATE."""

    def __init__(self):
        import cv2
        from picamera2 import Picamera2

        if config.CAMERA_ROTATE not in ROTATIONS:
            raise ValueError(f"CAMERA_ROTATE must be one of {ROTATIONS}, not {config.CAMERA_ROTATE!r}")
        self._rotate = config.CAMERA_ROTATE
        self._conversion = cv2.COLOR_BGR2GRAY  # picamera2's "RGB888" is stored as BGR
        self._camera = Picamera2()
        streams = {"main": {"size": capture_size(self._rotate), "format": "RGB888"}}
        if config.CAMERA_SENSOR_SIZE:
            streams["raw"] = {"size": config.CAMERA_SENSOR_SIZE}
        self._camera.configure(self._camera.create_video_configuration(**streams))
        self._camera.start()

    def read(self):
        return _to_gray(self._camera.capture_array(), self._conversion, self._rotate)

    def close(self):
        self._camera.stop()
        self._camera.close()


class OpenCvCamera:
    """A laptop webcam through OpenCV. It isn't on the head, so CAMERA_ROTATE doesn't apply."""

    def __init__(self, index=None):
        import cv2

        self._conversion = cv2.COLOR_BGR2GRAY
        # On Windows the default backend took 12 s to open the webcam; DirectShow takes about 1 s.
        backend = cv2.CAP_DSHOW if sys.platform == "win32" else cv2.CAP_ANY
        self._capture = cv2.VideoCapture(config.CAMERA_INDEX if index is None else index, backend)
        if not self._capture.isOpened():
            raise OSError(f"webcam {config.CAMERA_INDEX} didn't open")
        self._capture.set(cv2.CAP_PROP_FRAME_WIDTH, config.CAMERA_SIZE[0])
        self._capture.set(cv2.CAP_PROP_FRAME_HEIGHT, config.CAMERA_SIZE[1])

    def read(self):
        """Return a grayscale frame, or None if the webcam gave nothing."""
        ok, frame = self._capture.read()
        return _to_gray(frame, self._conversion) if ok else None

    def close(self):
        self._capture.release()


def open_camera():
    """Return a camera, or None when face tracking is off."""
    if config.CAMERA == "none":
        return None
    if config.CAMERA == "picamera2":
        return PiCamera()
    if config.CAMERA == "opencv":
        return OpenCvCamera()
    raise ValueError(f'WALLE_CAMERA must be "picamera2", "opencv", or "none", not {config.CAMERA!r}')
