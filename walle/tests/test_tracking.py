import numpy
import pytest

from walle import config
from walle.hw.servos import ServoGroup
from walle.tracking import (
    FaceDetector,
    HeadTracker,
    TrackingStats,
    face_error,
    find_face_cascade,
    largest_face,
    track_step,
)

SIZE = (320, 240)
CENTER = {"head_pan": 90, "head_tilt": 90}


def face_at(center_x, center_y, size=40):
    return (center_x - size // 2, center_y - size // 2, size, size)


def test_largest_face_picks_the_biggest():
    assert largest_face([]) is None
    assert largest_face([(0, 0, 20, 20), (50, 50, 60, 60), (10, 10, 30, 30)]) == (50, 50, 60, 60)


@pytest.mark.parametrize(
    "face, expected",
    [
        (face_at(160, 120), (0, 0)),
        (face_at(320, 120), (1, 0)),
        (face_at(0, 240), (-1, 1)),
        (face_at(240, 60), (0.5, -0.5)),
    ],
)
def test_face_error_is_relative_to_the_center(face, expected):
    assert face_error(face, SIZE) == pytest.approx(expected)


def test_track_step_ignores_small_errors():
    assert track_step(CENTER, (config.TRACK_DEADBAND / 2, -config.TRACK_DEADBAND / 2)) == CENTER


def test_track_step_turns_toward_the_face():
    angles = track_step(CENTER, (0.2, -0.2))
    expected_pan = config.TRACK_GAIN * 0.2 * config.CAMERA_FOV[0] / 2
    assert angles["head_pan"] == pytest.approx(90 + config.PAN_SIGN * expected_pan)
    assert (angles["head_tilt"] - 90) * config.TILT_SIGN < 0


def test_track_step_limits_each_move(monkeypatch):
    monkeypatch.setattr(config, "TRACK_MAX_STEP", 3)
    angles = track_step(CENTER, (1, 1))
    assert abs(angles["head_pan"] - 90) == config.TRACK_MAX_STEP
    assert abs(angles["head_tilt"] - 90) == config.TRACK_MAX_STEP


def test_track_step_respects_mounting_direction(monkeypatch):
    monkeypatch.setattr(config, "PAN_SIGN", -1)
    assert track_step(CENTER, (0.5, 0))["head_pan"] < 90


def test_track_step_stays_within_servo_limits():
    pan_max = config.SERVOS["head_pan"]["max"]
    angles = {"head_pan": pan_max, "head_tilt": 90}
    assert track_step(angles, (config.PAN_SIGN * 1, 0))["head_pan"] == pan_max


def test_tracker_follows_a_face_until_it_is_centered():
    tracker = HeadTracker(CENTER)
    # A face right of center: each frame moves the head, which moves the face toward the center.
    face_x = 280
    for frame in range(30):
        before = tracker.angles["head_pan"]
        tracker.update([face_at(face_x, 120)], SIZE, now=frame * 0.1)
        moved = tracker.angles["head_pan"] - before
        face_x -= config.PAN_SIGN * moved * (SIZE[0] / config.CAMERA_FOV[0])
    assert abs(face_error(face_at(round(face_x), 120), SIZE)[0]) <= config.TRACK_DEADBAND + 0.02


def test_tracker_holds_still_briefly_when_the_face_is_lost():
    tracker = HeadTracker(CENTER)
    tracker.update([face_at(200, 120)], SIZE, now=0)
    held = dict(tracker.angles)
    tracker.update([], SIZE, now=config.FACE_LOST_SECONDS / 2)
    assert tracker.angles == held


def test_tracker_scans_back_and_forth_without_a_face():
    tracker = HeadTracker(CENTER)
    pans = []
    for frame in range(400):
        pans.append(tracker.update([], SIZE, now=frame * 0.1)["head_pan"])
    spec = config.SERVOS["head_pan"]
    assert min(pans) == pytest.approx(spec["min"] + config.SCAN_MARGIN)
    assert max(pans) == pytest.approx(spec["max"] - config.SCAN_MARGIN)
    steps = numpy.diff(pans)
    assert numpy.max(numpy.abs(steps)) <= config.SCAN_SPEED * 0.1 + 1e-9


def test_tracker_scan_does_not_jump_after_a_long_pause():
    tracker = HeadTracker(CENTER)
    tracker.update([], SIZE, now=0)
    tracker.update([], SIZE, now=60)
    assert abs(tracker.angles["head_pan"] - 90) <= config.SCAN_SPEED * 0.5


def test_tracker_reset_continues_from_the_real_head_position():
    tracker = HeadTracker(CENTER)
    tracker.reset({"head_pan": 120, "head_tilt": 80})
    assert tracker.angles == {"head_pan": 120.0, "head_tilt": 80.0}


def test_tracking_stats_report_once_per_period():
    stats = TrackingStats(now=0)
    period = config.TRACKING_LOG_SECONDS
    reports = [stats.add(saw_face=frame % 2 == 0, now=frame * period / 100) for frame in range(1, 101)]
    assert reports[:-1] == [None] * 99
    fps, face_share = reports[-1]
    assert fps == pytest.approx(10)
    assert face_share == pytest.approx(0.5)


def test_servo_group_reports_its_angles():
    class Board:
        def set_angle(self, channel, angle):
            pass

    head = ServoGroup(config.HEAD_SERVOS, board=Board())
    assert head.angles == {name: config.SERVOS[name]["rest"] for name in config.HEAD_SERVOS}
    head.move({"head_pan": 100.4}, quiet=True)
    assert head.angles["head_pan"] == 100


def test_face_detector_loads_and_finds_nothing_in_a_blank_frame():
    assert find_face_cascade().endswith("haarcascade_frontalface_default.xml")
    detector = FaceDetector()
    assert detector.detect(numpy.zeros((240, 320), dtype=numpy.uint8)) == []


def test_face_detector_reports_a_missing_model(tmp_path):
    with pytest.raises(FileNotFoundError):
        FaceDetector(str(tmp_path / "missing.xml"))



def test_yunet_detector_loads_and_finds_nothing_in_a_blank_frame():
    from walle.tracking import YunetDetector, find_yunet_model

    try:
        find_yunet_model()
    except FileNotFoundError as error:
        pytest.skip(str(error))
    detector = YunetDetector()
    assert detector.detect(numpy.zeros((240, 320), dtype=numpy.uint8)) == []
    assert detector.detect(numpy.zeros((120, 160, 3), dtype=numpy.uint8)) == []  # other sizes and BGR work too


def test_missing_yunet_model_falls_back_to_haar(monkeypatch, tmp_path):
    from walle.tracking import open_face_detector

    monkeypatch.setattr(config, "FACE_DETECTOR", "yunet")
    monkeypatch.setattr(config, "YUNET_MODEL", str(tmp_path / "missing.onnx"))
    assert isinstance(open_face_detector(), FaceDetector)


def test_unknown_face_detector_is_refused(monkeypatch):
    from walle.tracking import open_face_detector

    monkeypatch.setattr(config, "FACE_DETECTOR", "magic")
    with pytest.raises(ValueError):
        open_face_detector()
