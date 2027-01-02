#!/usr/bin/env python3
"""Turn words yellow in the video booth, and see what the operator did about them.

  python3 tools/qa_marks.py <project_dir>                    every mark, and what he did
  python3 tools/qa_marks.py <project_dir> add --card 15 --words "exact words" --why "<what is wrong>"

Card numbers are BOOTH card numbers (card = segment id + 1). Copy the words from the card: a
few words, or the sentence. --why shows on the card. List first: `cleared` means he listened
and said it sounds fine, `redone` means he read those words again after the mark. Marking
words he cleared on the same take is refused. An open booth picks marks up when it refreshes.
It does not open the booth. Exit 2: nothing was marked, and the message says why.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))


def main():
    from explainer2 import qamarks
    from explainer2.media.adlib import is_approved, take_sig
    from explainer2.project import Project
    from explainer2.recorder import _load_segments
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("project")
    ap.add_argument("action", nargs="?", choices=["list", "add"], default="list")
    ap.add_argument("--card", type=int)
    ap.add_argument("--words")
    ap.add_argument("--why")
    a = ap.parse_args()
    proj = Project.load(Path(a.project).resolve())
    segs, stems = _load_segments(proj)
    cards = {s["id"]: s for s in segs}

    def take(seg):
        wav = proj.dir / "voiceover" / f"{stems[seg]}.wav"
        return take_sig(wav), is_approved(proj.work, wav)

    if a.action == "add":
        if a.card is None or not a.words or not a.why:
            ap.error("add needs --card, --words and --why")
        seg = a.card - 1
        try:
            if seg not in cards:
                raise ValueError(f"there is no card {a.card}")
            sig, approved = take(seg)
            m = qamarks.add(proj.work, seg, stems[seg], cards[seg]["text"], sig, a.words, a.why, approved)
        except ValueError as e:
            print(f"not marked: {e}", file=sys.stderr)
            return 2
        print(f"marked {m['id']}: card {a.card} “{m['text']}” · {m['why']}")
        return 0
    marks = qamarks.load(proj.work)
    for m in marks:
        now = qamarks.status(m, *take(m["seg"])) if m["seg"] in cards else "card is gone"
        print(f"{m['id']}  card {m['seg'] + 1}  {now}  “{m['text']}” · {m['why']}")
    if not marks:
        print("no QA marks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
