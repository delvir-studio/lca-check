# Speaks each narration line on this machine and notes when each word is said (words.json, for the captions).
#   python3 voice.py [line id ...]      (needs kokoro-onnx: set HYPERFRAMES_PYTHON to a venv that has it)
import json, os, subprocess, sys, tempfile
CLI = ["npx", "--yes", "hyperframes@0.10.46"]
os.makedirs("assets/voice", exist_ok=True)
words = json.load(open("words.json")) if os.path.exists("words.json") else {}
for l in json.load(open("narration.json"))["lines"]:
    if len(sys.argv) > 1 and l["id"] not in sys.argv[1:]:
        continue
    out = f"assets/voice/{l['id']}.wav"
    subprocess.run([*CLI, "tts", l.get("tts", l["text"]), "--voice", "af_heart", "--speed", "1.06", "--output", out], check=True, capture_output=True)
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(["ffmpeg", "-v", "error", "-i", out, "-ar", "16000", f"{d}/v.wav"], check=True)
        subprocess.run([*CLI, "transcribe", f"{d}/v.wav", "-d", d, "--engine", "whisper", "-m", "small.en"], check=True, capture_output=True)
        said = json.load(open(f"{d}/transcript.json"))
    words[l["id"]] = [[w["text"], round(w["start"], 2), round(w["end"], 2)] for w in (said if isinstance(said, list) else said["words"])]
    print(l["id"], "|", " ".join(w[0] for w in words[l["id"]]))  # read this against the script
open("words.json", "w").write("{\n" + ",\n".join(f" {json.dumps(k)}: {json.dumps(v)}" for k, v in words.items()) + "\n}\n")
