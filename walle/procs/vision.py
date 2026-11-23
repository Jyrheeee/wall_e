"""Vision process: owns the camera and the head servos.

Priority each loop: head gesture > thinking pose (LLM or whisper running) > face tracking.
"""

import logging
import time

from walle import config
from walle.hw.camera import open_camera
from walle.hw.servos import ServoGroup
from walle.procs.common import get_message, play_keyframes, report_ready, setup_child
from walle.tracking import FaceDetector, HeadTracker, TrackingStats

log = logging.getLogger(__name__)


def is_current(command, latest_command):
    """Gestures from commands stop when a newer command arrives. Chat gestures (None) always play."""
    return command is None or command == latest_command


def _open_tracking():
    """Return (camera, detector), or None when tracking is off or the camera can't open."""
    try:
        camera = open_camera()
        if camera is None:
            log.info("face tracking off (WALLE_CAMERA=none)")
            return None
        return camera, FaceDetector()
    except Exception as error:  # picamera2 raises several kinds of errors when no camera is attached
        log.warning("face tracking off: %s", error)
        return None


def run(channels):
    setup_child(channels)
    head = ServoGroup(config.HEAD_SERVOS)
    head.rest()
    tracking = _open_tracking()
    tracker = HeadTracker(head.angles)
    stats = TrackingStats(time.monotonic())
    mode = "rest"

    report_ready(channels, "vision")
    try:
        while not channels.estop.is_set():
            tracking_now = tracking is not None and not channels.thinking.is_set()
            # When tracking, the camera read paces the loop, so don't also wait for gestures.
            message = get_message(channels.head_q, timeout=0 if tracking_now else config.TICK_SECONDS)
            if message is not None:
                command, gesture = message

                def gesture_stopped():
                    return channels.estop.is_set() or not is_current(command, channels.command_id.value)

                # A gesture from a command that was replaced (by "stop", say) is skipped or cut short.
                if not gesture_stopped():
                    play_keyframes(head, config.HEAD_GESTURES[gesture], gesture_stopped)
                    mode = "gesture"
                continue
            # Tracking pauses while the LLM or whisper runs, and the head shows a thinking pose instead.
            if channels.thinking.is_set():
                if mode != "thinking":
                    head.move(config.THINKING_POSE)
                    mode = "thinking"
                continue
            if tracking is None:
                if mode != "rest":
                    head.rest()
                    mode = "rest"
                continue

            if mode != "tracking":
                tracker.reset(head.angles)
                mode = "tracking"
            camera, detector = tracking
            frame = camera.read()
            if frame is None:
                time.sleep(config.TICK_SECONDS)
                continue
            faces = detector.detect(frame)
            now = time.monotonic()
            head.move(tracker.update(faces, config.CAMERA_SIZE, now), quiet=True)
            report = stats.add(bool(faces), now)
            if report is not None:
                log.info("tracking %.1f fps, face in %.0f%% of frames", report[0], report[1] * 100)
    finally:
        if tracking is not None:
            tracking[0].close()
        head.close()
        log.info("vision stopped")
