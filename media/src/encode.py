"""Собирает беззвучный H.264 по timing.json из frames.mjs. ffmpeg и ffprobe должны быть в PATH."""
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
work = Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / ".cache/pitch-frames").resolve()
duration = json.loads((work / "timing.json").read_text())
assert sum(duration) == 160
fps = 30
names = []
for i, seconds in enumerate(duration):
    image = work / f"{i:02}.png"
    frames = seconds * fps
    dest = work / f"part-{i:02}.mp4"
    inputs = ["-i", str(image)]
    motion = (f"[0:v]scale=2304:1296,zoompan=z='1+0.015*on/{frames}':"
              f"x='iw*.58*(1-1/zoom)':y='ih*.48*(1-1/zoom)':d={frames}:s=1920x1080:fps={fps},"
              "format=yuv420p")
    if i:
        inputs += ["-framerate", str(fps), "-loop", "1", "-i", str(work / f"{i-1:02}.png")]
        # Переход занимает 9 кадров. Неподвижный конец предыдущего плана остаётся под проявляющимся изображением.
        motion += (",split=2[head][rest];[head]trim=end_frame=9,format=yuv444p[h];"
                   "[1:v]trim=end_frame=9,scale=1950:1098,crop=1920:1080:17:8,format=yuv444p[old];"
                   "[old][h]blend=all_expr='A*(1-N/9)+B*N/9',format=yuv420p[a];"
                   "[rest]trim=start_frame=9,setpts=PTS-STARTPTS[b];[a][b]concat=n=2:v=1:a=0[v]")
    else:
        motion += "[v]"
    subprocess.run(["ffmpeg","-v","error","-y",*inputs,"-filter_complex_threads","3",
                    "-filter_complex",motion,"-map","[v]","-frames:v",str(frames),"-an",
                    "-c:v","libx264","-threads","4","-preset","veryfast","-crf","20",
                    "-pix_fmt","yuv420p","-r",str(fps),str(dest)],check=True)
    names.append(f"file '{dest.name}'")
    print(f"Готов план {i+1}/{len(duration)}", flush=True)
(work / "parts.txt").write_text("\n".join(names)+"\n")
out=ROOT / "media/promo.mp4"
subprocess.run(["ffmpeg","-v","error","-y","-f","concat","-safe","0","-i",str(work / "parts.txt"),
                "-c","copy","-movflags","+faststart",str(out)],check=True)
info=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_format","-of","json",str(out)]))
stream,=info["streams"]
assert (stream["codec_name"],stream["width"],stream["height"],stream["r_frame_rate"])==("h264",1920,1080,"30/1")
assert abs(float(info["format"]["duration"])-160)<.1 and out.stat().st_size < 95_000_000
