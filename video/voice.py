# Speaks each narration line on this machine. python3 voice.py [line id ...]   (needs kokoro-onnx: set HYPERFRAMES_PYTHON to a venv that has it)
import json, os, subprocess, sys
os.makedirs("assets/voice", exist_ok=True)
for l in json.load(open("narration.json"))["lines"]:
    if len(sys.argv) > 1 and l["id"] not in sys.argv[1:]:
        continue
    out = f"assets/voice/{l['id']}.wav"
    subprocess.run(["npx", "--yes", "hyperframes@0.10.46", "tts", l.get("tts", l["text"]), "--voice", "af_heart", "--speed", "1.06", "--output", out], check=True, capture_output=True)
    print(l["id"], subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", out], text=True).strip())
