#!/usr/bin/env python3
"""thumb_design.py — bring a Magnific design's thumbnail export into a project.

Since 2026-11-28 a thumbnail's text overlay is an EDITABLE Magnific design (thumbnail-playbook
§2e): one design per video, page 1 = thumb_a (live), page 2 = thumb_b (promo). Dave can open it
in the browser, retype the headline or move it, and the next export replaces the PNG. The
Magnific MCP calls (designs_create / designs_add_blocks / designs_export) are Claude's tool
calls; this helper owns the two shell-side mechanics:

  fetch <export_url> <project_dir> --variant a|b --design ID --web-url URL --page N
        Download one exported page (designs_export png, scale 2) to
        <project>/package/thumbnails/thumb_<variant>.png, refuse anything that isn't a
        2560x1440 PNG (scale 1 exports are half-size and soft on YouTube), keep the replaced
        file as thumb_<variant>.prev.png, and record the design in
        <project>/package/thumbnails/design.json.

  show  <project_dir>
        Print the project's design link and which page is which, so a later session (or
        Dave) can find the editable source.

Stdlib only for the download; Pillow (in ~/myenv) for the size check.
"""
import argparse
import json
import shutil
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SIZE = (2560, 1440)          # 1280x720 exported at scale 2, the same as html2png's 2x cards


def _thumbs(project):
    return Path(project) / "package" / "thumbnails"


def _record(project, variant, args):
    path = _thumbs(project) / "design.json"
    rec = json.loads(path.read_text()) if path.exists() else {}
    if rec.get("design") and rec["design"] != args.design:
        print(f"note: design.json named design {rec['design']}; now {args.design}")
    rec.update({"design": args.design, "web_url": args.web_url})
    rec.setdefault("pages", {})[variant] = {
        "page": args.page,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(rec, indent=2) + "\n")


def cmd_fetch(args):
    from PIL import Image
    thumbs = _thumbs(args.project)
    if not thumbs.is_dir():
        print(f"no {thumbs}; is this a project dir?")
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        dl = Path(tmp) / "export.png"
        with urllib.request.urlopen(args.export_url, timeout=120) as r:
            dl.write_bytes(r.read())
        try:
            im = Image.open(dl)
            fmt, size = im.format, im.size
        except Exception as ex:          # noqa: BLE001
            print(f"refused: the download is not an image ({ex})")
            return 1
        if fmt != "PNG" or size != SIZE:
            print(f"refused: got {fmt} {size[0]}x{size[1]}, need PNG {SIZE[0]}x{SIZE[1]} "
                  f"(designs_export format png, scale 2)")
            return 1
        out = thumbs / f"thumb_{args.variant}.png"
        if out.exists():
            shutil.copy2(out, thumbs / f"thumb_{args.variant}.prev.png")
        shutil.copy2(dl, out)
    _record(args.project, args.variant, args)
    print(f"thumb_{args.variant}.png <- design page {args.page} ({SIZE[0]}x{SIZE[1]}); "
          f"edit: {args.web_url}")
    return 0


def cmd_show(args):
    path = _thumbs(args.project) / "design.json"
    if not path.exists():
        print("no design.json: this project's thumbnails were not built as a Magnific design")
        return 1
    rec = json.loads(path.read_text())
    print(f"design {rec.get('design')}  {rec.get('web_url')}")
    for v, p in sorted(rec.get("pages", {}).items()):
        print(f"  thumb_{v}: page {p.get('page')}, exported {p.get('exported_at')}")
    return 0


def main():
    p = argparse.ArgumentParser(description="Magnific thumbnail design helpers")
    sub = p.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch", help="download an exported page into package/thumbnails")
    f.add_argument("export_url")
    f.add_argument("project")
    f.add_argument("--variant", choices=["a", "b"], required=True)
    f.add_argument("--design", required=True, help="designIdentifier")
    f.add_argument("--web-url", required=True, dest="web_url", help="the design's webUrl")
    f.add_argument("--page", type=int, required=True)
    f.set_defaults(func=cmd_fetch)
    s = sub.add_parser("show", help="print the project's design link")
    s.add_argument("project")
    s.set_defaults(func=cmd_show)
    args = p.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
