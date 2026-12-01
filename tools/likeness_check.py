#!/usr/bin/env python3
"""Does a generated thumbnail base still look like Dave? (thumbnail-playbook §2d, 2026-12-01)

Scores the largest face in each image with SFace against two reference sets in dave_selfies/:
the dark mock-neck photos (dave_mockneck_*_clean.png, usually the generation references) and the
OLDER photos (every other dave_*_clean.png plus the "Dave Saunders Headshot" files), which were not
references. Passing the older set too shows the model recognizes Dave, not just a copied input.
Both must reach face_light.MATCH (0.363). Also prints face luma (floor 100, see face_light.py).

Usage: python3 tools/likeness_check.py <image> [<image> ...]     exit 1 if any image fails
"""
import glob
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import face_light as fl  # noqa: E402

SELF = Path(__file__).resolve().parents[1] / "dave_selfies"


def _feats(paths):
    out = []
    for p in paths:
        img = cv2.imread(p)
        faces = fl._yunet(img) if img is not None else []
        if len(faces):
            big = max(faces, key=lambda f: f[2] * f[3])
            out.append(fl._rec.feature(fl._rec.alignCrop(img, big)))
    return out


def main(paths):
    if not fl._load():
        print("face models missing in library/models/face/ -- cannot score likeness")
        return 2
    new_ref = _feats(sorted(glob.glob(str(SELF / "dave_mockneck_*_clean.png"))))
    old_ref = _feats([p for p in sorted(glob.glob(str(SELF / "dave_*_clean.png"))) if "mockneck" not in p]
                     + sorted(glob.glob(str(SELF / "Dave Saunders Headshot*"))))
    print(f"refs: {len(new_ref)} mock-neck, {len(old_ref)} older; same-person threshold {fl.MATCH}")
    bad = 0
    for p in paths:
        img = cv2.imread(p)
        faces = fl._yunet(img) if img is not None else []
        if not len(faces):
            print(f"NO FACE  {p}")
            bad += 1
            continue
        best = max(faces, key=lambda f: f[2] * f[3])
        ft = fl._rec.feature(fl._rec.alignCrop(img, best))
        sn = max(fl._rec.match(ft, r, cv2.FaceRecognizerSF_FR_COSINE) for r in new_ref)
        so = max(fl._rec.match(ft, r, cv2.FaceRecognizerSF_FR_COSINE) for r in old_ref)
        x, y, w, h = [int(v) for v in best[:4]]
        luma = float(np.mean(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)[max(0, y):y + h, max(0, x):x + w]))
        ok = min(sn, so) >= fl.MATCH
        bad += not ok
        print(f"{'OK   ' if ok else 'CHECK'}  vs-mockneck {sn:.3f}  vs-older {so:.3f}  face-luma {luma:5.1f}  {p}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
