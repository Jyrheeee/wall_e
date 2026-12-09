# WALL-E Robot: Project Context (ECE 5725 Final Project)

This file is the handoff summary for continuing development in VS Code.
Last updated: 2026-11-06

---

## 1. Project overview

- **Course**: Cornell ECE 5725 (Design with Embedded OS), Fall 2026 final project
- **What we build**: A small interactive robot modeled on WALL-E (Pixar).
  - Head with 2 servos (pan and tilt) that follows a person's face with a camera
  - Arms that move only at the shoulder (1 servo per arm, no elbow or fingers)
  - Wheels (Lab 3 robot base) for driving
  - English voice commands and short conversations ("go forward", "turn left and dance", "how are you?", "what is 12 times 7?")
  - **Everything runs offline on the Raspberry Pi 4**, including speech recognition and the LLM. This is our main difference from past projects (RoboGPT, Spring 2023, used cloud ChatGPT).
- **Roles**
  - Me: all software (LLM, voice, vision, control, integration)
  - Teammate: 3D-printed body, ordering parts, wiring
- **Budget**: up to $200 (current order is about $103 before shipping and tax)

---

## 2. Hardware

### Already provided (Lab kit)
- Raspberry Pi 4, PiTFT (with 4 GPIO buttons), Lab 3 robot base
- 2 yellow DC motors + SparkFun TB6612FNG motor driver, 6V battery case (motors), 5V battery (Pi)

### Ordered (Adafruit prices on 2026-11-06)
| Part | Qty | Price | Use |
|---|---|---|---|
| Micro servo SG92R (#169) | 4 | $23.80 | head pan, head tilt, left shoulder, right shoulder |
| PCA9685 16-ch servo driver, I2C (#815) | 1 | $14.95 | drives all 4 servos |
| Raspberry Pi Camera Module 3 (#5657) | 1 | $29.25 | face tracking (mounted in the head) |
| Camera flex cable 300mm (#1648) | 1 | $1.95 | head rotation slack |
| Mini USB Microphone (#3367) | 1 | $5.95 | voice input |
| Mini USB Stereo Speaker (#3369) | 1 | $12.50 | voice output |
| HC-SR04 ultrasonic + 2x10k resistors (#3942) | 1 | $3.95 | stop before obstacles |
| 4xAA battery holder with switch (#830) | 1 | $2.95 | separate servo power (use NiMH, 4.8V) |
| Official Pi 4 case fan + heatsink (#4794) | 1 | $7.25 | prevent thermal throttling during LLM |
| **Total** | | **$102.55** | |

### Hardware rules (agreed design)
- **Servos** (as wired by the teammate, 2026-11-30): straight to GPIO pins, driven by pigpio (`sudo pigpiod`), 1000-2000 us for "angle" 0-180. Head pan GPIO 4 (-10 to 135), head tilt 26 (50 to 105), left arm 12, right arm 19 (-20 to 175). The PCA9685 isn't used.
- **Servo power**: separate 4xAA NiMH pack into the PCA9685 V+ terminal. Only GND is shared with the Pi. Never power servos from the Pi 5V pin (current spikes reboot the Pi).
- **Audio**: USB mic and USB speaker only (no 3.5mm jack). The USB mic is connected (MI-305, PCM2902 codec, ALSA card 3 on 2026-11-16; it also shows a playback device). The USB speaker isn't connected yet. Card numbers can change, so select devices by ALSA name (`aplay -L`, `arecord -L`). The mic is `plughw:CARD=Device,DEV=0`. The USB speaker may also be a generic "USB PnP Sound Device", so check that the two get distinct names once it's plugged in.
- **Camera** is mounted on the head near the eyes, so it moves with the pan/tilt servos (closed-loop tracking: keep the face at the image center).
- **Ultrasonic Echo** is 5V: use the 10k + 10k divider before the Pi GPIO.
- **Emergency stop**: a physical button (GPIO interrupt) that stops all motors and servos. Proposed: the external lab button on GPIO 26.
- **Motors**: reuse Lab 3 wiring and code (`~/two_wheel.py`, `~/motor_control.py` on the Pi; RPi.GPIO with `GPIO.PWM`). Left: IN1 6, IN2 5, PWM 13. Right: IN1 20, IN2 21, PWM 16.
- PiTFT uses SPI pins and buttons on GPIO 17, 22, 23, 27 (pull-up, pressed reads 0; the lab code uses RPi.GPIO through rpi-lgpio). Proposed: GPIO 17 = push-to-talk. Avoid these pins for other parts.
- **PiTFT details**: 2.8" capacitive (ILI9341, touch EP0110M09 at I2C 0x38). The DRM driver exposes it as `/dev/fb0` (ili9341drmfb, 320x240, 16 bpp RGB565, `rotate=90`). There is no `/dev/fb1`, so old lab scripts using `/dev/fb1` don't apply. `cmdline.txt` has `fbcon=map:10`, so the console draws on the PiTFT; the display code redraws every second. Don't remove `fbcon=map:10` (the default would map the console to fb0 anyway). Plan for step 9: back up `cmdline.txt`, add `vt.global_cursor_default=0`, and have the systemd service unbind the console (`echo 0 > /sys/class/vtconsole/vtcon1/bind`) at start and rebind it at exit. Lab pigame demos aren't affected.
- **Pins in use**: I2C 2, 3; SPI 7-11; PiTFT buttons 17, 22, 23, 27; external button 26; motors 5, 6, 13, 16, 20, 21. The ultrasonic sensor needs two free pins, still to agree with the teammate.
- **Eyes and display**: the eyes are static 3D-printed parts with no display. The PiTFT is mounted at the center of the body and shows state and mood.

---

## 3. Software environment (Pi 4)

- OS (checked 2026-11-16): Debian 13 trixie, aarch64, kernel 6.18.57-rt7-v8+ (PREEMPT_RT), Python 3.13.5. No reinstall needed.
  - RAM is **1.8Gi total**, which confirms a 2GB Pi. It already boots to console (`multi-user.target`), with 838Mi available. The VS Code remote server (~500MB) and Claude Code (~260MB) use most of the rest, so close them when running the robot (develop over a plain SSH terminal).
  - Disk: 3.4G free of 15G. llama.cpp, whisper.cpp, models, and apt packages need about 2-3GB. Big items: `~/linux` 2.0G (kernel source from the Lab 4 RT kernel build), `~/.vscode-server` 1.8G, `/var/swap` 1.1G (keep), apt cache ~0.3G.
  - Installed: pygame 2.6.1, numpy 2.2.4, picamera2 0.3.37, RPi.GPIO (rpi-lgpio), gpiozero, lgpio, pigpio. Missing: `python3-opencv`, `espeak-ng`.
  - Not detected yet: camera (`rpicam-hello --list-cameras`), PCA9685 at 0x40 (`i2cdetect -y 1`). Parts aren't connected yet.
  - Check: `uname -m` must print `aarch64`. Also check `free -h` (RAM) and `df -h /` (need 5GB+ free).
  - Lab 4 PREEMPT_RT kernel works, but may lower LLM throughput a bit. Compare with the stock kernel if speed is low.
- Config changes:
  - Boot to console (`raspi-config` → System Options → Boot → Console) to save RAM/CPU
  - Enable I2C (for PCA9685)
  - Check camera: `rpicam-hello --list-cameras`
  - `sudo apt update && sudo apt full-upgrade`
- Recommended: use a separate SD card for the project (keep the lab card untouched).

---

## 4. Model decisions

| Component | Choice | Notes |
|---|---|---|
| **LLM** | **Qwen2.5-0.5B-Instruct, GGUF Q4_K_M** (491MB) | Hugging Face `Qwen/Qwen2.5-0.5B-Instruct-GGUF`, file `qwen2.5-0.5b-instruct-q4_k_m.gguf`. Chosen because 1.5B leaves no headroom on a 2GB Pi. It only writes chat replies and word-problem expressions (section 7). |
| LLM runtime | llama.cpp `llama-server` (systemd service, port 8080) | Build from `github.com/ggml-org/llama.cpp` |
| Alternatives to benchmark | `Qwen/Qwen2.5-1.5B-Instruct-GGUF` q4_k_m (1.12GB; laptop comparison only, for the report) | A 4GB+ Pi is hard to get, so the design targets 0.5B |
| Speech-to-text | whisper.cpp `tiny.en` (~75MB) via `whisper-cli`, run once per utterance | `base.en` if accuracy is poor. Input must be 16 kHz mono WAV. No `--prompt`: a command-word prompt raised accuracy ~5 points but made whisper invent "turn left, turn right, turn right, turn right". |
| Text-to-speech | espeak-ng (instant, robotic voice fits WALL-E) | Piper (low quality voice) is a stretch upgrade |
| Language | **English commands only** | Small models and whisper tiny are weak in Korean |

### Expected performance on Pi 4 (to verify by measurement)
- Qwen2.5-0.5B Q4_K_M: not measured on a Pi yet. For reference, 1.5B is reported at ~6 tok/s generation and ~11 tok/s prompt processing (SpecPicks Pi 4 8GB benchmark).
- Voice command end-to-end (release button → first sound): target ~6–10 s. Rules answer commands without the LLM. Measure LLM chat with history full, because a sliding history window is reprocessed on every turn and is not covered by the prompt cache.
- Face tracking: ~10 fps at 320x240 with OpenCV Haar, ~0.1–0.2 s latency (no LLM involved). Measured on the robot 2026-12-09: Haar found the face in only 8% of frames (the camera looks up at people under ceiling lights), so tracking uses YuNet (`cv2.FaceDetectorYN`, 232KB model in `~/models`, 100% of 150 test frames, 32-39 ms a frame). It runs at `TRACK_FPS = 15` with one OpenCV thread: four threads at 25 fps took 2.5 cores and heated the Pi to 80 C.
- Haar needs **OpenCV 4.x**: `cv2.CascadeClassifier` is missing from the OpenCV 5.0 Python package, so the laptop pins `opencv-python<5`.
- SD card cannot be used as RAM: model must fit in RAM (estimate: LLM ~0.6GB + whisper ~0.2GB + OS/vision ~0.5GB = ~1.3GB)

---

## 5. Features (scope)

### Must have
- **Brain**: push-to-talk recording (PiTFT button) → whisper → rules for commands and plain arithmetic → LLM only for word problems and chat → keep last 2 chat turns of history
- **Expression**: espeak-ng speech for `say`; symbols on the body PiTFT for state and mood (for example, a question mark while thinking)
- **Motion**: execute action queue (wheels + arms), dance sequence, ultrasonic stop when < 20 cm while moving forward
- **Vision**: face tracking with head servos, head gestures (nod, shake_head, look_around), idle scanning when no face, **pause tracking while the LLM is thinking** (show a "thinking" head tilt instead)
- **System**: main.py starts 4 processes with queues/events, emergency stop, systemd auto-start, evaluation scripts

### Stretch
- Piper TTS, streaming TTS, wake word ("Hey WALL-E"), PiTFT shortcut buttons for gestures (YuNet moved to the main build on 2026-12-09)

---

## 6. Action list (final, 12 actions)

| Group | Action | value | Meaning |
|---|---|---|---|
| Wheels | `forward` | seconds (1–5) | drive forward |
| | `backward` | seconds (1–5) | drive backward |
| | `turn_left` | degrees (15–360) | turn in place |
| | `turn_right` | degrees (15–360) | turn in place |
| | `stop` | – | stop now |
| Head | `nod` | – | yes / agree |
| | `shake_head` | – | no / don't know |
| | `look_around` | – | look left and right |
| Arms | `wave` | – | raise right arm and wave 2–3 times |
| | `arms_up` | – | both arms up (joy) |
| | `point` | – | right arm forward |
| Combo | `dance` | – | predefined wheels + head + arms sequence |

- `mood` (5): `happy`, `curious`, `sad`, `excited`, `neutral`
- Gestures return to rest pose automatically (arms down, head back to tracking).
- Actions run in list order; speech runs at the same time as actions.
- Python clamps values to the ranges above. Max 4 actions per reply.
- Defaults when `value` is missing: `forward` / `backward` = 2 s, `turn_left` / `turn_right` = 90 degrees.
- "A little" = 1 s or 30 degrees. "Turn around" = 180 degrees. "Come here" = `forward` for 2 s.

---

## 7. Understanding text (rules + LLM)

### Why rules choose the actions
Qwen2.5-0.5B scored 64-67% when it chose actions, chat, and math together (1.5B: 93-100%), and a 4GB+ Pi is hard to get. So each job got narrower: rules choose every action, and the LLM only writes text. On the laptop this scored 97% (29/30) on the main set. A new 40-command set scored 85% (34/40) before the rules were extended for its misses.

### Text handling order
1. **Commands** (`walle/llm/rules.py`, no LLM): every clause must be understood, or the whole text moves on. Negations, questions, and unclear amounts ("go forward 3 meters", "turn left 3 times") are not commands, so they can't move the robot.
2. **Small talk** (no LLM, `SMALL_TALK` in `rules.py`): a whole message that is a common phrase ("how are you", "who are you", "what's your name", "hello", "thank you", "goodbye", "good job", "how old are you") gets a fixed reply at once. Added 2026-12-09 because the 0.5B model answered "How are you?" by copying the "Who are you?" example. Longer messages still go to the LLM.
3. **Plain arithmetic** (no LLM): "what is twelve times seven" → `84`, with `nod`.
4. **Word problems** (LLM): the model writes only an expression (`math.gbnf`), and Python computes it with a safe AST evaluator (no `eval`).
5. **Everything else** (LLM): the model writes only speech and mood (`chat.gbnf`). It has no way to choose actions. "I don't know." adds `shake_head`, and the PiTFT shows a question mark.

### Supported commands
- **Drive**: go, move, drive, walk, run, roll, head, step + forward, ahead, back, backward. Also "back up", "reverse", "come here", "come closer", "get closer", "keep going".
- **Turn**: turn, spin, rotate + left, right, around. Also "make a left", "make a right".
- **Amounts**: "3 seconds", "45 degrees", number words, "a little", "a bit".
- **Stop**: stop, halt, freeze.
- **Gestures**: nod, shake your head, look around, scan the room, wave, say hi / hello / goodbye, raise your arms, hands up, celebrate, hooray, yay, point, dance, do a dance.
- **Compound**: join with "and", "then", "and then", "after that", or commas. Max 4 actions.
- **Openings**: please, hey WALL-E, can you, let's, I want you to.

Anything else gets a spoken reply and no movement. A narrow LLM that picks one action for text the rules missed was also measured: 0.5B understood 38% and moved on 17% of must-not-move sentences (1.5B: 85% and 40%), so it was rejected. The chat model may still claim to act ("I'm walking forward."), so list the supported phrases in the demo script.

### Reply format (always this shape)
```json
{"say": "84", "actions": [{"type": "nod"}], "mood": "happy", "calc": "12 * 7"}
```
- `say`: max 10 words; empty for commands that only move
- `calc`: the computed expression, else `""`
- Failed server call, timeout, or unusable output → `say: "I don't know."` + `shake_head`

### Prompting rules
- Build the ChatML prompt manually (`<|im_start|>system ... <|im_end|>`) and POST to `http://127.0.0.1:8080/completion` with `grammar`, `cache_prompt: true`, `temperature: 0`.
- Prompts and examples are in `chat_prompt.json` and `math_prompt.json`. Examples are sent as chat turns, which scored better than examples inside the system prompt.
- Keep only the last 2 chat turns of history. Commands and math are not added.
- A `[state: sees_person=yes]` tag showed no clear benefit in testing and made 0.5B answer "I see a person.", so the model doesn't receive vision state.

---

## 8. Software architecture

### Layers
```
[systemd]  walle-llm.service  → llama-server (model stays loaded)
              ↑ HTTP (localhost:8080)
[systemd]  walle.service      → main.py (Python multiprocessing, 5 processes)
   ├─ brain      : button → record → whisper → rules / LLM → dispatch reply
   ├─ expression : body PiTFT symbols + espeak-ng speech
   ├─ motion     : wheels + arm servos, action queue, dance, ultrasonic stop, controller-mode driving
   ├─ vision     : camera face tracking + head servos, head gestures, controller-mode head
   └─ controller : Switch Pro Controller (evdev): A = push-to-talk; sticks and buttons in controller mode
              ↓
[hw/]  motor.py, servos.py (PCA9685), ultrasonic.py, audio.py, buttons.py
```

### Key rules
- **One owner per hardware**: head servos → vision only; wheels and arm servos → motion only. Others send requests through queues.
- Both motion and vision use the same PCA9685 board but different channels. Wrap PCA9685 access so each process only touches its own channels.
- Initialize the PCA9685 only once, in `main.py`. Library init can reset the board and disturb servos driven by the other process.
- Use the `spawn` start method on both Windows and Linux. Importing a module must not touch hardware.
- Every process loop is `while not estop.is_set():` and on exit stops motors, centers servos, releases GPIO.
- `hw/` modules have **mock versions** (print instead of move) so software can be developed before the hardware arrives. Switch with a config flag.

### IPC channels
| Channel | Direction | Content |
|---|---|---|
| `text_q` (Queue) | main → brain | typed text |
| `talk` (Event) | main, controller → brain | push-to-talk: Enter on an empty line toggles it; the controller's A button sets it while held |
| `action_q` (Queue) | brain → motion | `(command_id, actions)` for commands only, e.g. `(7, [{"type":"turn_left","value":90}, {"type":"nod"}])` |
| `expr_q` (Queue) | brain → expression | `{"mood":"happy","say":"Hi!"}` and state changes (`listening`, `thinking`, `idle`) |
| `head_q` (Queue) | motion → vision; brain → vision | `(command_id, gesture)` in action order; `(None, gesture)` for the nod or head shake of a chat or math answer |
| `thinking` (Event) | brain → vision | pause tracking during LLM inference |
| `command_id` (Value) | brain → motion, vision | number of the newest command; motion and vision stop anything older |
| `estop` (Event) | all | emergency stop / shutdown |
| `ready_q` (Queue) | all → main | each process reports ready; main reads input only after all five |
| `fake_distance` (Value) | main → motion | mock ultrasonic distance, typed as `!distance 15` (`!distance` clears) |
| `expr_q` (Queue) | motion → expression | "Whoa, something is in my way." after an obstacle stop |
| `controller_mode` (Event) | main → all | set in controller mode (top PiTFT button 17 or `!mode`); main says "Controller mode" / "Voice mode" |
| `manual` (Array) | controller → motion, vision | wheel power and servo speeds from the sticks and L/R/ZL/ZR (`walle.gamepad.MANUAL_FIELDS`) |
| `manual_at` (Value) | controller → motion, vision | time of the controller's last update; after `CONTROLLER_TIMEOUT` (0.3 s) the wheels stop |
| `rest_requests` (Value) | controller → motion, vision | counts "+" presses; servos go to rest when it changes |
| `action_q` (Queue) | controller → motion | B/X/Y (nod, wave, dance) and minus (stop) as numbered commands, like spoken ones |

- Motion runs each action list in order and waits for each head gesture's length, so "turn left and nod" keeps its order.
- Each command gets the next `command_id`. Motion and vision stop as soon as the number moves on, so "stop" works even when sent right after another command, and it also cuts short a head gesture. Chat and math answers don't get a number: their nod or head shake goes straight to vision and never stops a drive.

### Brain state machine
`IDLE → LISTENING (button held, recording) → TRANSCRIBING (thinking.set() while whisper runs) → THINKING (thinking.set(), LLM call; skipped when rules answer) → ACTING (say → expression, actions → motion) → IDLE`
- Recording stops when the button is released, after 8 s, or on e-stop.
- Clips shorter than 0.3 s or quieter than `SILENCE_RMS` skip whisper (it invents words like "Thank you." for silence), and the robot says "Sorry, I didn't hear you."
- Rules join an amount that whisper puts after a comma ("turn right, 45 degrees") to the command before it.
Send every state change to `expr_q` so the PiTFT symbol changes.

### PiTFT display (animated symbols)
| Trigger | Symbol | Animation |
|---|---|---|
| `idle` | current mood symbol | |
| `listening` | sound waves | bars rise and fall like a level meter |
| `thinking` | **question mark** | bobs and rocks |
| `happy` | smile | blinks (sometimes twice) |
| `excited` | stars | twinkle one after another |
| `curious` | exclamation mark | hops, then rests |
| `sad` | sad face | blinks slowly |
| `neutral` | plain line | blinks |

Transcribing also shows the question mark. A mood shows from the reply until the next state change, and `idle` keeps showing it.
While speech plays, the faces with a mouth (smile, sad face, plain line) open and close it instead of blinking.

Frames and timing are defined in `walle/animation.py` (pure, tested). At startup the display draws all 52 frames once (0.1 s on the laptop) and keeps them ready (RGB565 bytes for the PiTFT, about 8MB), so playing only writes a ready 150KB frame when the next one is due. Preview: `python -m walle.preview_faces` (window or PiTFT) or `--save DIR` (PNG strips).

### CPU policy (Pi 4 has 4 cores)
- While thinking, vision pauses and the LLM uses 4 threads (`-t 4`).
- Alternative to test: LLM pinned to cores 1–3 (`taskset`, `-t 3`), vision on core 0.

### Folder structure
```
deploy/                  # setup_pi.sh, walle-llm.service, walle.service
walle/
├── main.py              # start processes, wait until ready, keyboard input, shutdown
├── config.py            # MOCK flag, timing, servo channels/limits, gesture keyframes, LLM settings
├── channels.py          # queues and events shared by the processes
├── stt.py               # whisper-cli wrapper, transcript cleanup, silence check
├── tracking.py          # face error, proportional head steps, scanning, Haar detector
├── animation.py         # PiTFT animation frames and timing (pure)
├── gamepad.py           # controller mode: sticks and buttons → wheel power, servo speeds (pure)
├── preview_faces.py     # play the animations or save them as PNG strips
├── procs/
│   ├── common.py        # logging, ready report, wait/keyframe helpers
│   ├── brain.py         # handle_text(): rules / LLM → expression + motion
│   ├── expression.py    # Face: state and mood → PiTFT symbol; speech
│   ├── motion.py        # plan_actions(), run_plan(), dance_steps(), ObstacleGuard
│   └── vision.py        # head gestures > thinking pose > face tracking, fps log
├── hw/                  # mock versions now; real drivers in step 9
│   ├── motor.py  servos.py            # mock now (WALLE_MOCK)
│   ├── display.py   # draws and plays the animated PiTFT symbols: window (laptop), framebuffer (Pi), or log (WALLE_DISPLAY)
│   ├── audio.py     # espeak-ng speech (WALLE_SPEECH); microphone: arecord, sounddevice, file, none (WALLE_MIC_BACKEND)
│   ├── buttons.py   # push-to-talk (talk event), mode button 17 and e-stop 27 (PiTFT GPIO)
│   ├── gamepad.py   # Switch Pro Controller through evdev
│   ├── camera.py    # grayscale 320x240 frames: picamera2 (Pi), OpenCV webcam (laptop), none (WALLE_CAMERA)
│   ├── gpio.py      # loads RPi.GPIO (rpi-lgpio) in BCM mode
│   └── ultrasonic.py # HC-SR04: mock reads fake_distance, or the real sensor
├── llm/
│   ├── rules.py         # commands, plain arithmetic, safe_eval(), quick_reply()
│   ├── walle_brain.py   # WalleBrain.ask(), build_prompt(), LLM calls
│   ├── chat.gbnf  chat_prompt.json
│   └── math.gbnf  math_prompt.json
└── tests/
    ├── commands.json           # 30 main test commands + expected results
    ├── commands_holdout.json   # 14 more commands
    ├── commands_varied.json    # 40 varied phrasings and must-not-move sentences
    ├── eval_llm.py             # accuracy + latency scoring (typed text)
    ├── eval_voice.py           # same tests spoken by espeak-ng and transcribed by whisper
    └── test_*.py               # 400+ pytest tests, including drivers against fake GPIO and I2C
```

---

## 9. Pi 4 setup

```bash
git clone <repo> ~/wall_e && cd ~/wall_e
bash deploy/setup_pi.sh          # apt packages, llama.cpp, whisper.cpp (-j2), models, systemd units
python3 -m pytest walle/tests -q
sudo systemctl start walle-llm
WALLE_MOCK=all python3 -m walle.main            # keyboard push-to-talk over SSH
sudo systemctl enable --now walle-llm walle     # run at boot
```

- `deploy/setup_pi.sh` is safe to rerun. It never runs `apt full-upgrade` (that could replace the lab kernel) and installs the services without enabling them.
- `deploy/walle-llm.service`: llama-server on 127.0.0.1:8080 (`-t 4 -c 1024 -np 1`).
- `deploy/walle.service`: `python3 -m walle.main` as user `pi` in `/home/pi/wall_e`, with `WALLE_MOCK=motors,servos,ultrasonic` until those are wired and `WALLE_DISPLAY=framebuffer`. It detaches the console from the PiTFT (`vtcon1/bind`) while running. `KillMode=mixed` sends SIGTERM to main only, so the children stop the motors and center the servos before exiting. An e-stop, quit, or SIGTERM exits 0 and stays stopped; a crashed process or a startup timeout exits 1, and systemd restarts it.
- `setup_pi.sh` fills in the real user, home, and repo path when it installs the unit files.
- `WALLE_MOCK` takes `all` (default), `none`, or a list of `motors`, `servos`, `buttons`, `ultrasonic`.
- Close the VS Code remote session when running the robot; it uses ~500MB.

---

## 10. Current status and next steps

### Status
- Topic, features, action list, architecture, model choice, and parts list are decided.
- Parts are being ordered by the teammate.
- No Pi is available right now, so the goal is to finish as much software as possible on the laptop (Windows) using mock hardware.
- Laptop environment is ready: git repo, `.venv`, llama.cpp, and the 0.5B and 1.5B models in `models/`. Steps 1-9 are done on the laptop (drivers are tested against fake GPIO and I2C, not real hardware): text understanding, the 4-process skeleton with mock motors and servos (`python -m walle.main`), expression (PiTFT symbols and espeak-ng speech), voice input (keyboard push-to-talk, whisper tiny.en), face tracking (Haar + proportional head control, webcam), and motion (dance, ultrasonic stop).

### Software development order
1. Environment (done)
2. Rules and post-processing: `safe_eval`, value clamping, direct math (done, `walle/llm/rules.py`)
3. Command rules, narrow LLM prompts, test sets, `eval_llm.py`, `WalleBrain.ask()` (done)
4. Skeleton: `config.py`, mock `hw/`, 4 processes and queues, `main.py`, e-stop (done; keyboard input → logged actions)
5. Expression: animated pygame symbols for the body PiTFT (a laptop window during development; faces blink and move their mouth while speaking) and espeak-ng speech (done; animation not yet checked on the PiTFT)
6. Voice input: `audio.py`, whisper.cpp, brain state machine (done on the laptop). With espeak-ng's robotic voice as input: 73% on the main 30 commands and 80% on the varied 40 (typed: 97% and 98%). Whisper takes ~0.8 s on the laptop.
7. Face tracking: tracking math, head gestures, pause while thinking (done on the laptop). Laptop webcam: 28 fps, Haar 3.9 ms per 320x240 frame. The laptop webcam doesn't move with the head, so the loop can't close there; check on the robot.
8. Motion: action queue, dance, ultrasonic stop (done on the laptop with fake distances)
   - Ultrasonic: only while driving forward, pinging every 60 ms; 2 readings in a row under 20 cm stop the wheels, cancel the rest of the actions, and say "Whoa, something is in my way." No echo counts as clear.
   - Dance: 3 left/right wiggles (0.4 s each, equal both ways so it ends facing the same way) with alternating arms and `look_around`, then both arms up with a nod.
9. Real `hw/` drivers, systemd services, Pi setup script (done; not run on the Pi yet)
   - Motors: TB6612FNG with RPi.GPIO software PWM, short brake on stop, `MOTOR_INVERT` per wheel.
   - Servos: PCA9685 through smbus2 at 50 Hz; main initializes it once, and each channel write is one I2C transaction.
   - Buttons: push-to-talk on GPIO 17 in brain; e-stop on GPIO 26 in main (falling edge sets `estop`).
   - Ultrasonic: HC-SR04 timed by polling, proposed on GPIO 4 (trigger) and 12 (echo).
   - Main runs until e-stop, SIGTERM, "quit", or a crashed process. Children set `estop` if main dies.
   - Brain warms the LLM's chat prompt cache at startup, waiting up to 120 s for llama-server.

### Needs the Pi and parts
- Real latency and memory use, and the final model choice
- Servo angles, turn calibration, tracking gains (`TRACK_GAIN`; `PAN_SIGN`, `TILT_SIGN`, `CAMERA_ROTATE` and the pin map were set on 2026-11-30)
- Face tracking fps on the Pi (target 10+) and time to re-center a face; picamera2 is untested because no camera is attached yet
- PiTFT output and real hardware drivers. The framebuffer format matches (fb0, RGB565); the test image's orientation still needs checking because of `rotate=90`.
- Speech recognition accuracy with the USB mic and a person speaking; `SILENCE_RMS` calibration; whisper time on the Pi. Build whisper.cpp on the Pi (`-j2`) and download `ggml-tiny.en.bin`.

### Weekly plan (project week 1 = week of Nov 2)
- Week 1 (Nov 2): OS check, llama.cpp + model, benchmark, test set, choose model
- Week 2 (Nov 9): voice pipeline, llama-server systemd service, latency measurement
- Week 3 (Nov 16): servos + face tracking, 3D printing, motion functions from Lab 3 code
- Week 4 (Nov 23, Thanksgiving): integrate 4 processes, expressions, dance, safety
- Week 5 (Nov 30): stabilize, evaluation data, website/report

### Evaluation (for the report)
- Command accuracy: main 30 commands plus varied phrasings, text input vs. voice input
- Design comparison: LLM chooses actions (0.5B, 1.5B) vs. rules choose actions (0.5B)
- Latency per route: rules vs. LLM chat vs. LLM math
- Latency per stage: record, transcribe, LLM, TTS; `-t 2` vs `-t 4`
- Face tracking: fps (target ≥ 10) and time to re-center a face

### Open items
- Final pin map with teammate: motor pins are known from Lab 3; still open are the ultrasonic pins (proposed 4 and 12), push-to-talk (proposed 17), and e-stop (proposed 26)
- Servo angle limits from the 3D-printed head and arms
- Camera cable routing through the rotating head
- Exact camera mount near the 3D-printed eyes (the camera moves with the head servos)
- PiTFT mounting at the body center: it normally plugs onto the Pi's GPIO header, so decide how the Pi sits behind it and how the other parts reach the GPIO pins
- Keep the PiTFT push-to-talk button reachable from outside the body
- Check with lab/TA: borrowable camera/fan, buttons, jumper wires, NiMH AA batteries, 3D printer and PLA, final demo date