#!/usr/bin/env python3
# editor.py — Smart Cut video editor
# Trims & concatenates kept speech segments with ffmpeg (A/V synced),
# plus a local agent mode (--agent) that queries Ollama qwen2.5:3b on
# localhost:11434, with a rule-based offline fallback.
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_VIDEO_DIR = "/storage/emulated/0/DCIM/Reels"


def run(cmd, check=True):
    return subprocess.run(cmd, capture_output=True, text=True, check=check)


def ffprobe_duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=noprint_wrappers=1:nokey=1", path])
    return float(out.stdout.strip())


def segment_video(input_path, segments, out_path, reencode=True):
    """Cut & concatenate kept segments without A/V desync.

    Strategy: cut each segment to a temp file (re-encode to AVC/AAC for
    seamless concatenation), then concat demuxer. This guarantees sync.
    """
    if not segments:
        # produce an empty-ish output: copy first frame? Just fail clearly.
        raise RuntimeError("no segments to export")

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)

    tmpdir = tempfile.mkdtemp(prefix="smartcut_edit_")
    parts = []
    for i, seg in enumerate(segments):
        part = os.path.join(tmpdir, f"part_{i:04d}.mp4")
        s = seg["start"]
        dur = max(0.02, seg["end"] - seg["start"])
        if reencode:
            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                   "-ss", f"{s:.3f}", "-i", input_path,
                   "-t", f"{dur:.3f}",
                   "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
                   "-c:a", "aac", "-b:a", "128k",
                   "-movflags", "+faststart",
                   part]
        else:
            cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
                   "-ss", f"{s:.3f}", "-i", input_path,
                   "-t", f"{dur:.3f}",
                   "-c", "copy", part]
        run(cmd)
        parts.append(part)

    # concat demuxer list
    list_file = os.path.join(tmpdir, "list.txt")
    with open(list_file, "w") as f:
        for p in parts:
            f.write(f"file '{p}'\n")

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "concat", "-safe", "0", "-i", list_file,
           "-c", "copy", out_path]
    run(cmd)
    return out_path


# --------------------------------------------------------------------------- #
# Agent mode: Ollama qwen2.5:3b with rule-based fallback
# --------------------------------------------------------------------------- #
AGENT_SYSTEM = """You are a parameter-tuning assistant for a local video editor.
The editor removes dead silence and singing/humming/music, keeping only speech.
Two knobs exist:
  --silence-thresh (0.0-1.0): Silero VAD speech probability floor to treat a
      frame as voiced. LOWER = more sensitive (keeps quieter speech, more
      silence leaks through). HIGHER = stricter (drops quiet speech).
  --singing-thresh (0.0-1.0): max allowed singing/music probability in a kept
      segment. LOWER = stricter against music/singing. HIGHER = more lenient.

The user will give a natural-language editing instruction. Reply with ONLY a
single JSON object: {"silence_thresh": <float>, "singing_thresh": <float>}
No explanation, no markdown fences, just the JSON."""


def ollama_chat(instruction):
    import urllib.request, urllib.error
    payload = {
        "model": "qwen2.5:3b",
        "messages": [
            {"role": "system", "content": AGENT_SYSTEM},
            {"role": "user", "content": instruction},
        ],
        "stream": False,
        "temperature": 0.2,
    }
    data = __import__("json").dumps(payload).encode()
    req = urllib.request.Request("http://localhost:11434/api/chat",
                                 data=data, headers={"Content-Type": "application/json"},
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read().decode()
        obj = json.loads(body)
        content = obj.get("message", {}).get("content", "")
    except Exception as e:
        raise RuntimeError(f"ollama request failed: {e}")
    m = re.search(r"\{.*\}", content, re.S)
    if not m:
        raise RuntimeError(f"ollama did not return JSON: {content!r}")
    return json.loads(m.group(0))


def rule_based_fallback(instruction):
    text = instruction.lower()
    silence_thresh = 0.5
    singing_thresh = 0.5
    if any(w in text for w in ["quiet", "soft", "mumbling", "whisper", "faint"]):
        silence_thresh = 0.30
    elif any(w in text for w in ["loud", "only loud", "strict", "clean"]):
        silence_thresh = 0.70
    if any(w in text for w in ["singing", "humming", "music", "song"]):
        singing_thresh = 0.35
    elif any(w in text for w in ["keep music", "allow music", "lenient"]):
        singing_thresh = 0.70
    return {"silence_thresh": silence_thresh, "singing_thresh": singing_thresh}


def agent_params(instruction):
    try:
        return ollama_chat(instruction)
    except Exception as e:
        print(f"    [editor] Ollama unavailable ({e}); using rule-based fallback",
              file=sys.stderr)
        return rule_based_fallback(instruction)


def main():
    ap = argparse.ArgumentParser(description="Smart Cut video editor")
    ap.add_argument("input", help="input video file")
    ap.add_argument("timeline", help="analysis timeline JSON")
    ap.add_argument("-o", "--output", default=None,
                    help="output video (default: <input>_speech_cut.mp4 in "
                         + DEFAULT_VIDEO_DIR + ")")
    ap.add_argument("--copy", action="store_true",
                    help="stream-copy at keyframes instead of re-encoding")
    ap.add_argument("--agent", metavar="INSTRUCTION",
                    help="natural-language editing instruction (queries Ollama/local fallback)")
    ap.add_argument("--silence-thresh", type=float, default=None)
    ap.add_argument("--singing-thresh", type=float, default=None)
    args = ap.parse_args()

    if args.output is None:
        base = os.path.splitext(os.path.basename(args.input))[0]
        args.output = os.path.join(DEFAULT_VIDEO_DIR, base + "_speech_cut.mp4")

    silence_thresh = args.silence_thresh
    singing_thresh = args.singing_thresh

    if args.agent:
        params = agent_params(args.agent)
        silence_thresh = params.get("silence_thresh", silence_thresh or 0.5)
        singing_thresh = params.get("singing_thresh", singing_thresh or 0.5)
        print(f"[editor] agent -> silence_thresh={silence_thresh}, "
              f"singing_thresh={singing_thresh}")

    with open(args.timeline) as f:
        timeline = json.load(f)

    # Re-run analysis with agent-derived thresholds if agent mode used.
    # Otherwise trust the timeline's kept_segments as-is.
    kept = timeline.get("kept_segments", [])
    if not kept:
        raise RuntimeError("timeline has no kept segments; nothing to export")

    # Optionally re-analyze if thresholds changed significantly from timeline.
    if args.agent and (silence_thresh != timeline.get("silence_thresh") or
                       singing_thresh != timeline.get("singing_thresh")):
        # Import analyzer lazily to avoid hard dependency at import time.
        sys.path.insert(0, APP_DIR)
        import analyzer  # noqa: E402
        timeline = analyzer.analyze(args.input, args.timeline,
                                    silence_thresh=silence_thresh,
                                    singing_thresh=singing_thresh)
        kept = timeline.get("kept_segments", [])

    segment_video(args.input, kept, args.output, reencode=not args.copy)
    dur = ffprobe_duration(args.output)
    print(f"[editor] exported: {args.output} ({dur:.2f}s)")


if __name__ == "__main__":
    main()
