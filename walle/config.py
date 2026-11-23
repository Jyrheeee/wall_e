"""Project settings. Importing this module has no side effects.

Values marked "calibrate" are placeholders until the Pi and the printed body are ready.
"""

import os
import sys

# Mock motors and servos log instead of moving. Real drivers come in step 9, so mock is the default.
MOCK = os.environ.get("WALLE_MOCK", "1") != "0"

# Display: "window" (laptop), "framebuffer" (PiTFT on the Pi), or "log" (tests, headless).
DISPLAY = os.environ.get("WALLE_DISPLAY", "window")
PITFT_SIZE = (320, 240)
# The Pi's DRM driver (ili9341drmfb) exposes the 2.8" capacitive PiTFT as fb0, RGB565.
PITFT_FRAMEBUFFER = os.environ.get("WALLE_FRAMEBUFFER", "/dev/fb0")
# The console is mapped to the PiTFT (fbcon=map:10), so redraw now and then to cover its text.
PITFT_REDRAW_SECONDS = 1.0
WINDOW_SCALE = 2

# GPIO (BCM numbers). Buttons use pull-ups, so a pressed button reads 0.
# Motor pins come from the Lab 3 code (~/two_wheel.py) on the Pi.
MOTOR_PINS = {
    "left": {"in1": 6, "in2": 5, "pwm": 13},
    "right": {"in1": 20, "in2": 21, "pwm": 16},
}
PITFT_BUTTON_PINS = (17, 22, 23, 27)
PUSH_TO_TALK_PIN = 17  # proposed: a PiTFT button
ESTOP_PIN = 26  # proposed: the external button wired in the lab

# Speech: "espeak" or "log".
SPEECH = os.environ.get("WALLE_SPEECH", "espeak")
ESPEAK_COMMAND = os.environ.get("WALLE_ESPEAK", "espeak-ng")
ESPEAK_ARGS = ["-v", "en-us", "-p", "70", "-s", "150"]  # a higher pitch fits WALL-E
# ALSA devices by name, because card numbers can change after a reboot (`aplay -L`, `arecord -L`).
SPEAKER_DEVICE = os.environ.get("WALLE_SPEAKER")  # None plays on the default device
MIC_DEVICE = os.environ.get("WALLE_MIC", "plughw:CARD=Device,DEV=0")  # USB mic (MI-305) on the Pi

# Voice input. Microphone: "arecord" (Pi), "sounddevice" (laptop), "file" (replays MIC_FILE), "none" (off).
MIC_BACKEND = os.environ.get("WALLE_MIC_BACKEND", "arecord" if sys.platform.startswith("linux") else "sounddevice")
MIC_FILE = os.environ.get("WALLE_MIC_FILE")  # a 16 kHz mono WAV, for tests without speaking
SAMPLE_RATE = 16000  # whisper needs 16 kHz mono
MAX_RECORD_SECONDS = 8
MIN_SPEECH_SECONDS = 0.3
SILENCE_RMS = 150  # calibrate: 16-bit RMS below this counts as silence (check with the Pi mic test)
WHISPER_CLI = os.environ.get("WALLE_WHISPER_CLI")  # None searches the usual places (see walle/stt.py)
WHISPER_MODEL = os.environ.get("WALLE_WHISPER_MODEL")
WHISPER_THREADS = 4
# Words whisper should expect. Set after measuring with walle/tests/eval_voice.py.
WHISPER_PROMPT = None

# LLM server
LLM_URL = "http://127.0.0.1:8080"
LLM_TIMEOUT_S = 30
LLM_TEMPERATURE = 0
LLM_CHAT_MAX_TOKENS = 48
LLM_MATH_MAX_TOKENS = 30
LLM_HISTORY_TURNS = 2

# How often loops check for an emergency stop or a new command.
TICK_SECONDS = 0.05

# Wheels
DRIVE_SPEED = 0.6  # calibrate: motor power from -1 to 1
TURN_SECONDS_PER_DEGREE = 1 / 90  # calibrate: time to turn 1 degree in place

# Servos on the PCA9685. Angles are logical: for shoulders, 0 is arm down and 180 is arm up.
# "inverted" flips the direction for a servo that is mounted mirrored.
SERVOS = {
    "head_pan": {"channel": 0, "min": 30, "max": 150, "rest": 90, "inverted": False},  # calibrate
    "head_tilt": {"channel": 1, "min": 60, "max": 120, "rest": 90, "inverted": False},  # calibrate
    "left_shoulder": {"channel": 2, "min": 0, "max": 180, "rest": 0, "inverted": False},  # calibrate
    "right_shoulder": {"channel": 3, "min": 0, "max": 180, "rest": 0, "inverted": True},  # calibrate
}
HEAD_SERVOS = ("head_pan", "head_tilt")
ARM_SERVOS = ("left_shoulder", "right_shoulder")

# Gesture keyframes: (servo angles, seconds to hold). Calibrate once the body is printed.
ARM_GESTURES = {
    "wave": [
        ({"right_shoulder": 160}, 0.4),
        ({"right_shoulder": 120}, 0.3),
        ({"right_shoulder": 160}, 0.3),
        ({"right_shoulder": 120}, 0.3),
        ({"right_shoulder": 160}, 0.3),
    ],
    "arms_up": [({"left_shoulder": 170, "right_shoulder": 170}, 1.5)],
    "point": [({"right_shoulder": 90}, 1.5)],
}
ARM_SETTLE_SECONDS = 0.5
HEAD_GESTURES = {
    "nod": [
        ({"head_tilt": 75}, 0.25),
        ({"head_tilt": 105}, 0.25),
        ({"head_tilt": 75}, 0.25),
        ({"head_tilt": 90}, 0.25),
    ],
    "shake_head": [
        ({"head_pan": 65}, 0.25),
        ({"head_pan": 115}, 0.25),
        ({"head_pan": 65}, 0.25),
        ({"head_pan": 90}, 0.25),
    ],
    "look_around": [
        ({"head_pan": 45}, 0.6),
        ({"head_pan": 135}, 0.8),
        ({"head_pan": 90}, 0.5),
    ],
}
# A head tilt that shows the robot is thinking while the LLM runs.
THINKING_POSE = {"head_pan": 100, "head_tilt": 105}

# Camera and face tracking. Camera: "picamera2" (Pi), "opencv" (laptop webcam), or "none" (no tracking).
CAMERA = os.environ.get("WALLE_CAMERA", "picamera2" if sys.platform.startswith("linux") else "opencv")
CAMERA_INDEX = 0  # OpenCV webcam number
CAMERA_SIZE = (320, 240)
CAMERA_FLIP = False  # calibrate: True if the camera is mounted upside down
CAMERA_FOV = (66, 41)  # degrees (horizontal, vertical) for the Camera Module 3 standard lens
FACE_CASCADE = os.environ.get("WALLE_FACE_CASCADE")  # None searches the usual places (see walle/tracking.py)
TRACK_GAIN = 0.5  # calibrate: share of the angle error corrected each frame
TRACK_DEADBAND = 0.08  # ignore errors smaller than this share of half the frame
TRACK_MAX_STEP = 8  # degrees per frame
PAN_SIGN = 1  # calibrate: 1 if a larger pan angle turns toward the right of the image, else -1
TILT_SIGN = 1  # calibrate: 1 if a larger tilt angle looks toward the bottom of the image, else -1
FACE_LOST_SECONDS = 2.0  # start scanning after this long without a face
SCAN_SPEED = 20  # degrees per second while scanning for a face
SCAN_MARGIN = 10  # degrees kept away from the pan limits while scanning
TRACKING_LOG_SECONDS = 10  # how often to log fps and how often a face was seen
