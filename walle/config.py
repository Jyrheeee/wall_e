"""Project settings. Importing this module has no side effects.

Values marked "calibrate" are placeholders until the Pi and the printed body are ready.
"""

import os
import sys

# Mocked hardware logs instead of moving. WALLE_MOCK is "1" or "all" (the default), "0" or "none",
# or a list such as "motors,servos,ultrasonic" while only some parts are wired.
MOCKABLE_DEVICES = frozenset({"motors", "servos", "buttons", "ultrasonic"})
_mock_setting = os.environ.get("WALLE_MOCK", "all").strip().lower()
if _mock_setting in ("1", "all"):
    MOCK_DEVICES = MOCKABLE_DEVICES
elif _mock_setting in ("0", "none", ""):
    MOCK_DEVICES = frozenset()
else:
    MOCK_DEVICES = frozenset(name.strip() for name in _mock_setting.split(",") if name.strip())
    if not MOCK_DEVICES <= MOCKABLE_DEVICES:
        raise ValueError(f"WALLE_MOCK has unknown devices: {sorted(MOCK_DEVICES - MOCKABLE_DEVICES)}")


def is_mock(device):
    return device in MOCK_DEVICES


PITFT_SIZE = (320, 240)
# The Pi's DRM driver (ili9341drmfb) exposes the 2.8" capacitive PiTFT as fb0, RGB565.
PITFT_FRAMEBUFFER = os.environ.get("WALLE_FRAMEBUFFER", "/dev/fb0")
# Display: "window" (laptop), "framebuffer" (PiTFT on the Pi), or "log" (tests, headless).
# Linux defaults to the framebuffer only without a desktop session, as on the Pi's console or SSH.
_has_desktop = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
_default_display = (
    "framebuffer" if sys.platform.startswith("linux") and not _has_desktop and os.path.exists(PITFT_FRAMEBUFFER)
    else "window"
)
DISPLAY = os.environ.get("WALLE_DISPLAY", _default_display)
# The console is mapped to the PiTFT (fbcon=map:10), so redraw now and then to cover its text.
PITFT_REDRAW_SECONDS = 1.0
# The PiTFT is mounted upside down in the body (checked 2026-12-09), so frames are turned 180
# degrees when they're prepared for the framebuffer. The laptop window isn't turned.
PITFT_UPSIDE_DOWN = True
WINDOW_SCALE = 2

# GPIO (BCM numbers). Buttons use pull-ups, so a pressed button reads 0.
# Pins in use on the robot: I2C 2, 3 (touch); SPI 7-11, 18, 24, 25 (PiTFT); UART 14, 15 (serial console);
# servos 4, 12, 19, 26; motors 5, 6, 13, 16, 20, 21; PiTFT buttons 17, 22, 23, 27. No pin is left free.
# Motor and servo pins match the teammate's wiring (driver_control/controller_all.py).
MOTOR_PINS = {
    "left": {"in1": 6, "in2": 5, "pwm": 13},
    "right": {"in1": 20, "in2": 21, "pwm": 16},
}
MOTOR_STANDBY_PIN = None  # TB6612FNG STBY, if it isn't tied to 3.3V
# The right motor is mounted mirrored: it drives forward with IN2 high (teammate's testing/motor.py).
MOTOR_INVERT = {"left": False, "right": True}
MOTOR_PWM_HZ = 50  # the Lab 3 code's PWM frequency
PITFT_BUTTON_PINS = (17, 22, 23, 27)
MODE_BUTTON_PIN = 17  # top PiTFT button: switches between voice mode and controller mode
ESTOP_PIN = 27  # bottom PiTFT button (26 is the head tilt servo)
BUTTON_BOUNCE_MS = 200

# Servo driver: "pigpio" (servos wired straight to GPIO pins, as on the robot) or "pca9685" (I2C board).
# pigpio needs its daemon running: `sudo pigpiod`.
SERVO_DRIVER = "pigpio"
SERVO_HZ = 50
# Pulse width at angle 0 and 180. These are the teammate's numbers, so the angles below match theirs.
# The SG92R turns only about 90-100 degrees over this range, so an "angle" isn't a real degree.
SERVO_PULSE_US = (1000, 2000)
SERVO_OFF_DELAY = 0.5  # pigpio: at exit, stop the pulses this long after the rest pose so the servos go limp
# Controller mode: the Switch Pro Controller over Bluetooth, read with evdev ("evdev" on Linux, or
# "none"). Its A button is push-to-talk in both modes; the sticks and other buttons work only in
# controller mode. The mapping follows the teammate's driver_control/controller_all.py.
CONTROLLER = os.environ.get("WALLE_CONTROLLER", "evdev" if sys.platform.startswith("linux") else "none")
CONTROLLER_NAME = "Pro Controller"  # input device name; its motion sensor shows up as "Pro Controller (IMU)"
CONTROLLER_DEADZONE = 0.25  # share of a stick's travel ignored around the center (the teammate's value)
CONTROLLER_HEAD_SPEED = 60  # degrees per second with the right stick pushed all the way
CONTROLLER_ARM_SPEED = 60  # degrees per second while L/R (up) or ZL/ZR (down) is held
CONTROLLER_TIMEOUT = 0.3  # motion stops the wheels if the controller process is silent this long
CONTROLLER_RECONNECT_SECONDS = 1.0
# evdev names (hid-nintendo driver) for each control. calibrate with a button test on the robot.
CONTROLLER_BUTTONS = {
    "talk": "BTN_EAST",  # A
    "nod": "BTN_SOUTH",  # B
    "wave": "BTN_NORTH",  # X
    "dance": "BTN_WEST",  # Y
    "left_arm_up": "BTN_TL",  # L
    "right_arm_up": "BTN_TR",  # R
    "left_arm_down": "BTN_TL2",  # ZL
    "right_arm_down": "BTN_TR2",  # ZR
    "stop": "BTN_SELECT",  # minus
    "rest": "BTN_START",  # plus
}
CONTROLLER_AXES = {"drive_x": "ABS_X", "drive_y": "ABS_Y", "head_x": "ABS_RX", "head_y": "ABS_RY"}
CONTROLLER_INVERT_Y = False  # calibrate: True if pushing a stick up reads positive (up must read negative)
MODE_SAY = {"voice": "Voice mode", "controller": "Controller mode"}

# PCA9685 servo board on I2C bus 1 (not on the robot: the servos use GPIO pins).
PCA9685_ADDRESS = 0x40
I2C_BUS = 1

# Speech: "espeak" or "log".
SPEECH = os.environ.get("WALLE_SPEECH", "espeak")
ESPEAK_COMMAND = os.environ.get("WALLE_ESPEAK", "espeak-ng")
# The robot's voice. Speed 135 and pitch 55 were clearer on the robot's speaker than 150 and 70
# (compared with the user 2026-12-09; MBROLA voices were tried and not chosen).
ESPEAK_ARGS = ["-v", "en-us", "-p", "55", "-s", "135"]
# The voice eval_voice and the spoken smoke test synthesize for whisper. It stays at the settings the
# laptop voice accuracy (73-80%) was measured with, so the results stay comparable.
EVAL_ESPEAK_ARGS = ["-v", "en-us", "-p", "70", "-s", "150"]
# Loudness of the robot's speech (espeak -a, 0-200). 200 is the loudest: with the 3.5mm jack at PCM 90%,
# the default (100) was too quiet to hear. Set the final loudness with the speaker's dial. Only the
# speaker uses it: eval_voice keeps the default, because whisper misheard the louder test speech.
ESPEAK_AMPLITUDE = 200
# ALSA devices by name, because card numbers can change after a reboot (`aplay -L`, `arecord -L`).
# The robot's speaker is on the Pi's 3.5mm jack. None plays on the default device (laptop).
SPEAKER_DEVICE = os.environ.get(
    "WALLE_SPEAKER", "plughw:CARD=Headphones,DEV=0" if os.path.exists("/proc/asound/Headphones") else None
)
MIC_DEVICE = os.environ.get("WALLE_MIC", "plughw:CARD=Device,DEV=0")  # USB mic (MI-305) on the Pi

# Voice input. Microphone: "arecord" (Pi), "sounddevice" (laptop), "file" (replays MIC_FILE), "none" (off).
MIC_BACKEND = os.environ.get("WALLE_MIC_BACKEND", "arecord" if sys.platform.startswith("linux") else "sounddevice")
MIC_FILE = os.environ.get("WALLE_MIC_FILE")  # a 16 kHz mono WAV, for tests without speaking
SAMPLE_RATE = 16000  # whisper needs 16 kHz mono
MAX_RECORD_SECONDS = 8
MIN_SPEECH_SECONDS = 0.3
# A clip counts as speech when its loudness above SPEECH_HIGHPASS_HZ reaches SILENCE_RMS (16-bit RMS).
# Measured with the robot's USB mic 2026-12-09: 95% of the room noise was rumble below 100 Hz, so
# silence measured 1382 unfiltered but 297 above 100 Hz; speech measured 1021-1171 above 100 Hz.
SPEECH_HIGHPASS_HZ = 100
SILENCE_RMS = 550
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
# Earlier chat turns sent with each question. 0 since 2026-12-09: on the robot, two misheard
# commands answered "I'm sorry, I didn't understand." made the 0.5B model answer the next
# question ("Do you like music?") with "I don't know." too; without history it said "Yes, I love
# music!" and answered faster (12.9 s instead of 19.7 s while the Pi was throttling).
LLM_HISTORY_TURNS = 0

# How often loops check for an emergency stop or a new command.
TICK_SECONDS = 0.05

# Wheels
DRIVE_SPEED = 1.0  # calibrate: motor power from -1 to 1 (the teammate tested at full power)
TURN_SECONDS_PER_DEGREE = 1 / 90  # calibrate: time to turn 1 degree in place

# Servos. "channel" is the BCM GPIO pin with pigpio, or the board channel with the PCA9685.
# "min", "max", and "rest" are logical angles. For shoulders, 90 is the arm straight forward
# (horizontal) and 180 is straight up. The arms can't go below horizontal with the servo horns as
# mounted, so they rest horizontal.
# "map" gives two {logical angle: servo angle} points; angles in between are interpolated, which
# also covers servos mounted mirrored. Without "map" the logical angle is sent as is.
# Head limits are the teammate's (driver_control/controller_all.py); their arm limits are -20 to 175.
# Head pan angle that faces straight ahead (measured 2026-11-30; 90 looked a little left).
# Larger pan angles turn the head to the robot's left. Pan gestures are built around this angle.
HEAD_PAN_CENTER = 55
SERVOS = {
    "head_pan": {"channel": 4, "min": -10, "max": 135, "rest": HEAD_PAN_CENTER},
    "head_tilt": {"channel": 26, "min": 50, "max": 105, "rest": 90},
    # Left arm measured 2026-11-30: servo 175 is horizontal, 30 is straight up.
    "left_shoulder": {"channel": 12, "min": 90, "max": 180, "rest": 90, "map": {90: 175, 180: 30}},
    # Right arm (mounted mirrored) measured 2026-11-30: servo -30 is horizontal, 100 is straight up.
    "right_shoulder": {"channel": 19, "min": 90, "max": 180, "rest": 90, "map": {90: -30, 180: 100}},
}
# Servo angles the teammate allowed, so a wrong "map" can't push a servo past them. The right arm
# goes down to -30 (horizontal, checked on the robot without touching the body); the teammate stopped at -20.
SERVO_SAFE_RANGE = {
    "head_pan": (-10, 135),
    "head_tilt": (50, 105),
    "left_shoulder": (-20, 175),
    "right_shoulder": (-30, 175),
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
# Arm poses move at most this many logical degrees per second (about real degrees for the arms), in
# steps every SERVO_STEP_SECONDS. At full servo speed the arms overshoot and wobble. calibrate
ARM_SPEED = 150
SERVO_STEP_SECONDS = 0.02
HEAD_GESTURES = {
    "nod": [
        ({"head_tilt": 75}, 0.25),
        ({"head_tilt": 105}, 0.25),
        ({"head_tilt": 75}, 0.25),
        ({"head_tilt": 90}, 0.25),
    ],
    "shake_head": [
        ({"head_pan": HEAD_PAN_CENTER - 25}, 0.25),
        ({"head_pan": HEAD_PAN_CENTER + 25}, 0.25),
        ({"head_pan": HEAD_PAN_CENTER - 25}, 0.25),
        ({"head_pan": HEAD_PAN_CENTER}, 0.25),
    ],
    "look_around": [
        ({"head_pan": HEAD_PAN_CENTER - 45}, 0.6),
        ({"head_pan": HEAD_PAN_CENTER + 45}, 0.8),
        ({"head_pan": HEAD_PAN_CENTER}, 0.5),
    ],
}
# A head tilt that shows the robot is thinking while the LLM runs (a little left, looking down).
THINKING_POSE = {"head_pan": HEAD_PAN_CENTER + 10, "head_tilt": 105}

# Dance: wiggle left and right while swinging the arms, then cheer.
DANCE_WIGGLES = 3
DANCE_WIGGLE_SECONDS = 0.4
DANCE_ARM_HIGH = 150  # calibrate
DANCE_ARM_LOW = 90  # horizontal: the arms can't go lower

# Ultrasonic sensor (HC-SR04): stops forward driving near obstacles.
# Not used on the robot (no free pins), so motion always uses the mock sensor: nothing is in the way
# unless "!distance <cm>" is typed. To wire one, set {"trigger": pin, "echo": pin}; echo is 5V and
# needs the 10k+10k divider.
ULTRASONIC_PINS = None
STOP_DISTANCE_CM = 20
ULTRASONIC_INTERVAL = 0.06  # seconds between pings; the HC-SR04 needs about 60 ms
ULTRASONIC_CONFIRM_READINGS = 2  # readings in a row below STOP_DISTANCE_CM, so one bad echo doesn't stop the robot

# Camera and face tracking. Camera: "picamera2" (Pi), "opencv" (laptop webcam), or "none" (no tracking).
CAMERA = os.environ.get("WALLE_CAMERA", "picamera2" if sys.platform.startswith("linux") else "opencv")
CAMERA_INDEX = 0  # OpenCV webcam number
CAMERA_SIZE = (320, 240)
# Degrees to turn the Pi camera's image clockwise: 0, 90, 180, or 270. The camera is mounted on its
# side: in a test frame (2026-11-30) the ceiling was on the right, so 270 makes it upright. calibrate
CAMERA_ROTATE = 270
# Camera Module 3 sensor mode. The 2x2 binned mode sees the whole sensor; the mode picamera2 picks for
# small images crops the view to 2/3.
CAMERA_SENSOR_SIZE = (2304, 1296)
# Degrees (horizontal, vertical) of the final image. The lens sees 66x41; a 4:3 image is cropped from
# the 16:9 sensor, and a 90-degree turn swaps the axes (measured ScalerCrop: 1944x2592 of 4608x2592).
CAMERA_FOV = (41, 31) if CAMERA_ROTATE in (90, 270) else (53, 41)
# Face detector: "yunet" (OpenCV's small neural network, a 232KB model) or "haar". On the robot
# (2026-12-09, 150 frames of a person looking around): YuNet found the face in all of them with no
# false ones, while Haar found it in 8%; both took 20-32 ms a frame. Without the YuNet model
# (deploy/setup_pi.sh downloads it to ~/models), tracking falls back to Haar.
FACE_DETECTOR = os.environ.get("WALLE_FACE_DETECTOR", "yunet")
YUNET_MODEL = os.environ.get("WALLE_YUNET_MODEL")  # None searches the usual places (see walle/tracking.py)
YUNET_SCORE = 0.6  # lowest confidence that counts as a face
FACE_CASCADE = os.environ.get("WALLE_FACE_CASCADE")  # None searches the usual places (see walle/tracking.py)
TRACK_GAIN = 0.5  # calibrate: share of the angle error corrected each frame
TRACK_DEADBAND = 0.08  # ignore errors smaller than this share of half the frame
TRACK_MAX_STEP = 8  # degrees per frame
# Tracking frames per second, and OpenCV threads in the vision process. Measured 2026-12-09: YuNet
# with OpenCV's default 4 threads used 2.5 cores at 25 fps and heated the Pi to 80 C in a minute;
# one thread does the same frame for 39 ms of CPU instead of 101 ms, so 15 fps costs ~0.6 core.
TRACK_FPS = 15
TRACK_CV_THREADS = 1
# Measured 2026-11-30: pan 120 looked to the robot's left (left of the image), tilt 60 looked up.
PAN_SIGN = -1  # 1 if a larger pan angle turns toward the right of the image, else -1
TILT_SIGN = 1  # 1 if a larger tilt angle looks toward the bottom of the image, else -1
FACE_LOST_SECONDS = 2.0  # start scanning after this long without a face
SCAN_SPEED = 20  # degrees per second while scanning for a face
SCAN_MARGIN = 10  # degrees kept away from the pan limits while scanning
TRACKING_LOG_SECONDS = 10  # how often to log fps and how often a face was seen
