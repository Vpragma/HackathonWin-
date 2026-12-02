"""Извлечь по кадру из каждого плана готового MP4 для визуальной проверки."""
from pathlib import Path
import io
import json
import subprocess
import sys
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[2]
work = Path(sys.argv[1]) if len(sys.argv)>1 else root / ".cache/pitch-frames"
target = root / "media/src/review"
target.mkdir(exist_ok=True)
clock=0
for n,seconds in enumerate(json.loads((work / "timing.json").read_text())):
    if n % 6 == 0:
        sheet = Image.new("RGB",(1300,1185),"#d0dbd6")
        pen = ImageDraw.Draw(sheet)
    t = clock + seconds/2
    data = subprocess.check_output(["ffmpeg","-v","error","-ss",str(t),"-i",str(root/"media/promo.mp4"),
                                    "-frames:v","1","-vf","scale=640:360","-f","image2pipe","-vcodec","png","-"])
    x=(n%2)*650+5
    y=(n%6//2)*395+5
    sheet.paste(Image.open(io.BytesIO(data)),(x,y))
    pen.text((x+1,y+365),f"{int(t)//60}:{int(t)%60:02}",fill="#163f36")
    if n%6==5:
        sheet.save(target/f"frames-{n//6+1}.jpg",quality=89)
    clock+=seconds
