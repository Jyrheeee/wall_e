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
- Commits so far: `43d7f0b` (steps 1-7), `adeb44e` (steps 8-9), `149e048` (review fixes), then this handoff.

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
| Part | Status | `WALLE_MOCK` |
|---|---|---|
| PiTFT (display, buttons) | Connected; display test passed | `buttons` can be real |
| USB mic | Connected | — |
| USB speaker | Not connected | use `WALLE_SPEECH=log` until it is |
| Camera Module 3 | Not connected | use `WALLE_CAMERA=none` |
| PCA9685 + 4 servos | Not connected (no 0x40 on I2C) | keep `servos` mocked |
| Motors (TB6612FNG) | Not wired yet | keep `motors` mocked |
| HC-SR04 | Not wired yet | keep `ultrasonic` mocked |

Proposed pins, not confirmed with the teammate: push-to-talk GPIO 17, e-stop GPIO 26,
ultrasonic trigger 4 and echo 12. Motor pins come from the Lab 3 code. All pins live in `walle/config.py`.

## What's done
Steps 1-9 are written and tested on the laptop (428 pytest tests pass there). The real
drivers (motors, PCA9685, buttons, HC-SR04) are tested only against fake GPIO and I2C.
On the Pi so far: install (`deploy/setup_pi.sh`) finished, and the PiTFT test image looked right.

Key results to keep in mind (laptop, typed input unless noted):
- Command understanding: 97% on the main 30 commands, 85% on 40 new phrasings before tuning.
  The 0.5B model alone scored ~65% when it also chose actions, so rules choose all actions.
- A narrow LLM that picks an action for unrecognized text was measured and rejected
  (0.5B moved on 17% of must-not-move sentences).
- Voice with espeak's robotic voice: 73-80%. A whisper `--prompt` with command words added
  ~5 points but invented commands ("turn left, turn right, turn right, turn right"), so it's off.
- Laptop whisper ~0.8 s, webcam tracking ~28 fps. None of this is measured on the Pi yet.

## Next tasks, in order
1. **Measure on the Pi.** `git pull`, `bash deploy/setup_pi.sh` again (it skips builds and
   models, and installs the updated units), then `python3 -m pytest walle/tests -q`. Then measure:
   - PiTFT: show each of the 7 symbols (`walle.hw.display.FramebufferDisplay`, `SYMBOLS`) and
     ask the user how they look.
   - Mic and whisper: RMS of 3 s of silence and of speech ("turn left and dance", "what is
     twelve times seven", "how are you"), transcripts, whisper time. Check `SILENCE_RMS` (150).
   - LLM: `llama-bench -t 4 -p 128 -n 32`, `free -h` with llama-server running, and
     `python3 -m walle.tests.eval_llm` (main and `--commands walle/tests/commands_varied.json`).
   - Whole robot: `WALLE_MOCK=all WALLE_CAMERA=none WALLE_SPEECH=log python3 -m walle.main`,
     a few commands, reply times.
   Record the numbers in `wall_e_project_context.md` and adjust `config.py` (for example
   `SILENCE_RMS`, LLM threads or context) if they call for it.
2. **Animated face.** Agreed plan, not started. Precompute every animation frame as RGB565
   bytes at startup, so playback is only a 150KB write to `/dev/fb0` per frame (about 1-3% of
   a core at 10-15 fps, so it works even while the LLM runs; the only risk is a little stutter).
   Ideas: blinking eyes on the faces, moving sound bars while listening, a bobbing question
   mark while thinking, twinkling stars, a talking mouth while speaking. Keep drawing in
   `walle/hw/display.py`, keep timing logic pure and tested, and check it in a laptop-style
   preview (save frames as images) before trying it on the PiTFT.
3. **Bring up hardware as it gets wired.** Remove each part from `WALLE_MOCK` once it's
   connected, and calibrate the `config.py` values marked "calibrate" (servo limits and
   directions, motor directions, turn timing, tracking gains, `CAMERA_FLIP`). Check that
   `systemctl stop walle` stops the motors (the unit uses `KillMode=mixed` for this).
4. **Run at boot** once it works: `sudo systemctl enable --now walle-llm walle`, with
   `WALLE_MOCK` in `walle.service` set to match what's wired.

## Known issues (backlog)
- Chat says "I don't know." too often (for example "Tell me something interesting.") and
  sometimes repeats a prompt example ("I'm WALL-E, a little robot."). Needs a small chat
  quality check before changing `walle/llm/chat_prompt.json`.
- "Hooray, we won!" isn't a command: the clause after the comma isn't understood. "Hooray!" works.
- The chat model may claim to act ("I'm walking forward.") without moving. List the supported
  phrases (section 7 of the context doc) in the demo script.
- Voice accuracy with a real person's voice is unmeasured; the whisper prompt decision should
  be rechecked then.
- The USB speaker may show up as another generic "USB PnP Sound Device"; check that it gets a
  name distinct from the mic, then set `WALLE_SPEAKER`.

## Lessons learned (don't repeat these)
- OpenCV 5 dropped `cv2.CascadeClassifier`; stay on OpenCV 4 (apt `python3-opencv`).
- Never block on a shared multiprocessing `Event.wait()`; a dead waiter makes `set()` hang. Poll `is_set()`.
- On Windows, a child process can't start while main reads the inherited stdin, so main waits for every process to be ready first.
- Number commands (`command_id`) instead of using an interrupt flag; the flag lost back-to-back commands.
- Don't put a comma-split amount into a separate clause: whisper writes "turn right, 45 degrees".
- Run Claude Code from `~/wall_e` (or `/home/pi`), never from a folder you're about to delete.
