"""A picked sentence's cut takes in words he said at its edge that aren't in the script.

2027-01-02, Appendix: he said "Even if they don't match, that gap will grow." for "If they
don't match...". The cut started at "If", so a re-record left "Even" in front of the new take.
Now the extra word goes with the sentence it sits closer to, never with both, and the video
booth's call (extras off) is unchanged.

Run: PYTHONPATH=src python3 tools/test_booth_sentence_extra.py
"""
import os
import sys
from pathlib import Path

os.environ["EXPLAINER_BOOTH_NO_DRIFT"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_booth_missing as t  # noqa: E402
from explainer2.audiobook.align import locate_span, passage_starts  # noqa: E402

ONE = ("Alpha bravo charlie delta", "Echo foxtrot golf hotel")   # passage 0's two sentences, tokens 0-3 and 4-7


def spans(said):
    _, words = t.read(said)
    book = t.fresh("extra")
    ps = book.section("S1")["passages"]
    st = passage_starts(ps, words)
    first = locate_span(ps, words, st, 0, 0, 3, 99, extras=True)
    second = locate_span(ps, words, st, 0, 4, 7, 99, extras=True)
    return words, first, second, locate_span(ps, words, st, 0, 4, 7, 99)


def at(words, w):
    return next(a for x, a, b in words if x.strip().lower() == w)


def main():
    rest = t.sents(t.TEXT[1]) + t.sents(t.TEXT[2])

    # 1. "Zulu Echo foxtrot..." read as one sentence: zulu leads into the second sentence
    words, a, b, plain = spans([ONE[0].split(), ["Zulu"] + ONE[1].split()] + rest)
    t.check(b.get("extra_before") == "zulu", f"lead-in word not taken: {b}")
    t.check(abs(b["t0"] - at(words, "zulu")) < 1e-6, f"cut doesn't start at the extra word: {b}")
    t.check("extra_after" not in a and a.get("left_after") == "zulu", f"the sentence before took it too: {a}")
    t.check(plain["t0"] > b["t0"] and "extra_before" not in plain, f"extras off changed: {plain}")

    # 2. "...delta zulu." then a pause: zulu trails the first sentence and stays with it
    words, a, b, _ = spans([ONE[0].split() + ["Zulu"], ONE[1].split()] + rest)
    t.check(a.get("extra_after") == "zulu", f"trailing word not taken by its sentence: {a}")
    t.check("extra_before" not in b and b.get("left_before") == "zulu", f"next sentence took it: {b}")
    t.check(abs(b["t0"] - at(words, "echo")) < 1e-6, f"next sentence's cut moved: {b}")

    # 3. a long aside is not an extra word: left alone
    aside = "zulu yankee xray whiskey victor uniform".title().split()
    _, a, b, _ = spans([ONE[0].split(), aside + ONE[1].split()] + rest)
    t.check("extra_before" not in b and "extra_after" not in a, f"an aside was taken: {a} {b}")

    # 4. nothing extra: no change
    _, a, b, plain = spans([ONE[0].split(), ONE[1].split()] + rest)
    t.check(b == plain, f"clean read changed: {b} vs {plain}")
    print("PASS: extra words at a sentence's edge go into its cut, once, and only in the audiobook booth")


if __name__ == "__main__":
    main()
