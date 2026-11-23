"""Face tracking: find a face, then move the head so the face stays at the image center.

The camera is on the head, so this is closed-loop: each frame nudges the servos toward the
face, and the next frame shows how far is left. Everything except FaceDetector is pure logic.
"""

from pathlib import Path

from walle import config

CASCADE_NAME = "haarcascade_frontalface_default.xml"
CASCADE_FOLDERS = [
    Path("/usr/share/opencv4/haarcascades"),  # Debian's opencv-data package (the Pi)
    Path("/usr/share/opencv/haarcascades"),
]


def largest_face(faces):
    """The closest face is usually the biggest. Faces are (x, y, width, height)."""
    return max(faces, key=lambda face: face[2] * face[3]) if len(faces) else None


def face_error(face, frame_size):
    """How far the face center is from the image center, from -1 to 1 on each axis.

    Positive x means the face is right of center; positive y means it's below center.
    """
    x, y, width, height = face
    frame_width, frame_height = frame_size
    return (
        (x + width / 2 - frame_width / 2) / (frame_width / 2),
        (y + height / 2 - frame_height / 2) / (frame_height / 2),
    )


def _limit(name, angle):
    spec = config.SERVOS[name]
    return max(spec["min"], min(spec["max"], angle))


def _step(error, fov, sign):
    if abs(error) <= config.TRACK_DEADBAND:
        return 0.0
    step = config.TRACK_GAIN * error * fov / 2
    return sign * max(-config.TRACK_MAX_STEP, min(config.TRACK_MAX_STEP, step))


def track_step(angles, error):
    """Return head angles moved part of the way toward the face."""
    error_x, error_y = error
    return {
        "head_pan": _limit("head_pan", angles["head_pan"] + _step(error_x, config.CAMERA_FOV[0], config.PAN_SIGN)),
        "head_tilt": _limit("head_tilt", angles["head_tilt"] + _step(error_y, config.CAMERA_FOV[1], config.TILT_SIGN)),
    }


class HeadTracker:
    """Follows the largest face, and sweeps the head slowly when no face has been seen for a while."""

    def __init__(self, angles):
        self.angles = {"head_pan": float(angles["head_pan"]), "head_tilt": float(angles["head_tilt"])}
        self._last_seen = None
        self._last_update = None
        self._scan_direction = 1

    def reset(self, angles):
        """Continue from where the head actually is, after a gesture or the thinking pose."""
        self.angles = {"head_pan": float(angles["head_pan"]), "head_tilt": float(angles["head_tilt"])}
        self._last_update = None

    def update(self, faces, frame_size, now):
        """Return the head angles for this frame."""
        elapsed = 0.0 if self._last_update is None else min(now - self._last_update, 0.5)
        self._last_update = now
        face = largest_face(faces)
        if face is not None:
            self._last_seen = now
            self.angles = track_step(self.angles, face_error(face, frame_size))
        elif self._last_seen is None or now - self._last_seen >= config.FACE_LOST_SECONDS:
            self._scan(elapsed)
        return dict(self.angles)

    def _scan(self, elapsed):
        pan_spec = config.SERVOS["head_pan"]
        low = pan_spec["min"] + config.SCAN_MARGIN
        high = pan_spec["max"] - config.SCAN_MARGIN
        pan = self.angles["head_pan"] + self._scan_direction * config.SCAN_SPEED * elapsed
        if pan >= high:
            pan, self._scan_direction = high, -1
        elif pan <= low:
            pan, self._scan_direction = low, 1
        self.angles = {"head_pan": pan, "head_tilt": float(config.SERVOS["head_tilt"]["rest"])}


class TrackingStats:
    """Counts frames to report fps and how often a face was seen."""

    def __init__(self, now):
        self._started = now
        self._frames = 0
        self._face_frames = 0

    def add(self, saw_face, now):
        """Count one frame. Returns (fps, share of frames with a face) once per log period."""
        self._frames += 1
        self._face_frames += saw_face
        elapsed = now - self._started
        if elapsed < config.TRACKING_LOG_SECONDS:
            return None
        report = (self._frames / elapsed, self._face_frames / self._frames)
        self._started, self._frames, self._face_frames = now, 0, 0
        return report


def find_face_cascade():
    """Return the Haar face model path: pip OpenCV ships it in cv2.data, Debian in opencv-data."""
    if config.FACE_CASCADE:
        return config.FACE_CASCADE
    import cv2

    folders = list(CASCADE_FOLDERS)
    if hasattr(cv2, "data"):
        folders.insert(0, Path(cv2.data.haarcascades))
    for folder in folders:
        if (folder / CASCADE_NAME).exists():
            return str(folder / CASCADE_NAME)
    raise FileNotFoundError(f"{CASCADE_NAME} not found in {', '.join(map(str, folders))}. On the Pi: sudo apt install opencv-data")


class FaceDetector:
    """OpenCV Haar face detection on grayscale frames."""

    def __init__(self, cascade_path=None):
        import cv2

        path = cascade_path or find_face_cascade()
        self._cascade = cv2.CascadeClassifier(path)
        if self._cascade.empty():
            raise FileNotFoundError(f"couldn't load the face model {path}")

    def detect(self, gray):
        """Return faces as (x, y, width, height) tuples."""
        faces = self._cascade.detectMultiScale(gray, scaleFactor=1.2, minNeighbors=5, minSize=(30, 30))
        return [tuple(int(value) for value in face) for face in faces]
