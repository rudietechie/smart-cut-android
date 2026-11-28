#!/usr/bin/env python3
# analyzer.py — Smart Cut audio analysis pipeline
# Extracts 16kHz mono WAV via ffmpeg, runs Silero VAD to strip dead silence,
# classifies each vocal chunk with YAMNet/PANNs (or scipy spectral fallback),
# discards singing/humming/music, merges kept speech with 150ms padding,
# and writes a clean JSON timeline.
#
# Usage:
#   python analyzer.py input.mp4 --out timeline.json
#   python analyzer.py input.mp4 --out timeline.json --silence-thresh 0.5 --singing-thresh 0.5
import argparse
import csv
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np

try:
    import soundfile as sf
    HAVE_SOUNDFILE = True
except Exception:
    HAVE_SOUNDFILE = False
    from scipy.io import wavfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(APP_DIR, "models")
SAMPLE_RATE = 16000
FRAME_MS = 30
FRAME_SAMPLES = int(SAMPLE_RATE * FRAME_MS / 1000)  # 480 samples @16k
PADDING_S = 0.150  # 150ms speech buffer padding


# --------------------------------------------------------------------------- #
# ffmpeg audio extraction
# --------------------------------------------------------------------------- #
def extract_audio(video_path, out_wav):
    """Extract 16kHz mono WAV from video via ffmpeg."""
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", video_path,
        "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
        "-sample_fmt", "s16", out_wav,
    ]
    subprocess.run(cmd, check=True)


def load_wav(path):
    if HAVE_SOUNDFILE:
        data, sr = sf.read(path, dtype="float32")
        if sr != SAMPLE_RATE:
            raise RuntimeError(f"unexpected sample rate {sr}")
        if data.ndim > 1:
            data = data.mean(axis=1)
        return data, sr
    sr, data = wavfile.read(path)
    if sr != SAMPLE_RATE:
        raise RuntimeError(f"unexpected sample rate {sr}")
    if data.ndim > 1:
        data = data.mean(axis=1)
    data = data.astype(np.float32)
    if data.dtype.kind == "i":
        data = data / np.iinfo(data.dtype).max
    return data, sr


# --------------------------------------------------------------------------- #
# Silero VAD (ONNX) — falls back to adaptive energy-based VAD if missing
# --------------------------------------------------------------------------- #
class SileroVAD:
    def __init__(self, model_path):
        self.model_path = model_path
        self.session = None
        self.noise_floor = None
        self._load()

    def _load(self):
        try:
            import onnxruntime as ort
            so = ort.SessionOptions()
            so.log_severity_level = 3
            self.session = ort.InferenceSession(self.model_path, sess_options=so,
                                                providers=["CPUExecutionProvider"])
            self.input_name = self.session.get_inputs()[0].name
            self.state = np.zeros((2, 1, 128), dtype=np.float32)
        except Exception as e:
            print(f"    [analyzer] Silero ONNX unavailable ({e}); using adaptive energy-VAD fallback",
                  file=sys.stderr)
            self.session = None

    def speech_probs(self, audio, silence_thresh=0.5, motovlog=False):
        """Return per-frame speech probabilities (list of float, len = num frames)."""
        if self.session is None:
            return self._adaptive_energy_vad(audio, silence_thresh, motovlog)
        probs = []
        num_frames = max(1, math.ceil(len(audio) / FRAME_SAMPLES))
        for i in range(num_frames):
            start = i * FRAME_SAMPLES
            chunk = audio[start:start + FRAME_SAMPLES]
            if len(chunk) < FRAME_SAMPLES:
                chunk = np.pad(chunk, (0, FRAME_SAMPLES - len(chunk)))
            x = chunk.reshape(1, -1).astype(np.float32)
            out, self.state = self.session.run(None, {self.input_name: x,
                                                      "state": self.state,
                                                      "sr": np.array(SAMPLE_RATE, dtype=np.int64)})
            probs.append(float(out[0][0]))
        return probs

    def _estimate_noise_floor(self, audio):
        """Estimate background noise level from quietest 10% of frames."""
        frame_energy = []
        num_frames = max(1, math.ceil(len(audio) / FRAME_SAMPLES))
        for i in range(num_frames):
            start = i * FRAME_SAMPLES
            chunk = audio[start:start + FRAME_SAMPLES]
            if len(chunk) == 0:
                frame_energy.append(0.0)
                continue
            frame_energy.append(np.sqrt(np.mean(chunk ** 2) + 1e-9))
        frame_energy = np.array(frame_energy)
        # Use 10th percentile as noise floor (quietest frames = background)
        noise_floor = np.percentile(frame_energy[frame_energy > 0], 10) if np.any(frame_energy > 0) else 1e-6
        return max(noise_floor, 1e-6)

    def _adaptive_energy_vad(self, audio, silence_thresh=0.5, motovlog=False):
        """
        Adaptive RMS-energy VAD with noise floor estimation.
        For motovlogging: estimates constant background (wind/engine) and uses SNR threshold.
        """
        probs = []
        num_frames = max(1, math.ceil(len(audio) / FRAME_SAMPLES))
        
        # Estimate noise floor from quietest frames
        noise_floor = self._estimate_noise_floor(audio)
        
        # For motovlogging, use SNR-based threshold (signal must be N dB above noise)
        # silence_thresh maps to required SNR: 0.3->3dB(2x), 0.5->6dB(4x), 0.7->9dB(8x)
        if motovlog:
            snr_db = silence_thresh * 18.0  # 0.3=5.4dB(3.5x), 0.5=9dB(8x), 0.7=12.6dB(18x)
            min_snr = 10 ** (snr_db / 10.0)
        else:
            # Original behavior: relative to global RMS
            global_rms = np.sqrt(np.mean(audio ** 2) + 1e-9)
            min_snr = None
        
        for i in range(num_frames):
            start = i * FRAME_SAMPLES
            chunk = audio[start:start + FRAME_SAMPLES]
            if len(chunk) == 0:
                probs.append(0.0)
                continue
            c_rms = np.sqrt(np.mean(chunk ** 2) + 1e-9)
            
            if motovlog and noise_floor > 0:
                # SNR-based: probability based on how much above noise floor
                snr = c_rms / noise_floor
                prob = min(1.0, snr / min_snr)
            else:
                # Original relative-to-global-RMS behavior
                prob = min(1.0, c_rms / (global_rms * 0.5 + 1e-9))
            probs.append(float(prob))
        return probs


def vad_segments(probs, thresh, min_speech_s=0.25, min_silence_s=0.15):
    """Convert per-frame probs to speech [start,end] segments (seconds)."""
    hop = FRAME_MS / 1000.0
    voiced = [p >= thresh for p in probs]
    min_speech_frames = max(1, int(round(min_speech_s / hop)))
    min_silence_frames = max(1, int(round(min_silence_s / hop)))

    segments = []
    i = 0
    n = len(voiced)
    while i < n:
        if not voiced[i]:
            i += 1
            continue
        start = i
        while i < n and voiced[i]:
            i += 1
        end = i - 1
        if (end - start + 1) >= min_speech_frames:
            segments.append([start * hop, (end + 1) * hop])
    return segments


# --------------------------------------------------------------------------- #
# Audio event classifier (YAMNet TFLite via tflite-runtime) — scipy fallback
# --------------------------------------------------------------------------- #
class AudioClassifier:
    SINGING_CLUES = {"singing", "humming", "music", "male singing", "female singing",
                     "rap", "karaoke", "choir"}
    SPEECH_CLUES = {"speech", "male speech", "female speech", "child speech",
                    "conversation", "narration", "announcement"}

    def __init__(self, model_path, labels_path):
        self.model_path = model_path
        self.labels_path = labels_path
        self.interpreter = None
        self.input_details = None
        self.output_details = None
        self.labels = []
        self._load()

    def _load(self):
        # Prefer tflite-runtime (already installed via Termux pkg). Falls back
        # to scipy spectral classification if the .tflite is absent/malformed.
        if not os.path.exists(self.model_path):
            print(f"    [analyzer] yamnet.tflite not found at {self.model_path}; "
                  f"using scipy spectral fallback", file=sys.stderr)
            self.interpreter = None
            return
        try:
            import tflite_runtime.interpreter as tflite
            self.interpreter = tflite.Interpreter(model_path=self.model_path)
            self.interpreter.allocate_tensors()
            self.input_details = self.interpreter.get_input_details()
            self.output_details = self.interpreter.get_output_details()
        except Exception as e:
            print(f"    [analyzer] tflite_runtime unavailable ({e}); using scipy spectral fallback",
                  file=sys.stderr)
            self.interpreter = None

        if os.path.exists(self.labels_path):
            with open(self.labels_path, newline="") as f:
                reader = csv.reader(f)
                header = next(reader, None)
                for row in reader:
                    if row:
                        self.labels.append(row[-1].strip().lower())

    def classify(self, audio):
        """Return dict of label->probability for the given audio clip."""
        if self.interpreter is not None:
            return self._classify_tflite(audio)
        return self._classify_spectral(audio)

    def _classify_tflite(self, audio):
        # YAMNet expects 15600 samples (0.975s @16k) mono float32 in [-1, 1]
        target = 15600
        if len(audio) < target:
            audio = np.pad(audio, (0, target - len(audio)))
        else:
            audio = audio[:target]
        x = audio.reshape(1, -1).astype(np.float32)
        try:
            self.interpreter.set_tensor(self.input_details[0]["index"], x)
            self.interpreter.invoke()
            scores = self.interpreter.get_tensor(self.output_details[0]["index"]).reshape(-1)
            total = np.sum(scores) + 1e-12
            scores = scores / total
            result = {}
            for i, s in enumerate(scores):
                label = self.labels[i] if i < len(self.labels) else f"class_{i}"
                result[label] = float(s)
            return result
        except Exception as e:
            print(f"    [analyzer] TFLite inference failed ({e}); spectral fallback",
                  file=sys.stderr)
            return self._classify_spectral(audio)

    def _classify_spectral(self, audio):
        """Heuristic spectral classification: singing/music vs speech."""
        from scipy import signal
        if len(audio) < 512:
            return {"speech": 1.0}
        f, Pxx = signal.welch(audio, fs=SAMPLE_RATE, nperseg=min(1024, len(audio)))
        total = np.sum(Pxx) + 1e-12
        # Energy in voiced/music bands
        low = np.sum(Pxx[(f >= 80) & (f < 300)]) / total
        mid = np.sum(Pxx[(f >= 300) & (f < 1500)]) / total
        high = np.sum(Pxx[(f >= 1500) & (f < 4000)]) / total
        # Spectral flatness (tonal vs noise): music/singing more tonal
        spec_flat = float(np.exp(np.mean(np.log(Pxx + 1e-12))) / (np.mean(Pxx) + 1e-12))
        # Zero-crossing-ish proxy via harmonic ratio
        # Speech: strong low+mid, lower flatness. Music: broader + flatter/tonal.
        speech_score = mid * 0.6 + low * 0.3
        music_score = high * 0.4 + spec_flat * 0.6
        s = speech_score + music_score + 1e-12
        return {
            "speech": float(speech_score / s),
            "music": float(music_score / s),
            "singing": float(music_score * 0.8 / s),
            "humming": float(music_score * 0.5 / s),
        }

    def singing_prob(self, probs):
        p = 0.0
        for k, v in probs.items():
            kl = k.lower()
            if any(c in kl for c in self.SINGING_CLUES):
                p = max(p, v)
        return p

    def speech_prob(self, probs):
        p = 0.0
        for k, v in probs.items():
            kl = k.lower()
            if any(c in kl for c in self.SPEECH_CLUES):
                p = max(p, v)
        if p == 0.0 and "speech" in probs:
            p = probs["speech"]
        return p


# --------------------------------------------------------------------------- #
# Main analysis
# --------------------------------------------------------------------------- #
def analyze(video_path, out_json, silence_thresh=0.5, singing_thresh=0.5,
            min_speech_s=0.25, min_silence_s=0.15, padding_s=PADDING_S,
            motovlog=False):
    silero_model = os.path.join(MODELS_DIR, "silero_vad.onnx")
    yamnet_model = os.path.join(MODELS_DIR, "yamnet.tflite")
    yamnet_labels = os.path.join(MODELS_DIR, "yamnet_class_map.csv")

    print(f"[analyzer] input: {video_path}")
    if motovlog:
        print("[analyzer] MOTOVLOG mode: adaptive noise floor + SNR threshold")
        # Adjust defaults for motovlogging: longer silence gaps, higher speech threshold
        if min_silence_s == 0.15:  # only if user didn't override
            min_silence_s = 0.40   # longer gaps between speech in motovlogs
        if min_speech_s == 0.25:
            min_speech_s = 0.50    # require longer speech segments
    tmpdir = tempfile.mkdtemp(prefix="smartcut_")
    wav_path = os.path.join(tmpdir, "audio.wav")
    extract_audio(video_path, wav_path)
    audio, sr = load_wav(wav_path)
    duration = len(audio) / sr
    print(f"[analyzer] extracted audio: {duration:.2f}s @ {sr}Hz mono")

    vad = SileroVAD(silero_model) if os.path.exists(silero_model) else SileroVAD(None)
    classifier = AudioClassifier(yamnet_model, yamnet_labels)

    print("[analyzer] running Silero VAD ...")
    probs = vad.speech_probs(audio, silence_thresh=silence_thresh, motovlog=motovlog)
    raw_segments = vad_segments(probs, silence_thresh, min_speech_s, min_silence_s)
    print(f"[analyzer] raw vocal segments: {len(raw_segments)}")

    kept = []
    removed = []
    for seg in raw_segments:
        s = max(0.0, seg[0])
        e = min(duration, seg[1])
        if e - s < 0.1:
            continue
        s_i = int(s * sr)
        e_i = int(e * sr)
        clip = audio[s_i:e_i]
        if len(clip) == 0:
            continue
        cls = classifier.classify(clip)
        sp = classifier.speech_prob(cls)
        sing = classifier.singing_prob(cls)
        decision = "keep" if sp >= sing and sing <= singing_thresh else "remove"
        entry = {"start": round(s, 3), "end": round(e, 3),
                 "speech": round(sp, 3), "singing": round(sing, 3),
                 "decision": decision, "details": {k: round(v, 3) for k, v in
                                                   sorted(cls.items(), key=lambda x: -x[1])[:5]}}
        if decision == "keep":
            kept.append(entry)
        else:
            removed.append(entry)

    # Merge adjacent kept segments with padding buffer
    merged = []
    for entry in kept:
        if merged and entry["start"] - merged[-1]["end"] <= padding_s:
            merged[-1]["end"] = entry["end"]
            merged[-1]["speech"] = max(merged[-1]["speech"], entry["speech"])
            merged[-1]["details"] = entry["details"]
        else:
            merged.append(dict(entry))

    # Apply padding and clamp
    for seg in merged:
        seg["start"] = max(0.0, round(seg["start"] - padding_s, 3))
        seg["end"] = min(duration, round(seg["end"] + padding_s, 3))

    # Re-merge after padding
    final = []
    for seg in merged:
        if final and seg["start"] - final[-1]["end"] <= 0.01:
            final[-1]["end"] = seg["end"]
        else:
            final.append(dict(seg))

    timeline = {
        "source": video_path,
        "duration": round(duration, 3),
        "sample_rate": SAMPLE_RATE,
        "silence_thresh": silence_thresh,
        "singing_thresh": singing_thresh,
        "padding_s": padding_s,
        "kept_segments": final,
        "removed_segments": removed,
    }
    with open(out_json, "w") as f:
        json.dump(timeline, f, indent=2)

    kept_dur = sum(s["end"] - s["start"] for s in final)
    print(f"[analyzer] kept {len(final)} speech segment(s) = {kept_dur:.2f}s / "
          f"{duration:.2f}s; removed {len(removed)}")
    print(f"[analyzer] timeline written: {out_json}")
    return timeline


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Smart Cut audio analyzer")
    ap.add_argument("input", help="input video file")
    ap.add_argument("--out", default="timeline.json", help="output JSON timeline")
    ap.add_argument("--silence-thresh", type=float, default=0.5,
                    help="Silero VAD speech threshold (0-1)")
    ap.add_argument("--singing-thresh", type=float, default=0.5,
                    help="max singing/music probability to keep a segment")
    ap.add_argument("--min-speech-s", type=float, default=0.25)
    ap.add_argument("--min-silence-s", type=float, default=0.15)
    ap.add_argument("--motovlog", action="store_true",
                    help="Motovlogging mode: adaptive noise floor, longer silence gaps, SNR-based threshold")
    args = ap.parse_args()
    analyze(args.input, args.out, args.silence_thresh, args.singing_thresh,
            args.min_speech_s, args.min_silence_s, motovlog=args.motovlog)
