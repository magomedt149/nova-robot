#!/usr/bin/env python3
"""NOVA free-first local video toolkit. No paid APIs, downloads or installs."""
import argparse
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

def run(args):
    return subprocess.run(args, check=True)

def binary(name):
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f"Missing executable: {name}")
    return found

def doctor():
    tools = {name: shutil.which(name) for name in
             ("ffmpeg", "ffprobe", "node", "npm", "git", "hyperframes", "yt-dlp", "nvidia-smi")}
    modules = {name: importlib.util.find_spec(name) is not None for name in ("whisper", "yt_dlp", "torch")}
    return {"executables": tools, "python_modules": modules,
            "ffmpeg_available": bool(tools["ffmpeg"] and tools["ffprobe"]),
            "note": "Presence is not a successful engine self-test. No packages installed automatically.",
            "paid_api_calls": 0}

def verify(path):
    raw = subprocess.check_output([binary("ffprobe"), "-v", "error",
        "-show_entries", "format=duration:stream=codec_name,width,height,r_frame_rate,pix_fmt",
        "-of", "json", str(path)], text=True)
    result = json.loads(raw)
    video = next((s for s in result.get("streams", []) if s.get("codec_name") == "h264"), None)
    if not video or video.get("pix_fmt") != "yuv420p" or float(result["format"]["duration"]) <= 0:
        raise RuntimeError("Output did not pass H.264/yuv420p duration verification")
    run([binary("ffmpeg"), "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"])
    return result

def output_path(value):
    path = Path(value).expanduser().resolve()
    if path.suffix.lower() != ".mp4":
        raise ValueError("Output must be .mp4")
    if path.exists():
        raise FileExistsError(f"Refusing to overwrite {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path

def encode(args, out):
    run([binary("ffmpeg"), "-nostdin", "-hide_banner", "-loglevel", "error", "-n",
         *args, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-movflags", "+faststart", str(out)])
    return verify(out)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="mode", required=True)
    subs.add_parser("doctor")
    preview = subs.add_parser("preview", help="Actual five-second FFmpeg diagnostic test pattern")
    preview.add_argument("--out", required=True)
    short = subs.add_parser("short", help="User-selected segment, padded vertical MP4; no AI scoring")
    short.add_argument("input")
    short.add_argument("--start", type=float, default=0)
    short.add_argument("--duration", type=float, default=30)
    short.add_argument("--out", required=True)
    transcribe = subs.add_parser("transcribe", help="Whisper with existing local checkpoint; no download")
    transcribe.add_argument("input")
    transcribe.add_argument("--model", required=True)
    transcribe.add_argument("--out-dir", required=True)
    transcribe.add_argument("--language")
    args = parser.parse_args()
    if args.mode == "doctor":
        result = doctor()
    elif args.mode == "preview":
        out = output_path(args.out)
        result = encode(["-f", "lavfi", "-i", "testsrc2=size=360x640:rate=30:duration=5",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "5"], out)
        if abs(float(result["format"]["duration"]) - 5) > 0.05:
            raise RuntimeError("Preview duration mismatch")
        result.update({"output": str(out), "kind": "diagnostic_test_pattern", "paid_api_calls": 0})
    elif args.mode == "short":
        source = Path(args.input).expanduser().resolve(strict=True)
        if not source.is_file() or not 0 <= args.start or not 0 < args.duration <= 600:
            raise ValueError("Require a local source file, start >= 0, and duration 0–600 seconds")
        out = output_path(args.out)
        result = encode(["-ss", str(args.start), "-i", str(source), "-t", str(args.duration),
            "-map", "0:v:0", "-map", "0:a:0?", "-vf",
            "scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=1080:1920:(ow-iw)/2:(oh-ih)/2",
            "-r", "30"], out)
        result.update({"output": str(out), "kind": "manual_segment", "paid_api_calls": 0})
    else:
        source = Path(args.input).expanduser().resolve(strict=True)
        model = Path(args.model).expanduser().resolve(strict=True)
        if not source.is_file() or not model.is_file():
            raise ValueError("Input and trusted local Whisper checkpoint must be files")
        if importlib.util.find_spec("whisper") is None:
            raise RuntimeError("Install reviewed openai-whisper in a compatible isolated environment first")
        out_dir = Path(args.out_dir).expanduser().resolve()
        out_dir.mkdir(parents=True, exist_ok=True)
        expected = out_dir / (source.stem + ".srt")
        if expected.exists():
            raise FileExistsError(f"Refusing to overwrite {expected}")
        command = [sys.executable, "-m", "whisper", str(source), "--model", str(model),
                   "--output_dir", str(out_dir), "--output_format", "srt", "--task", "transcribe"]
        if args.language:
            command += ["--language", args.language]
        run(command)
        if not expected.is_file() or not expected.stat().st_size:
            raise RuntimeError("No nonempty SRT generated")
        result = {"output": str(expected), "kind": "whisper_transcription", "paid_api_calls": 0}
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        print(f"NOVA toolkit: {error}", file=sys.stderr)
        sys.exit(1)
