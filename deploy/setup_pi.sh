#!/usr/bin/env bash
# Set up the Pi for WALL-E: packages, llama.cpp, whisper.cpp, models, and systemd services.
# Run from the repo: bash deploy/setup_pi.sh   (safe to run again; finished steps are skipped)
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
MODELS="$HOME/models"
LLM_MODEL="qwen2.5-0.5b-instruct-q4_k_m.gguf"
LLM_URL="https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/resolve/main/$LLM_MODEL"
WHISPER_MODEL="ggml-tiny.en.bin"
WHISPER_URL="https://huggingface.co/ggerganov/whisper.cpp/resolve/main/$WHISPER_MODEL"
FACE_MODEL="face_detection_yunet_2023mar.onnx"
FACE_URL="https://github.com/opencv/opencv_zoo/raw/main/models/face_detection_yunet/$FACE_MODEL"

step() { printf '\n==> %s\n' "$1"; }

download() {  # download URL FILE, keeping a partial file out of the way until it finishes
    if [ -f "$2" ]; then echo "have $2"; return; fi
    wget -q --show-progress -O "$2.part" "$1"
    mv "$2.part" "$2"
}

build() {  # build REPO_DIR TARGET...
    local dir="$1"; shift
    cmake -S "$dir" -B "$dir/build" -DCMAKE_BUILD_TYPE=Release
    # -j2: four jobs can run out of memory on a 2GB Pi.
    cmake --build "$dir/build" -j2 --target "$@"
}

step "Disk space before"
df -h /

step "Packages (no full-upgrade, which could replace the lab kernel)"
sudo apt update
sudo apt install -y espeak-ng python3-opencv opencv-data python3-requests python3-smbus2 \
    python3-numpy python3-pygame python3-picamera2 python3-pytest alsa-utils wget \
    git cmake build-essential libcurl4-openssl-dev
# The drivers import RPi.GPIO. On recent Raspberry Pi OS it's rpi-lgpio; install it only if missing,
# so an existing install from the lab setup stays as it is.
python3 -c "import RPi.GPIO" 2>/dev/null || sudo apt install -y python3-rpi-lgpio

step "llama.cpp"
[ -d "$HOME/llama.cpp" ] || git clone --depth 1 https://github.com/ggml-org/llama.cpp "$HOME/llama.cpp"
build "$HOME/llama.cpp" llama-server llama-bench

step "whisper.cpp"
[ -d "$HOME/whisper.cpp" ] || git clone --depth 1 https://github.com/ggml-org/whisper.cpp "$HOME/whisper.cpp"
build "$HOME/whisper.cpp" whisper-cli

step "Models"
mkdir -p "$MODELS"
download "$LLM_URL" "$MODELS/$LLM_MODEL"
download "$WHISPER_URL" "$MODELS/$WHISPER_MODEL"
download "$FACE_URL" "$MODELS/$FACE_MODEL"

step "systemd services (installed, not enabled)"
# The unit files are written for user pi with the repo at /home/pi/wall_e; fill in the real ones.
for unit in walle-llm.service walle.service; do
    sed -e "s#/home/pi/wall_e#$REPO#g" -e "s#/home/pi#$HOME#g" -e "s#^User=pi\$#User=$(id -un)#" \
        "$REPO/deploy/$unit" > "/tmp/$unit"
    sudo install -m 644 "/tmp/$unit" /etc/systemd/system/
    rm "/tmp/$unit"
done
sudo systemctl daemon-reload

step "Disk space after"
df -h /

cat <<'EOF'

Done. Next:
  1. Tests:           python3 -m pytest walle/tests -q
  2. LLM server:      sudo systemctl start walle-llm   (enable it to start at boot)
  3. Try the robot:   WALLE_MOCK=all python3 -m walle.main
  4. Run at boot:     sudo systemctl enable --now walle-llm walle
EOF
