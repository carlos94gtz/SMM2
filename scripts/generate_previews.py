"""Render only published Expert courses; unavailable images never block rankings."""
import argparse
import datetime as dt
import json
import re
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path

from PIL import Image, ImageOps

ROOT = Path(__file__).resolve().parents[1]


def valid_image(path):
    try:
        with Image.open(path) as image:
            image.verify()
        return True
    except (OSError, ValueError):
        return False


def generate(root, renderer, delay=5):
    data_path = root / "data.js"
    payload = json.loads(data_path.read_text(encoding="utf-8").split("=", 1)[1].rsplit(";", 1)[0])
    courses = {}
    for board in ("topLiked", "topLongest"):
        for course in payload.get(board, []):
            code = str(course.get("courseId", ""))
            if course.get("difficulty") == "Expert" and re.fullmatch(r"[0-9BCDFGHJKLMNPQRSTVWXY]{9}", code):
                courses[code] = course
    if len(courses) > 30:
        raise ValueError("Refusing to render more than the two published rankings")
    output = root / "previews"
    output.mkdir(exist_ok=True)
    available = set()
    next_request = 0
    for code in courses:
        thumb, full = output / f"{code}.jpg", output / f"{code}-map.jpg"
        if valid_image(thumb) and valid_image(full):
            available.add(code)
            print(f"Cached preview: {code}", flush=True)
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp = Path(tmp)
                for attempt in range(2):
                    time.sleep(max(0, next_request - time.monotonic()))
                    next_request = time.monotonic() + delay
                    try:
                        request = urllib.request.Request(
                            f"https://mm2.1337.party/mm2/level_data/{code}?format=zlib",
                            headers={"User-Agent": "smm2-dashboard-preview/1.0"})
                        with urllib.request.urlopen(request, timeout=25) as response:
                            content = response.read(2_000_001)
                        if not 2 < len(content) <= 2_000_000:
                            raise ValueError("Invalid course file size")
                        break
                    except Exception:
                        if attempt:
                            raise
                        time.sleep(60)
                source, rendered = tmp / "course.bcd", tmp / "map.png"
                source.write_bytes(content)
                result = subprocess.run([str(renderer / "bin" / "toost.exe"), "--path", str(source),
                    "--overworld", str(rendered), "--scale", "1", "--removeGrid"],
                    cwd=renderer, capture_output=True, timeout=40, check=True)
                if not valid_image(rendered):
                    raise ValueError("Renderer did not produce a valid image")
                with Image.open(rendered) as image:
                    image = image.convert("RGB")
                    width, height = image.size
                    # The beginning of a horizontal course is at the bottom left.
                    crop = image.crop((0, max(0, height - 432), min(width, 768), height))
                    ImageOps.pad(crop, (480, 270), color="black").save(thumb, quality=85)
                    image.thumbnail((2400, 1200))
                    image.save(full, quality=85)
                available.add(code)
                print(f"Generated preview: {code}", flush=True)
        except Exception as error:
            print(f"Preview unavailable for {code}: {type(error).__name__}: {error}", flush=True)
    if not available:
        print("No previews available; keeping published rankings unchanged", flush=True)
        return 0
    changed = False
    for key in ("topLiked", "topLongest", "topLikedByDifficulty", "topLongestByDifficulty"):
        groups = payload.get(key, [])
        lists = groups.values() if isinstance(groups, dict) else [groups]
        for group in lists:
            for course in group:
                code = course.get("courseId")
                if code in available and not course.get("thumbnail"):
                    course["thumbnail"] = f"./previews/{code}.jpg"
                    course["entireThumbnail"] = f"./previews/{code}-map.jpg"
                    course["previewGenerated"] = True
                    changed = True
    if changed:
        payload["assetVersion"] = "previews-" + dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S")
        import update_dashboard
        update_dashboard.INDEX_HTML = root / "index.html"
        update_dashboard.update_index(payload)
        data_path.write_text("window.SMM2_DASHBOARD_DATA = " + json.dumps(payload, ensure_ascii=False, indent=2) + ";\n", encoding="utf-8")
    print(f"Previews ready: {len(available)}/{len(courses)}", flush=True)
    return len(available)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--renderer", type=Path, required=True)
    args = parser.parse_args()
    generate(ROOT, args.renderer.resolve())
