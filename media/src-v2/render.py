"""Сборка promo-v2.mp4: по сцене — фон, живой экран (кадры съёмки) или снимок пульта, рамка, текст с появлением;
между несмежными сценами — растворение из последнего кадра предыдущей. Одинаковые настройки, склейка без перекодирования.

Запуск: python render.py [номера сцен через запятую] — без аргумента собирает всё.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

V = Path(__file__).resolve().parent
ROOT = V.parents[1]
L = V / "layers"
FILM = V / "film"
PARTS = V / "parts"
PARTS.mkdir(exist_ok=True)
ADMIN = ROOT / ".cache/wt-night/work/screens/admin"
FPS = 30
ENC = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "17", "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", "60",
       "-threads", "2", "-an"]

scenes = json.loads((L / "scenes.json").read_text())
film = json.loads((FILM / "film.json").read_text())


def window(key):
    s = film["scenes"][key]
    return s["src"], s["t0"], s["dur"]


def concat_list(src, t0, dur, path):
    frames = film["frames"][src]
    t1 = t0 + dur
    first = None
    picked = []
    for f in frames:
        if f["t"] <= t0:
            first = f
        elif f["t"] < t1:
            picked.append(f)
    seq = ([first] if first else []) + picked
    if not first:  # первый кадр позже начала окна — держим его с начала
        seq[0] = dict(seq[0], t=t0)
    lines = ["ffconcat version 1.0"]
    for k, f in enumerate(seq):
        start = max(f["t"], t0)
        stop = seq[k + 1]["t"] if k + 1 < len(seq) else t1
        lines += [f"file '{FILM / f['file']}'", f"duration {max(stop - start, 0.001):.4f}"]
    lines.append(f"file '{FILM / seq[-1]['file']}'")
    path.write_text("\n".join(lines) + "\n")


def contiguous(a, b):
    """Сцена b продолжает экран сцены a без разрыва — растворение не нужно."""
    if a["kind"] != "phone" or b["kind"] != "phone":
        return False
    sa, ta, da = window(a["key"])
    sb, tb, _ = window(b["key"])
    return sa == sb and abs((ta + da) - tb) < 0.08


def render(i):
    sc = scenes[i]
    n = f"{i:02}"
    dur = sc["dur"]
    frames = dur * FPS
    inputs = ["-loop", "1", "-framerate", str(FPS), "-t", str(dur), "-i", str(L / f"{n}-bg.png")]
    graph = []
    last = "[0:v]"
    k = 1
    scr = sc["screen"]
    if scr:
        if sc["kind"] == "phone" or sc["key"] == "operator":
            lst = PARTS / f"{n}.ffconcat"
            concat_list(*window(sc["key"]), lst)
            inputs += ["-f", "concat", "-safe", "0", "-i", str(lst)]
        else:
            inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(dur), "-i", str(ADMIN / f"{sc['key']}.png")]
        # экран: по ширине, обрезка снизу (снимки пульта чуть выше окна)
        graph.append(f"[{k}:v]fps={FPS},scale={scr['w']}:-2:flags=lanczos,crop={scr['w']}:{scr['h']}:0:0,setsar=1,"
                     f"trim=duration={dur},setpts=PTS-STARTPTS[s]")
        k += 1
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(dur), "-i",
                   str(L / ("mask-phone.png" if sc["kind"] == "phone" else "mask-wide.png"))]
        graph.append(f"[{k}:v]format=gray[m];[s]format=rgba[s0];[s0][m]alphamerge[s1]")
        graph.append(f"{last}[s1]overlay={scr['x']}:{scr['y']}:eof_action=repeat[a]")
        last = "[a]"
        k += 1
    if sc["over"]:
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(dur), "-i", str(L / f"{n}-over.png")]
        graph.append(f"{last}[{k}:v]overlay=0:0[b]")
        last = "[b]"
        k += 1
    if sc["key"] == "numbers":
        inputs += ["-framerate", str(FPS), "-i", str(L / "count-%02d.png")]
        graph.append(f"[{k}:v]format=rgba,setpts=PTS+0.45/TB[cnt]")
        graph.append(f"{last}[cnt]overlay=1130:290:eof_action=repeat[nb]")
        last = "[nb]"
        k += 1
    inputs += ["-loop", "1", "-framerate", str(FPS), "-t", str(dur), "-i", str(L / f"{n}-txt.png")]
    graph.append(f"[{k}:v]format=rgba,fade=t=in:st=0.05:d=0.55:alpha=1,fade=t=out:st={dur - 0.32}:d=0.32:alpha=1[t]")
    graph.append(f"{last}[t]overlay=x=0:y='28*pow(max(0\\,1-(t-0.05)/0.6)\\,3)':eval=frame[c]")
    last = "[c]"
    k += 1
    prev = PARTS / f"{i - 1:02}-last.png"
    if i > 0 and not contiguous(scenes[i - 1], sc) and prev.exists():
        inputs += ["-loop", "1", "-framerate", str(FPS), "-t", "0.5", "-i", str(prev)]
        graph.append(f"[{k}:v]format=rgba,fade=t=out:st=0:d=0.4:alpha=1[p]")
        graph.append(f"{last}[p]overlay=0:0:eof_action=pass[d]")
        last = "[d]"
    graph.append(f"{last}format=yuv420p[v]")
    tmp = PARTS / f"{n}.tmp.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(graph), "-map", "[v]",
                    "-frames:v", str(frames), *ENC, str(tmp)], check=True)
    os.replace(tmp, PARTS / f"{n}.mp4")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-sseof", "-0.2", "-i", str(PARTS / f"{n}.mp4"), "-update", "1",
                    "-frames:v", "99", str(PARTS / f"{n}-last.png")], check=True)
    print(f"сцена {i + 1}/{len(scenes)} {sc['key']}", flush=True)


todo = [int(x) for x in sys.argv[1].split(",")] if len(sys.argv) > 1 else range(len(scenes))
for i in todo:
    render(i)
if len(sys.argv) == 1:
    (PARTS / "list.txt").write_text("".join(f"file '{PARTS / f'{i:02}.mp4'}'\n" for i in range(len(scenes))))
    out = V / "promo-v2.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(PARTS / "list.txt"),
                    "-c", "copy", "-movflags", "+faststart", str(V / "promo-v2.tmp.mp4")], check=True)
    os.replace(V / "promo-v2.tmp.mp4", out)
    info = json.loads(subprocess.check_output(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(out)]))
    st, = info["streams"]
    print(st["codec_name"], st["width"], st["height"], st["r_frame_rate"], info["format"]["duration"], out.stat().st_size)
