"""Words worth a listen: the yellow words in the video booth.

The booth already transcribes every take to check it against the card. Where the transcript
heard something other than a card word, that word is worth a listen: it was slurred, dropped
or changed, or whisper misheard it. `questions` finds those words and leaves out what a
transcript gets wrong on clean takes: numbers, contractions, homophones and the spelling of
names, and small words swapped or dropped. On the 3,698 transcribed cards on this Mac
(2026-12-30) that leaves about one card in six with a yellow word. The operator decides: "Sounds fine" clears a word for that take.

Cleared words live in work/word_checks.json, {stem: {take: [[first word, last word, text]]}},
keyed to the take's identity like take_approvals.json, so a new take starts unchecked and an
older one that is brought back keeps its answers.
"""
import difflib
import json
import os
import re
from pathlib import Path

FILE = "word_checks.json"
_NUMBER = set("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
              "fifteen sixteen seventeen eighteen nineteen twenty thirty forty fifty sixty seventy eighty "
              "ninety hundred thousand million billion trillion first second third half quarter point "
              "percent dollar dollars cents i ii iii iv v vi".split())
_ENDINGS = {"is": "s", "has": "s", "us": "s", "would": "d", "had": "d", "are": "re", "will": "ll",
            "have": "ve", "not": "nt", "am": "m"}
_SMALL = set("a an the and but so or to of in on at that this it now then well".split())
_SOUNDALIKE = [{"to", "too", "two"}, {"a", "one"}, {"a", "an"}, {"their", "there", "theyre"}, {"its", "it"},
               {"your", "youre"}, {"ok", "okay"}, {"peak", "peek"}, {"whose", "whos"}, {"for", "four"},
               {"by", "buy", "bye"}, {"hear", "here"}, {"some", "sum"}, {"know", "no"}, {"right", "write"}, {"new", "knew"},
               {"then", "than"}, {"were", "where"}, {"weather", "whether"}, {"site", "sight", "cite"},
               {"wont", "want"}, {"cannot", "cant"}, {"gonna", "going"}, {"until", "till"}]


def _contract(words):
    """"that is" -> "thats", so a contraction read or written either way compares equal."""
    out = []
    for w in words:
        if out and w in _ENDINGS:
            out[-1] += _ENDINGS[w]
        else:
            out.append(w)
    return "".join(out)


def _harmless(said, heard, name):
    a, b = "".join(said), "".join(heard)
    if a == b or _contract(said) == _contract(heard):
        return True
    if [w for w in said if w not in _SMALL] == [w for w in heard if w not in _SMALL]:
        return True             # an "and" dropped or a "the" for an "a": ad-lib, not a slur
    if a == "".join(w for w in heard if w not in _SMALL):
        return True
    if any(w in _NUMBER or re.search(r"\d", w) or re.search(r"(teen|tie)th$", w) for w in said + heard):
        return True
    if len(said) == len(heard) == 1 and any({a, b} <= s for s in _SOUNDALIKE):
        return True
    alike = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    return bool(b) and alike >= (0.5 if name else 0.8) and len(a) >= 4


def questions(text, asr_text):
    """[{"w0", "w1", "text", "heard"}]: runs of card words the transcript did not hear as
    written. Word numbers count the whitespace tokens of the card, as the booth page does."""
    from .media.adlib import _norm_words
    toks = re.findall(r"\S+", text or "")
    script = [(x, i) for i, t in enumerate(toks) for x in _norm_words(t)]
    heard = _norm_words(asr_text or "")
    if not script or not heard:
        return []
    out = []
    ops = difflib.SequenceMatcher(None, [x for x, _ in script], heard, autojunk=False).get_opcodes()
    for tag, i, j, k, l in ops:
        if tag not in ("replace", "delete"):
            continue
        w0, w1 = script[i][1], script[j - 1][1]
        inside = toks[w0:w1 + 1]
        starts = w0 == 0 or re.search(r"[.!?…]\W*$", toks[w0 - 1])
        name = any(re.match(r"\W*[A-Z]", t) for t in (inside[1:] if starts else inside))
        if _harmless([x for x, _ in script[i:j]], heard[k:l], name):
            continue
        out.append({"w0": w0, "w1": w1, "text": " ".join(inside), "heard": " ".join(heard[k:l])})
    return out


# ---------------------------------------------------------------- what the operator cleared

def _key(sig):
    return "-".join(map(str, sig))


def load(work):
    try:
        data = json.loads((Path(work) / FILE).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def cleared(data, stem, sig):
    return (data.get(stem) or {}).get(_key(sig), []) if sig else []


def _put(work, stem, sig, rows):
    data = load(work)
    data.setdefault(stem, {})[_key(sig)] = rows
    path = Path(work) / FILE
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    os.replace(tmp, path)


def clear(work, stem, sig, w0, w1, text):
    """"Sounds fine": this take says these words."""
    rows = cleared(load(work), stem, sig)
    if [w0, w1, text] not in rows:
        _put(work, stem, sig, rows + [[w0, w1, text]])


def carry(work, stem, old, new, w0, w1):
    """A sentence (words w0..w1) was replaced: what was cleared outside it stays cleared."""
    rows = [r for r in cleared(load(work), stem, old) if r[1] < w0 or r[0] > w1]
    if rows:
        _put(work, stem, new, rows)


def open_words(text, asr_text, rows):
    """`questions` minus the cleared ones. A cleared run also covers any part of itself: a
    later transcript of the same audio may question fewer of the words."""
    return [q for q in questions(text, asr_text)
            if not any(r[0] <= q["w0"] and q["w1"] <= r[1] and q["text"] in r[2] for r in rows)]
