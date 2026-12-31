#!/bin/sh
set -eu
mkdir -p models
digest=6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e
check() {
    printf '%s  %s\n' "$digest" "$1" | sha256sum -c -
}
if [ -f models/qwen.gguf ]; then
    check models/qwen.gguf
else
    curl -fL --retry 3 -C - -o models/qwen.partial \
        https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/resolve/main/qwen2.5-1.5b-instruct-q4_k_m.gguf
    check models/qwen.partial
    mv models/qwen.partial models/qwen.gguf
fi
