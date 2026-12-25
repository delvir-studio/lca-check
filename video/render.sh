#!/usr/bin/env bash
# Renders the film and levels the sound to -16 LUFS in two passes. Usage: video/render.sh  (after voice.py and build.py)
set -euo pipefail
cd "$(dirname "$0")"; mkdir -p out
OUT=out/lca-check-demo.mp4
npx --yes hyperframes@0.10.46 render -o out/raw.mp4 -q delivery --video-frame-format png
M=$(ffmpeg -hide_banner -nostats -i out/raw.mp4 -af loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json -f null - 2>&1 | sed -n '/^{/,/^}/p')
v() { echo "$M" | python3 -c "import json,sys; print(json.load(sys.stdin)['$1'])"; }
ffmpeg -v error -y -i out/raw.mp4 -c:v copy -c:a aac -b:a 192k -ar 48000 -movflags +faststart -map_metadata -1 \
  -af "loudnorm=I=-16:TP=-1.5:LRA=11:measured_I=$(v input_i):measured_TP=$(v input_tp):measured_LRA=$(v input_lra):measured_thresh=$(v input_thresh):offset=$(v target_offset):linear=true" "$OUT"
cp captions.srt out/lca-check-demo.srt
ffprobe -v error -show_entries format=duration,size:stream=codec_name,width,height,r_frame_rate -of default=nw=1 "$OUT"
