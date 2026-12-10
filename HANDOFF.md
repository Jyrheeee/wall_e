# Handoff: continuing WALL-E development on the Pi

Development moves from the Windows laptop to Claude Code on the Pi (2026-11-30). This file is
what a new session needs beyond the code. Read it with `CLAUDE.md` (design rules, commands)
and `wall_e_project_context.md` (requirements, hardware, architecture, measurements).

## Working with the user
- The user writes in Korean; answer in Korean. Keep summaries short and structured.
- Commit and push only when the user asks.
- You can't run sudo. Give the exact command and let the user run it in their terminal.
- Ask before deleting files or changing boot config (`/boot/firmware/config.txt`, `cmdline.txt`).
- When something needs the user to look or listen (PiTFT, speaker, mic), say exactly what to
  check and wait for their answer.

## Git
- Repo: `~/wall_e`, remote `github-walle:Jyrheeee/wall_e.git` (private). The deploy key
  `~/.ssh/walle_deploy` has write access, so `git push` works from the Pi.
- Always `git pull` before starting work. The laptop may still push changes.
- Commits so far: `43d7f0b` (steps 1-7), `adeb44e` (steps 8-9), `149e048` (review fixes),
  `5157488` (this handoff), `9629f74` (drivers matched to the wiring), then the animated face (laptop).

## Where things are on the Pi
| What | Where |
|---|---|
| Code | `~/wall_e` (system `python3`, apt packages, no venv) |
| llama.cpp | `~/llama.cpp/build/bin/llama-server`, `llama-bench` |
| whisper.cpp | `~/whisper.cpp/build/bin/whisper-cli` |
| Models | `~/models/qwen2.5-0.5b-instruct-q4_k_m.gguf`, `~/models/ggml-tiny.en.bin` |
| systemd units | `/etc/systemd/system/walle-llm.service`, `walle.service` (installed, not enabled) |
| Lab 4 kernel patch backup | `~/lab4_backup` (`~/linux` was deleted to free space) |
| Lab 3 motor code | `~/two_wheel.py`, `~/motor_control.py` (keep them) |

Facts: Raspberry Pi 4, 1.8Gi RAM, Debian 13 trixie, kernel 6.18 PREEMPT_RT, Python 3.13.
PiTFT 2.8" capacitive is `/dev/fb0` (320x240 RGB565 little-endian, orientation already correct).
USB mic is `plughw:CARD=Device,DEV=0`.

## Resource limits that change how you work
- **RAM.** VS Code's remote server (~500MB) and Claude Code (~260MB) use most of the free RAM.
  llama-server adds ~600MB. Measurements taken with VS Code and Claude running are pessimistic.
  For real latency numbers, the user should run `python3 -m walle.main` over a plain SSH
  terminal with VS Code closed. Stop any llama-server you start when you're done.
- **Disk.** Space is tight (VS Code downloads a new server on updates, ~650MB each). Check
  `df -h /` before big downloads, and offer to remove old servers in `~/.vscode-server/cli/servers`
  that no process is using.
- **CPU.** llama-server and whisper use all 4 cores while they run. Vision pauses tracking then.

## Hardware status
Checked on the robot 2026-11-30, starting from the teammate's test code (`driver_control/`,
`testing/`, untracked: read only, never edit, delete, or commit them).

| Part | Status |
|---|---|
| PiTFT (display; buttons 17/22/23/27, top to bottom) | Mounted upside down (`PITFT_UPSIDE_DOWN`). Animations checked 2026-12-09: no stutter while the LLM runs, mouth matches speech. Button 17 = push-to-talk for now, 27 = e-stop; both work in `walle.main` |
| USB mic (TI PCM2902, shows as "C-Media USB PnP") | Works; whisper got all three test sentences right. Strong rumble below 100 Hz, so the silence check uses the level above `SPEECH_HIGHPASS_HZ` (silence 297, speech 1021-1171, `SILENCE_RMS = 550`). Speaking a little farther away dropped to 667 and "two plus two" became "two of us too": the mic should face the speaker |
| Speaker | 3.5mm jack (`SPEAKER_DEVICE` default), `ESPEAK_AMPLITUDE = 200`, PCM 90%, dial up. `alsactl store` didn't survive a reboot (PCM came back at 78%, probably PipeWire): set it again with `amixer -c Headphones sset PCM 90%`, or have the code set it at startup (not built yet). Robot voice speed 135, pitch 55 (`ESPEAK_ARGS`); eval_voice keeps 150/70 (`EVAL_ESPEAK_ARGS`) |
| Camera Module 3 | Connected, mounted on its side: `CAMERA_ROTATE = 270` gives an upright frame. Full-view sensor mode, FOV about 41x31. Face tracking works on the robot (2026-12-09): the head follows well with YuNet (`FACE_DETECTOR`), face found in 89-100% of frames while someone stands in front; Haar found 8%. `TRACK_FPS = 15` with one OpenCV thread (vision ~88% of a core; 4 threads at 25 fps took 2.5 cores and hit 80 C) |
| Head servos (GPIO 4 pan, 26 tilt, pigpio) | Work. Straight ahead is pan 55 (`HEAD_PAN_CENTER`); larger pan looks left (`PAN_SIGN = -1`), larger tilt looks down |
| Arm servos (GPIO 12 left, 19 right, pigpio) | Work. They can't go below horizontal, so they rest horizontal. `map`: left 175 = horizontal, 30 = up; right -30 = horizontal, 100 = up. Arms glide on an S-curve at `ARM_SPEED = 150` to stop the wobble |
| Motors (TB6612FNG, Lab 3 pins) | Work with our code (wheels off the ground): forward, back, left, right all correct. `DRIVE_SPEED = 1.0`. Turn timing not measured yet |
| HC-SR04 | Not used (no free pins); motion always uses the mock sensor |
| Switch Pro Controller | Paired over Bluetooth (press HOME to reconnect after a reboot). Controller mode built 2026-12-09 (`walle/procs/controller.py`). Mapping checked: A/B/X/Y, L/R (BTN_TL/TR, arms up), ZL/ZR (BTN_TL2/TR2, arms down), minus, plus, sticks (up reads negative). Sticks, gestures, mode switching, and A push-to-talk all reached motion and vision. The Bluetooth link dropped twice after 10-14 minutes (kernel logs dropped reports all the time); the controller process reconnects when HOME is pressed. Whether the wheels actually turned was not confirmed (motor battery?) |

- After a boot, the user starts the robot with `bash ~/wall_e/deploy/start_robot.sh`: it sets PCM 90%,
  runs `sudo pigpiod` and `sudo systemctl start walle-llm`, detaches the console from the PiTFT,
  and runs `walle.main` with `WALLE_MOCK=ultrasonic`. pigpiod isn't a service yet.
- 2026-12-09 evening, open problem: the servos stopped moving although the Pi sends correct pulses
  on all four pins (pin levels sampled at 4-10% duty, matching the commanded widths). Check the
  servo battery voltage and the shared GND first. Motors turned in place only in short bursts on
  the floor while the log showed steady commands: likely battery or floor friction.
- Chat history is off (`LLM_HISTORY_TURNS = 0`): two misheard commands answered "I'm sorry, I
  didn't understand." made the model answer "Do you like music?" with "I don't know.".
- Heat: after about an hour of everything running, the Pi hit 83.7 C and throttled (whisper 9 s,
  chat 11-13 s instead of 6.5 s and 5 s).
- Heat: the Pi reached 80 C during tracking with 4 OpenCV threads and has hit its soft temperature
  limit (`vcgencmd get_throttled` 0x80000). A fan and heatsink are strongly recommended before the demo.
- Every GPIO pin is in use (list at the top of the GPIO section in `walle/config.py`).
- Controls (agreed with the user, built 2026-12-09): controller A = push-to-talk in both modes, and
  spoken commands keep working in controller mode. PiTFT button 17 (top) or `!mode` switches modes
  (the robot says "Controller mode" / "Voice mode"); button 27 (bottom) = e-stop. Controller mode:
  left stick drives like the teammate's code (4 directions, full power, centered stick needed to
  start), right stick moves the head (face tracking pauses), L/R raise and ZL/ZR lower the arms,
  B nod, X wave, Y dance, minus stop, plus servos to rest. Wheels stop if the controller process is
  silent for 0.3 s.

## What's done
Steps 1-9 are written and tested on the laptop (428 pytest tests pass there). The real
drivers (motors, PCA9685, buttons, HC-SR04) are tested only against fake GPIO and I2C.
On the Pi so far: install (`deploy/setup_pi.sh`) finished, and the PiTFT test image looked right.
On 2026-11-30 the drivers were matched to the robot's wiring (pigpio servos, camera rotation,
speaker loudness) and checked on the hardware. On 2026-12-09: PiTFT animations checked (and
turned upright), a thinking face replaced the question mark while whisper and the LLM run (the
question mark now means "didn't understand"), mic calibrated, robot voice changed, and small talk
("how are you", "hello", "thank you", ...) answered by rules. 525 tests pass on the Pi.

Measured on the Pi 2026-12-09 (VS Code and Claude running, CPU otherwise ~95% idle):
- whisper tiny.en: 6.4-6.9 s per clip; 5.5-5.7 s of it is the encoder, which scales with threads
  (2: 9.5 s, 3: 6.7 s, 4: 5.5 s), so it is compute-bound, not slowed by VS Code. `-ac 1024`
  took 5.1 s and stayed correct; `-ac 768` took 3.7 s and `-ac 512` 2.6 s but heard "What is" as
  "Where is", which the math rules don't parse. Decide with eval_voice before changing it.
- Chat replies 5.2-9.1 s, voice turns 7.5 s (math by rules) to 14.5 s (chat) from button release.
  Expect only modest gains with VS Code closed (mostly LLM, through less swapping).

Key results to keep in mind (laptop, typed input unless noted):
- Command understanding: 97% on the main 30 commands, 85% on 40 new phrasings before tuning.
  The 0.5B model alone scored ~65% when it also chose actions, so rules choose all actions.
- A narrow LLM that picks an action for unrecognized text was measured and rejected
  (0.5B moved on 17% of must-not-move sentences).
- Voice with espeak's robotic voice: 73-80%. A whisper `--prompt` with command words added
  ~5 points but invented commands ("turn left, turn right, turn right, turn right"), so it's off.
- Laptop whisper ~0.8 s, webcam tracking ~28 fps. None of this is measured on the Pi yet.

## Next tasks, in order
1. **Measure on the Pi** (PiTFT and mic are done, see What's done). Over SSH with VS Code closed:
   - whisper: compare `-ac 768` and `-ac 1024` against the default with `eval_voice`.
   - LLM: `llama-bench -t 4 -p 128 -n 32`, `free -h` with llama-server running, and
     `python3 -m walle.tests.eval_llm` (main and `--commands walle/tests/commands_varied.json`).
   - Whole robot: `WALLE_MOCK=all WALLE_CAMERA=none WALLE_SPEECH=log python3 -m walle.main`,
     a few commands, reply times.
   Record the numbers in `wall_e_project_context.md` and adjust `config.py` (for example
   `SILENCE_RMS`, LLM threads or context) if they call for it.
2. **Controller mode follow-up.** Confirm the wheels turn when driven with the stick (check the
   motor battery), and decide what to do about Bluetooth drops before the demo (say "Controller
   disconnected" aloud, keep the controller charged and close to the Pi).
3. **Finish the hardware bring-up.** Pins, directions, servo maps, speaker, mic, buttons, and face
   tracking are done (see Hardware status). Still to do on the robot: scanning when the face is
   lost (not looked at closely yet), a spoken movement command, `TURN_SECONDS_PER_DEGREE` on the
   floor, a full run with everything at once (tracking, LLM, controller: watch the temperature),
   and checking that `systemctl stop walle` stops the motors (`KillMode=mixed`).
4. **Small things:** set the speaker volume (PCM 90%) at startup; the spoken smoke test leaves
   `walle.main` running when it fails (make `Robot` always clean up); decide whether the question
   mark should fall back to the plain face after a few seconds.
5. **Run at boot** once it works: `sudo systemctl enable --now walle-llm walle`, with
   `WALLE_MOCK` in `walle.service` set to match what's wired, and a pigpiod service.

## Known issues (backlog)
- Chat says "I don't know." too often (for example "Tell me something interesting.") and
  sometimes repeats a prompt example (it answered "How are you?" with "I'm WALL-E, a little
  robot." before small talk moved to rules). Needs a small chat quality check before changing
  `walle/llm/chat_prompt.json`.
- "Hooray, we won!" isn't a command: the clause after the comma isn't understood. "Hooray!" works.
- The chat model may claim to act ("I'm walking forward.") without moving. List the supported
  phrases (section 7 of the context doc) in the demo script.
- Voice accuracy with a real person's voice is unmeasured; the whisper prompt decision should
  be rechecked then.

## Lessons learned (don't repeat these)
- OpenCV 5 dropped `cv2.CascadeClassifier`; stay on OpenCV 4 (apt `python3-opencv`).
- Never block on a shared multiprocessing `Event.wait()`; a dead waiter makes `set()` hang. Poll `is_set()`.
- On Windows, a child process can't start while main reads the inherited stdin, so main waits for every process to be ready first.
- Number commands (`command_id`) instead of using an interrupt flag; the flag lost back-to-back commands.
- Don't put a comma-split amount into a separate clause: whisper writes "turn right, 45 degrees".
- Run Claude Code from `~/wall_e` (or `/home/pi`), never from a folder you're about to delete.
