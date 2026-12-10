#!/usr/bin/env bash
# Start WALL-E by hand after the Pi boots: speaker volume, pigpiod, the LLM server, then the robot
# with every part that is wired (only the ultrasonic sensor stays mocked).
#
#   bash ~/wall_e/deploy/start_robot.sh
#
# It asks for the sudo password once if needed (pigpiod, the LLM service, the PiTFT console).
# Stop the robot with the bottom PiTFT button (e-stop), "quit", or Ctrl+C; the LLM server is
# stopped too if this script started it. Over SSH, closing the connection stops the robot, so
# for a demo use the systemd services instead (see HANDOFF.md, "Run at boot").
set -uo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
SPEAKER_CARD="Headphones"   # the Pi's 3.5mm jack
SPEAKER_VOLUME="90%"        # alsactl store doesn't survive a reboot here, so set it every start
LLM_SERVICE="walle-llm"
LLM_HEALTH="http://127.0.0.1:8080/health"
LLM_WAIT_SECONDS=120

step() { printf '\n==> %s\n' "$1"; }
warn() { printf 'WARNING: %s\n' "$1"; }

started_llm=0
console_detached=0

cleanup() {
    if [ "$console_detached" = 1 ]; then
        sudo sh -c 'echo 1 > /sys/class/vtconsole/vtcon1/bind' 2>/dev/null || true
    fi
    if [ "$started_llm" = 1 ]; then
        step "Stopping the LLM server"
        sudo systemctl stop "$LLM_SERVICE" || true
    fi
}
trap cleanup EXIT

if pgrep -f '^(/usr/bin/)?python3( -u)? -m walle\.main' >/dev/null; then
    echo "walle.main is already running; stop it first." >&2
    exit 1
fi

step "Speaker volume $SPEAKER_VOLUME"
amixer -q -c "$SPEAKER_CARD" sset PCM "$SPEAKER_VOLUME" || warn "couldn't set the volume (is the $SPEAKER_CARD card there?)"

step "pigpiod (servos)"
if pgrep -x pigpiod >/dev/null; then
    echo "already running"
else
    sudo pigpiod || { echo "pigpiod didn't start; the servos need it." >&2; exit 1; }
    for _ in $(seq 20); do
        python3 -c 'import pigpio, sys; pi = pigpio.pi(); ok = pi.connected; pi.stop(); sys.exit(0 if ok else 1)' \
            2>/dev/null && break
        sleep 0.25
    done
fi

step "LLM server ($LLM_SERVICE)"
if curl -sf "$LLM_HEALTH" >/dev/null; then
    # A server started by hand already holds port 8080; the service would only fail and restart.
    echo "a server is already answering on port 8080; using it"
elif systemctl is-active --quiet "$LLM_SERVICE"; then
    echo "already running"
else
    sudo systemctl start "$LLM_SERVICE" && started_llm=1
fi
printf 'waiting for it to load the model'
for _ in $(seq "$LLM_WAIT_SECONDS"); do
    curl -sf "$LLM_HEALTH" >/dev/null && break
    printf '.'
    sleep 1
done
if curl -sf "$LLM_HEALTH" >/dev/null; then
    echo " ready"
else
    echo
    warn "the LLM server isn't answering; chat and word problems will say \"I don't know.\""
fi

step "Controller"
if grep -q 'Name="Pro Controller"' /proc/bus/input/devices; then
    echo "connected"
else
    warn "Pro Controller not connected: press its HOME button (the robot connects on its own later)"
fi

step "PiTFT console"
if sudo sh -c 'echo 0 > /sys/class/vtconsole/vtcon1/bind' 2>/dev/null; then
    console_detached=1
    echo "console detached while the robot draws on the screen"
fi

step "Starting WALL-E (top PiTFT button: voice/controller mode, bottom button: e-stop)"
cd "$REPO"
WALLE_MOCK=ultrasonic WALLE_DISPLAY=framebuffer PYTHONUNBUFFERED=1 python3 -m walle.main
status=$?
step "WALL-E stopped (exit $status)"
exit "$status"
