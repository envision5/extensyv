"""Cut the take into the voice-over's timeline.

    python video/build.py video/raw/dry1 video/dry1.mp4 [--fps 30] [--sheet video/dry1-sheet.png]

The take script logged every action with a wall-clock time, and the screencast logged every frame with the time it
was swapped. A shot is [its first action, + the seconds the voice-over gives it]; a cut inside a shot removes a wait
(the clerk reading the record) so the answer follows the question without the pause. Every frame is held until the
next one, so the output is exact: 94.0 seconds at a constant frame rate, each shot starting on its word.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

# shot -> (seconds the voice-over gives it, optional cut: (event, event + offset))
SHOTS = [
    ("s1", 11.13, None), ("s2", 12.66, None), ("s3", 19.95, ("clerk cut", ("clerk answer", 0.3))),
    ("s4", 9.59, None), ("s5", 4.99, None), ("s6", 3.07, None), ("s7", 7.67, None), ("s8", 2.69, None), ("s9", 6.14, None),
    ("s10a", 1.91, None), ("s10b", 4.61, None), ("s10c", 9.59, None),
]
LABELS = {
    "s1": "A dedicated agent that reflects you: position, preferences, documents, boundaries, mandate",
    "s2": "It deliberates on your behalf: the room, deep analysis",
    "s3": "The card: what's required, the recommended option, alternatives, object, new perspective, take over, the clerk",
    "s4": "Follow-up actions, evaluations, tests: poll, course; the lifecycle",
    "s5": "Agents never operate outside the mandate: priorities, red lines",
    "s6": "Notified only when you're truly needed",
    "s7": "Full access to the conversation; the ledger, verified",
    "s8": "Upload your files for deep contextual reference",
    "s9": "Watch your agent represent you; time returned",
    "s10a": "Extensive operates where work happens",
    "s10b": "It doesn't replace your lunch date or birthday party",
    "s10c": "The power of Kiro. Get more done. Cancel that meeting.",
}


def mmss(t: float) -> str:
    t += 50  # the segment starts at 0:50 of the voice-over
    return f"{int(t // 60)}:{t % 60:05.2f}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("take")
    ap.add_argument("out")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--sheet")
    ap.add_argument("--crf", type=int, default=16)
    a = ap.parse_args()
    frames = [json.loads(l) for l in open(os.path.join(a.take, "frames.jsonl"), encoding="utf-8")]
    marks: dict[str, float] = {}
    for l in open(os.path.join(a.take, "events.jsonl"), encoding="utf-8"):
        e = json.loads(l)
        marks.setdefault(e["name"], e["t"])
        if e["name"] == "error":
            sys.exit(f"the take ended on an error: {e['message']}")
    ts = [f["t"] for f in frames]
    last = ts[-1]

    import bisect

    plan: list[tuple[str, float, list[tuple[float, float]]]] = []
    out_t = 0.0
    for name, dur, cut in SHOTS:
        if name not in marks:
            sys.exit(f"shot {name} was not recorded")
        b = marks[name]
        ranges = [(b, b + dur)]
        if cut:
            c1 = marks[cut[0]]
            c2 = marks[cut[1][0]] + cut[1][1]
            ranges = [(b, c1), (c2, c2 + dur - (c1 - b))]
        plan.append((name, out_t, ranges))
        out_t += dur

    # the frame list: every frame shown from its own time until the next one, each shot exactly its length
    lines: list[str] = []
    shots_for_sheet = []
    for name, start, ranges in plan:
        picks: list[tuple[str, float, float]] = []  # file, t, hold_end
        for (s, e) in ranges:
            if bisect.bisect_right(ts, s) == 0:
                sys.exit('no frame on screen when a shot starts')
            i = bisect.bisect_right(ts, s) - 1  # the frame on screen when the shot starts
            j = bisect.bisect_left(ts, e)
            idx = list(range(max(i, 0), j))
            for k, fi in enumerate(idx):
                nxt = ts[idx[k + 1]] if k + 1 < len(idx) else e
                t0 = max(ts[fi], s)  # a frame already on screen when the shot starts holds from the start, not from before
                if min(nxt, e) - t0 > 0.0005:
                    picks.append((frames[fi]["f"], t0, min(nxt, e)))
        dur_sum = sum(h - t for _, t, h in picks)
        print(f"{name:5s} at {mmss(start)}  {dur_sum:5.2f}s  ({len(picks):4d} frames)  {LABELS[name]}")
        for f, t, h in picks:
            lines.append(f"file 'frames/{f}'\nduration {h - t:.6f}\n")
        lines.append(f"file 'frames/{picks[-1][0]}'\nduration 0.001\n")
        shots_for_sheet.append((name, start, picks))
    lst = os.path.abspath(os.path.join(a.take, "list.txt"))
    open(lst, "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"total {out_t:.2f}s, {len(lines) // 3} frame entries")

    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst,
           "-vf", f"fps={a.fps},format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", str(a.crf),
           "-profile:v", "high", "-level", "4.2", "-movflags", "+faststart", "-t", f"{out_t:.3f}", a.out]
    subprocess.run(cmd, check=True)
    print("wrote", a.out)

    if a.sheet:
        from PIL import Image, ImageDraw

        cols, tw, th = 4, 480, 270
        rows = len(shots_for_sheet)
        sheet = Image.new("RGB", (cols * (tw + 8) + 8, rows * (th + 30) + 8), (20, 20, 20))
        d = ImageDraw.Draw(sheet)
        for r, (name, start, picks) in enumerate(shots_for_sheet):
            n = len(picks)
            for c in range(cols):
                f, _, _ = picks[min(n - 1, int(n * (c + 0.6) / cols))]
                im = Image.open(os.path.join(a.take, "frames", f)).convert("RGB").resize((tw, th), Image.LANCZOS)
                x, y = 8 + c * (tw + 8), 8 + r * (th + 30)
                sheet.paste(im, (x, y))
                d.text((x + 4, y + th + 4), f"{name}  {mmss(start)}  frame {f}", fill=(230, 230, 230))
        sheet.save(a.sheet)
        print("sheet", a.sheet)


if __name__ == "__main__":
    main()
