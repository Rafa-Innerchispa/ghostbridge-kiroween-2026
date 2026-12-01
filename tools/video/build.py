"""Assemble the submission MP4 from the frames captured by tools/video/capture.mjs.

Narration: the offline Windows voice (System.Speech, Microsoft Zira, en-US). No cloud TTS, no music, no third-party footage.
Encoder: the ffmpeg binary shipped by the imageio-ffmpeg wheel (pip install --user imageio-ffmpeg).
Outputs (artifacts/video/, git-ignored): ghostbridge-kiroween-2026.mp4, ghostbridge-kiroween-2026.en.srt, build.json.
Authored by Kiro (Kiroween 2026). Run: python tools/video/build.py
"""
import json
import subprocess
import sys
import wave
from pathlib import Path

import imageio_ffmpeg

ROOT = Path(__file__).resolve().parents[2]
V = ROOT / "artifacts" / "video"
F = V / "frames"
W = V / "work"
W.mkdir(parents=True, exist_ok=True)
FF = imageio_ffmpeg.get_ffmpeg_exe()
FPS = 30
LIMIT = 178.0  # seconds; Devpost allows < 180

SCENES = [
    (["s1-hero"], "Old buildings speak in alarms: a door relay, a card reader, a camera. Each one talks alone, and at night an operator has to guess which signals belong together."),
    (["s2-case-a"], "GhostBridge brings those legacy signals together. Every event is normalized, sealed in a SHA-256 chain, and turned into one incident you can read. This runs locally in the browser, on synthetic data."),
    (["s2-case-a", "s3-case-b"], "The rule is simple and explainable: a rejected badge, then a door held open for two minutes, within five minutes. At 299 and 120 seconds, that is one case. One second later, 301 and 119, no case, and GhostBridge says exactly which condition failed, and by how much."),
    (["s4-beat-1", "s4-beat-3", "s4-beat-5"], "Replay the incident beat by beat. Every moment comes from the ledger, and times that are computed say so, instead of pretending to be recorded."),
    (["s5-tamper", "s5-restored"], "Now try to change the past. Edit one field in a copy of the ledger, and the chain breaks at that exact row. The original stays verified."),
    (["s6-seal", "s6-terminal"], "And don't trust our code either. Seal the ledger, export the evidence, and verify it with a short standard-library Python script that has no GhostBridge code in it. Change one field and it fails at the row you touched."),
    (["s7-terminal"], "We also ran the same engine on real Home Assistant history from our own lab. Names and dates are sanitized, and this is an export, not a live feed. Same hash chain, same verifier. A door contact that sat open for ten hours with a dead battery is reported as a sensor fault, not an intrusion."),
    (["s8-spec", "s8-steering", "s8-mcp"], "GhostBridge was built with Kiro. Specs and steering set the rules, and hooks guard every shell command. Custom agents built and audited the views. Our own MCP server lets Kiro ask the real engine why 301 and 119 do not form a case, and it answers with the exact failed conditions."),
    (["s9-end"], "From disconnected alarms to one explained incident, with evidence anyone can verify. GhostBridge: old signals, new instincts."),
]


def run(args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        sys.exit(f"command failed: {args[:4]}...\n{r.stderr[-1500:]}")
    return r


def speak(text, out, rate):
    ps = (
        "Add-Type -AssemblyName System.Speech;"
        "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer;"
        "$s.SelectVoice('Microsoft Zira Desktop');"
        f"$s.Rate={rate};"
        f"$s.SetOutputToWaveFile('{out}');"
        f"$s.Speak([IO.File]::ReadAllText('{out}.txt'));$s.Dispose()"
    )
    Path(str(out) + ".txt").write_text(text, encoding="utf-8")
    run(["powershell", "-NoProfile", "-Command", ps])
    with wave.open(str(out)) as w:
        return w.getnframes() / w.getframerate()


def ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def main():
    for name in {n for imgs, _ in SCENES for n in imgs}:
        if not (F / f"{name}.png").exists():
            sys.exit(f"missing frame {name}.png: run node tools/video/capture.mjs first")
    rate, lead, tail = 0, 0.5, 0.9
    for attempt in range(3):
        lens = [speak(text, W / f"n{i}.wav", rate) for i, (_, text) in enumerate(SCENES)]
        total = sum(l + lead + tail for l in lens)
        if total <= LIMIT:
            break
        rate += 1
    else:
        sys.exit(f"narration too long: {total:.1f} s")

    parts, srt, t = [], [], 0.0
    for i, ((imgs, text), l) in enumerate(zip(SCENES, lens)):
        dur = round(l + lead + tail, 2)
        per = dur / len(imgs)
        inputs, chains = [], []
        for j, name in enumerate(imgs):
            frames = int(round(per * FPS))
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", f"{per:.3f}", "-i", str(F / f"{name}.png")]
            chains.append(
                f"[{j}:v]scale=2016:1134,zoompan=z='min(1+0.00025*on,1.05)':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'"
                f":d=1:s=1920x1080:fps={FPS},trim=end_frame={frames},setpts=PTS-STARTPTS,"
                f"fade=t=in:st=0:d=0.25,fade=t=out:st={max(per - 0.25, 0):.3f}:d=0.25,format=yuv420p[v{j}]"
            )
        concat = "".join(f"[v{j}]" for j in range(len(imgs))) + f"concat=n={len(imgs)}:v=1:a=0[v]"
        a = len(imgs)
        audio = f"[{a}:a]adelay={int(lead * 1000)}:all=1,apad,atrim=0:{dur},aresample=48000[a]"
        out = W / f"scene{i}.mp4"
        run([FF, "-y", "-loglevel", "error", *inputs, "-i", str(W / f"n{i}.wav"),
             "-filter_complex", ";".join(chains + [concat, audio]), "-map", "[v]", "-map", "[a]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-r", str(FPS), "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-b:a", "160k", "-t", f"{dur}", str(out)])
        parts.append(out)
        srt.append(f"{i + 1}\n{ts(t + lead)} --> {ts(t + lead + l)}\n{text}\n")
        t += dur

    lst = W / "list.txt"
    lst.write_text("".join(f"file '{p.as_posix()}'\n" for p in parts), encoding="utf-8")
    mp4 = V / "ghostbridge-kiroween-2026.mp4"
    run([FF, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(mp4)])
    (V / "ghostbridge-kiroween-2026.en.srt").write_text("\n".join(srt), encoding="utf-8")
    probe = subprocess.run([FF, "-i", str(mp4)], capture_output=True, text=True).stderr
    dur_line = next((l.strip() for l in probe.splitlines() if "Duration" in l), "")
    info = {"mp4": str(mp4.relative_to(ROOT)), "seconds": round(t, 2), "tts_rate": rate, "ffmpeg": dur_line,
            "bytes": mp4.stat().st_size, "scenes": [round(l + lead + tail, 2) for l in lens]}
    (V / "build.json").write_text(json.dumps(info, indent=2), encoding="utf-8")
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
