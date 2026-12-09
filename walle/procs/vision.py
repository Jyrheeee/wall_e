"""Vision process: owns the camera and the head servos.

Priority each loop: head gesture > thinking pose (LLM or whisper running) > the right stick in
controller mode > face tracking.
"""

import logging
import time

from walle import config
from walle.gamepad import MANUAL_INDEX, is_fresh, step_angles
from walle.hw.camera import open_camera
from walle.hw.servos import ServoGroup
from walle.procs.common import get_message, play_keyframes, report_ready, setup_child
from walle.tracking import HeadTracker, TrackingStats, open_face_detector

log = logging.getLogger(__name__)


def is_current(command, latest_command):
    """Gestures from commands stop when a newer command arrives. Chat gestures (None) always play."""
    return command is None or command == latest_command


def manual_head_step(angles, values, updated_at, now, seconds):
    """Head angles after `seconds` of right-stick motion, or {} when there is nothing to move."""
    if not is_fresh(updated_at, now, config.CONTROLLER_TIMEOUT):
        return {}
    speeds = {name: values[MANUAL_INDEX[name]] for name in config.HEAD_SERVOS}
    return step_angles(angles, speeds, seconds)


def _open_tracking():
    """Return (camera, detector), or None when tracking is off or the camera can't open."""
    try:
        camera = open_camera()
        if camera is None:
            log.info("face tracking off (WALLE_CAMERA=none)")
            return None
        import cv2

        # Splitting each frame over more threads wastes CPU (and heats the Pi) for little speed.
        cv2.setNumThreads(config.TRACK_CV_THREADS)
        return camera, open_face_detector()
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
    rests = channels.rest_requests.value
    last_manual = time.monotonic()
    next_frame = 0.0  # when the next tracking frame is due

    report_ready(channels, "vision")
    try:
        while not channels.estop.is_set():
            controller_mode = channels.controller_mode.is_set()
            tracking_now = tracking is not None and not channels.thinking.is_set() and not controller_mode
            # When tracking, wait for gestures only until the next frame is due (TRACK_FPS).
            timeout = max(0.0, next_frame - time.monotonic()) if tracking_now else config.TICK_SECONDS
            message = get_message(channels.head_q, timeout=timeout)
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
            # Controller mode: the right stick moves the head, and "+" puts it at rest.
            if controller_mode:
                now = time.monotonic()
                if mode != "manual":
                    mode, last_manual = "manual", now
                if channels.rest_requests.value != rests:
                    rests = channels.rest_requests.value
                    head.rest()
                moved = manual_head_step(head.angles, channels.manual[:], channels.manual_at.value,
                                         now, min(now - last_manual, 0.1))
                last_manual = now
                if moved:
                    head.move(moved, quiet=True)
                continue
            rests = channels.rest_requests.value
            if tracking is None:
                if mode != "rest":
                    head.rest()
                    mode = "rest"
                continue

            if mode != "tracking":
                tracker.reset(head.angles)
                mode = "tracking"
            if time.monotonic() < next_frame:
                continue
            next_frame = time.monotonic() + 1 / config.TRACK_FPS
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
