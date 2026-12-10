# WALL-E Robot

Offline voice-controlled robot for a Raspberry Pi 4 (ECE 5725 final project).
Requirements, hardware, architecture, and the schedule are in `wall_e_project_context.md`.
This file covers how to write the code. Development continues on the Pi: read `HANDOFF.md` for
the current state, next tasks, and how to work with the user.

## Commands (Windows laptop, run from the repo root)

```powershell
.\.venv\Scripts\python.exe -m pytest walle\tests
llama-server -m models\qwen2.5-0.5b-instruct-q4_k_m.gguf -ngl 0 -t 4 -c 1024 -np 1 --host 127.0.0.1 --port 8080
.\.venv\Scripts\python.exe -m walle.tests.eval_llm   # needs llama-server running
.\.venv\Scripts\python.exe -m walle.main             # type commands; Enter on an empty line = push-to-talk; "!distance 15" = mock obstacle; "quit" stops
.\.venv\Scripts\python.exe -m walle.tests.eval_voice  # spoken test commands; needs llama-server running
.\.venv\Scripts\python.exe -m walle.preview_faces     # play the PiTFT animations; --save DIR writes PNG strips
```

Environment variables: `WALLE_MOCK` (`all` by default, `none`, or a list of `motors`, `servos`, `buttons`, `ultrasonic`), `WALLE_DISPLAY` (`window`, `framebuffer`, `log`), `WALLE_SPEECH` (`espeak`, `log`), `WALLE_SPEAKER` (ALSA device), `WALLE_MIC_BACKEND` (`arecord`, `sounddevice`, `file`, `none`), `WALLE_MIC` (ALSA device), `WALLE_MIC_FILE` (WAV for `file`), `WALLE_CAMERA` (`picamera2`, `opencv`, `none`), `WALLE_CONTROLLER` (`evdev` on Linux, `none`). Tests use `log` and `none` so they run without a window, sound, microphone, camera, or controller. In `walle.main`, `!mode` switches between voice and controller mode (the top PiTFT button does the same on the robot).

On the Pi: `bash deploy/setup_pi.sh` once. After each boot, `bash deploy/start_robot.sh` sets the speaker volume, starts pigpiod and the LLM service (asks for the sudo password), and runs the robot with every wired part; or use the systemd services in `deploy/`. The Pi uses the system Python with apt packages (no venv), because picamera2 and OpenCV come from apt.

Laptop downloads (not in git): whisper.cpp Windows binaries in `tools/whisper/` (release b5907, `whisper-bin-x64.zip`) and `models/ggml-tiny.en.bin`.

## Design rules

- **The LLM never chooses actions.** Rules in `walle/llm/rules.py` handle every command. Qwen2.5-0.5B only writes chat replies and word-problem expressions, because it scored about 65% when it also chose actions. Text the rules don't fully understand goes to chat, so it can't move the robot.
- **Runs on Windows and Linux.** Use the `spawn` start method on both. Importing a module must not touch hardware or start anything; keep startup under `if __name__ == "__main__":` or in functions.
- **Hardware only through `walle/hw/`.** Code in `walle/procs/` never imports GPIO, I2C, or camera libraries directly. The `MOCK` flag in `config.py` selects the implementation.
- **Calibration values only in `config.py`.** This covers pins, servo channels and angle limits, turn timing, and tracking gains. They can't be measured until the Pi and parts arrive, so changing them must not require changing other code.
- **Keep logic separate from I/O.** Tracking math, action sequencing, and LLM post-processing are pure functions tested with pytest, without hardware or a model.
- **One owner per hardware.** Vision owns the head servos; motion owns the wheels and arm servos. Other processes send requests through queues.
- **Servos go through `walle/hw/servos.py`.** On the robot they're wired to GPIO pins and driven by the pigpio daemon (`SERVO_DRIVER = "pigpio"`, start it with `sudo pigpiod`); the PCA9685 driver stays for reference. `main.py` calls `init_board()` once; processes write only to their own servos.
- **Every process loop checks `estop`.** On exit, a process stops its motors, centers its servos, and releases GPIO.
- **Motion runs every command's actions in order.** Brain numbers each command (`command_id`) and sends it to motion, which forwards head gestures to vision, so "turn left and nod" keeps its order. Motion and vision stop anything older than the newest number. Chat and math answers aren't commands: their nod or head shake goes straight to vision and never interrupts motion.
- **Main reads input only after every process reports ready.** On Windows, a pending read on the inherited stdin pipe blocks child processes from starting.
- **Poll shared events with `is_set()`; never block in `Event.wait()`.** If a process dies while waiting on a multiprocessing Event, every later `set()` from another process hangs. Children watch main and set `estop` if it dies.

## Target limits

- Plan for a 2GB Pi 4 running Qwen2.5-0.5B. Avoid dependencies that add much memory.
- Keep OpenCV on 4.x. Haar face detection (`cv2.CascadeClassifier`) is missing from the OpenCV 5.0 Python package.
- Laptop results are valid for LLM accuracy but not for latency. Latency must be measured on the Pi.
