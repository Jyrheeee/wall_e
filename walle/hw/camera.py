"""Camera on the head. Only the vision process uses this. Frames are grayscale CAMERA_SIZE arrays."""

import logging
import sys

from walle import config

log = logging.getLogger(__name__)


def _to_gray(frame, conversion):
    import cv2

    gray = cv2.cvtColor(frame, conversion)
    if (gray.shape[1], gray.shape[0]) != config.CAMERA_SIZE:
        gray = cv2.resize(gray, config.CAMERA_SIZE)
    return cv2.flip(gray, -1) if config.CAMERA_FLIP else gray


class PiCamera:
    """Raspberry Pi Camera Module 3 through picamera2. Not tested on the Pi yet."""

    def __init__(self):
        import cv2
        from picamera2 import Picamera2

        self._conversion = cv2.COLOR_BGR2GRAY  # picamera2's "RGB888" is stored as BGR
        self._camera = Picamera2()
        self._camera.configure(
            self._camera.create_video_configuration(main={"size": config.CAMERA_SIZE, "format": "RGB888"})
        )
        self._camera.start()

    def read(self):
        return _to_gray(self._camera.capture_array(), self._conversion)

    def close(self):
        self._camera.stop()
        self._camera.close()


class OpenCvCamera:
    """A laptop webcam through OpenCV."""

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
