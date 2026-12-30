# VENDORED_FROM: nemock/video-explainer-system @ d593aa41dc32d04e3b714b4731b1763f6e31843e (src/explainer/validate.py) — copied 2026-06-10; diverges freely (v1 is frozen).
"""VALIDATE — check that an output dir's manifest is a complete, consumable handoff
contract (PRD §9) before a downstream poster touches it. Read-only."""
import json
import re

from . import contenttypes, snapshotwall

_PKG_DESC = {"meta.json": "upload metadata: title/description/chapters/tags",
             "article.md": "research essay, written after the upload (article-playbook)",
             "linkedin.md": "social-share copy (SKILL §8c)"}


def _package_issues(proj, skip=()):
    """The Package-step deliverables (SKILL §8). These are authored by the generation
    plane, NOT by any media stage, so nothing else enforces they exist — which is how
    package/linkedin.md slipped through on #16 (2026-07-04). The required set is
    per-content-type (contenttypes.py; unknown types get the strictest set). Skips a
    project that never entered Package (no package/ dir yet)."""
    pkg = proj.dir / "package"
    if not pkg.exists():
        return ["package/ missing — the Package step (meta/thumbnails/article/linkedin) has not run"]
    files, thumbnails = contenttypes.package_requirements(proj.content_type)
    out = []
    for name in files:
        if name in skip:
            continue
        if not (pkg / name).exists():
            out.append(f"package/{name} missing — {_PKG_DESC.get(name, name)}")
    if thumbnails:
        tdir = pkg / "thumbnails"
        for t in ("thumb_a.png", "thumb_b.png"):
            if not (tdir / t).exists():
                out.append(f"package/thumbnails/{t} missing — two thumbnails are standard (a = live, b = promo reuse; A/B testing retired 2026-07-26)")
    return out


SHORTS_THUMBS_FROM = "2026-10-02"   # projects dated earlier get an advisory, not an issue


def _shorts_thumbnail_issues(proj):  # -> (issues, advisories)
    """Every cut Short gets its own vertical thumbnail (thumbnail-playbook §10,
    tools/shorts_thumbnail.py), which promote attaches to the Short's YouTube upload.
    Only the cuts that exist on disk are checked, so a project whose Shorts are not cut
    yet is not held up by this."""
    _, thumbnails = contenttypes.package_requirements(proj.content_type)
    plan_path = proj.dir / "shorts" / "plan.json"
    if not thumbnails or not plan_path.exists():
        return [], []
    try:
        plan = json.loads(plan_path.read_text())
    except json.JSONDecodeError:
        return [], []
    cuts = plan.get("cuts", []) if isinstance(plan, dict) else plan
    tdir = proj.dir / "package" / "thumbnails" / "shorts"
    missing = [c["slug"] for c in cuts if isinstance(c, dict) and c.get("slug")
               and (proj.dir / "shorts" / c["slug"] / "video" / "explainer_9x16.mp4").exists()
               and not (tdir / f"{c['slug']}.jpg").exists()]
    if not missing:
        return [], []
    msg = (f"Shorts thumbnails missing for {missing}: add thumbnail_text/thumbnail_sub to "
           f"shorts/plan.json and run tools/shorts_thumbnail.py <dir> --render "
           f"(thumbnail-playbook §10)")
    if proj.dir.name[:10] >= SHORTS_THUMBS_FROM:
        return [msg], []
    return [], [msg]


def _mmss(s):
    """'12:34' or '1:02:03' -> seconds, or None."""
    m = re.fullmatch(r"(?:(\d+):)?(\d?\d):(\d\d)", str(s).strip())
    if not m:
        return None
    h, mm, ss = m.groups()
    return int(h or 0) * 3600 + int(mm) * 60 + int(ss)


def _linkedin_issues(text):
    """SKILL §8c: THREE hook-first options, each a standalone paste carrying the video
    URL, each with 3-5 hashtags."""
    out = []
    opts = re.split(r"^## Option\b", text, flags=re.M)[1:]
    if len(opts) != 3:
        out.append(f"package/linkedin.md has {len(opts)} option(s), SKILL §8c requires 3")
    for i, body in enumerate(opts, 1):
        body = body.split("\n---")[0]
        # a real link, or the documented placeholder for a not-yet-public video
        if not re.search(r"https?://\S+|<URL>", body):
            out.append(f"package/linkedin.md option {i} carries no video URL — each option is a "
                       f"standalone paste and needs the link inside it (SKILL §8c)")
        n = len(re.findall(r"(?<![\w#])#\w+", body))
        if not 3 <= n <= 5:
            out.append(f"package/linkedin.md option {i} has {n} hashtags, SKILL §8c wants 3-5")
    return out


def _meta_issues(meta, manifest):
    """The fields an upload actually consumes, plus the chapter list — invented chapter
    timestamps shipped on #50 (2026-08-03) with the last one past the end of the video."""
    out = []
    for field in ("title", "description", "tags"):
        if not meta.get(field):
            out.append(f"package/meta.json '{field}' is empty — the upload consumes it directly")
    # A "Corrections:" section (YouTube's own format, placed after the chapters) also uses
    # timestamp lines; they are not chapters (#90, 2026-12-30).
    chapter_text = re.split(r"^Corrections?:\s*$", meta.get("description", ""), flags=re.M)[0]
    chapters = re.findall(r"^((?:\d+:)?\d?\d:\d\d)\s+\S", chapter_text, flags=re.M)
    if chapters:
        secs = [_mmss(c) for c in chapters]
        if secs[0] != 0:
            out.append(f"package/meta.json first chapter is {chapters[0]}, YouTube requires 00:00")
        dur = _mmss(meta.get("duration")) or _mmss((manifest.get("status") or {}).get("duration"))
        if dur:
            past = [c for c, s in zip(chapters, secs) if s is not None and s >= dur]
            if past:
                out.append(f"package/meta.json chapter(s) {', '.join(past)} start at or past the "
                           f"video's {meta.get('duration')} runtime")
        if any(a is not None and b is not None and b <= a for a, b in zip(secs, secs[1:])):
            out.append("package/meta.json chapter timestamps are not strictly increasing")
    return out


TITLE_MAX_CHARS = 60
TITLES_FROM = "2026-12-19"   # projects dated earlier are not checked; published titles stay


def _title_advisories(proj, title):
    """blueprint-playbook §7 (rewritten 2026-12-19): a title reads in one glance and stays
    under 60 characters, where YouTube starts cutting it off. 21 of 23 titles from
    Sep-Dec 2026 ran past it. A series tag after " | " and a trailing #Shorts are
    packaging, not the title, so they don't count. Advisory: a deliberate long title
    can still ship."""
    # A folder with no leading date (some series layouts) is skipped: comparing "module-07"
    # as text would sort it after every date and flag old, published episodes.
    dated = re.match(r"\d{4}-\d{2}-\d{2}", proj.dir.name)
    if not dated or dated.group(0) < TITLES_FROM or not title:
        return []
    core = re.sub(r"\s*#Shorts\s*$", "", title.split(" | ")[0]).strip()
    if len(core) < TITLE_MAX_CHARS:
        return []
    return [f"package/meta.json title is {len(core)} characters, YouTube cuts at about "
            f"{TITLE_MAX_CHARS}: \"{core}\". Name the subject first, make one point, and "
            f"pass the glance test (blueprint-playbook §7)"]


def _article_issues(text):
    """article-playbook §3/§5. Returns (issues, advisories): front matter and the humanizer
    gate are structural and block; the word band is written "3,000-4,500" in the playbook,
    so it advises rather than blocks. A deliberate variant declares `length_variant:`."""
    out, advise = [], []
    if not text.startswith("---"):
        out.append("package/article.md has no front-matter block (article-playbook §3)")
        return out, advise
    fm, _, body = text[3:].partition("---")
    if not re.search(r"^humanized:\s*true\s*$", fm, flags=re.M):
        out.append("package/article.md front matter is not `humanized: true` — the mandatory "
                   "humanizer pass is the step's gate (article-playbook §5)")
    if not re.search(r"^length_variant:", fm, flags=re.M):
        # The band is the essay's length: the closing Sources list and link addresses are
        # citations, not prose (a 30-source list read as ~1,000 extra words on #72).
        prose = re.split(r"^## Sources\s*$", body, flags=re.M)[0]
        prose = re.sub(r"\]\([^)]*\)", "]", prose)
        n = len(re.findall(r"\b[\w'$%]+\b", prose))
        if not 3000 <= n <= 4500:
            advise.append(f"package/article.md is {n} words, outside the research-essay band of "
                       f"3000-4500 (article-playbook §3, since 2026-11-12). Deliberate variant? add "
                       f"`length_variant: <condensed|expanded>` to the front matter")
    return out, advise


SNAPSHOTS_FROM = "2026-11-12"   # projects dated earlier are not checked for snapshots
OWN_HOSTS = ("davesaunders.net", "youtu.be", "youtube.com", "substack.com",
             "baserealitygroup.com", "nemock.com")


def _snapshot_issues(proj, text):
    """article-playbook §1b (operator 2026-11-12): every web source the essay links has a
    full-page snapshot saved by tools/ref_snapshot.py, recorded in sources/snapshots.json.
    Links to the operator's own sites and the video are not sources."""
    if proj.dir.name[:10] < SNAPSHOTS_FROM:
        return []
    urls = set(re.findall(r"\]\((https?://[^)\s]+)\)", text))
    urls = {u for u in urls if not any(h in u.split("/")[2] for h in OWN_HOSTS)}
    ledger = proj.dir / "sources" / "snapshots.json"
    have, walled = set(), set()
    if ledger.exists():
        try:
            for r in json.loads(ledger.read_text()):
                (walled if snapshotwall.row_is_walled(r) else have).add(r["url"])
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            pass
    out = []
    bad = sorted((urls & walled) - have)
    if bad:
        out.append(f"sources/snapshots.json has a bot-check/block page, not the source, for "
                   f"{len(bad)} link(s): {bad[:5]}{' …' if len(bad) > 5 else ''} — capture each in "
                   f"Claude in Chrome and record it with tools/ref_snapshot.py <dir> <url> "
                   f"--import <file> (article-playbook §1b)")
    missing = sorted(urls - have - walled)
    if missing:
        out.append(f"package/article.md links {len(missing)} source(s) with no reference "
                   f"snapshot: {missing[:5]}{' …' if len(missing) > 5 else ''} — run "
                   f"tools/ref_snapshot.py <dir> <url> for each (article-playbook §1b)")
    return out


def _package_content_issues(proj, manifest, skip=()):  # -> (issues, advisories)
    """Existence is not compliance. _package_issues only asks whether the four files are
    THERE; these read what is in them. Added 2026-08-03 after #50 shipped a linkedin.md
    with one option and no link, and a meta.json whose invented chapters ran past the end
    of the video — validate returned ok on both."""
    pkg = proj.dir / "package"
    files, _ = contenttypes.package_requirements(proj.content_type)
    out, advise = [], []
    if "linkedin.md" in files and (pkg / "linkedin.md").exists():
        out += _linkedin_issues((pkg / "linkedin.md").read_text())
    if "article.md" in files and "article.md" not in skip and (pkg / "article.md").exists():
        a_text = (pkg / "article.md").read_text()
        a_iss, a_adv = _article_issues(a_text)
        out += a_iss; advise += a_adv
        out += _snapshot_issues(proj, a_text)
    if "meta.json" in files and (pkg / "meta.json").exists():
        try:
            meta = json.loads((pkg / "meta.json").read_text())
            out += _meta_issues(meta, manifest)
            advise += _title_advisories(proj, meta.get("title"))
        except json.JSONDecodeError as e:
            out.append(f"package/meta.json is not valid JSON: {e}")
    return out, advise


def run(proj, pre_upload=False):
    """pre_upload=True is the check before `publish --fire`: the research essay is written
    AFTER the upload, against the live URL (article-playbook §7, operator 2026-11-12), so
    article.md is neither required nor read yet. Run it again without the flag once the
    article is done."""
    skip = ("article.md",) if pre_upload else ()
    issues = []
    mp = proj.dir / "manifest.json"
    if not mp.exists():
        return {"ok": False, "issues": ["manifest.json missing — run `explainer media` first"]}
    m = json.loads(mp.read_text())

    if not m.get("schema_version"):
        issues.append("missing schema_version")
    if not m.get("ai_disclosure"):
        issues.append("missing ai_disclosure block")
    # NOTE: deck/index.html is a deck-engine intermediate, NOT a handoff deliverable,
    # and the remotion (default) engine never produces it — so it is not required.
    # The rendered video (checked below) is the real artifact.

    vids = m.get("video", {})
    if not vids:
        issues.append("no video outputs in manifest")
    for asp, rel in vids.items():
        if not (proj.dir / rel).exists():
            issues.append(f"video file missing on disk: {rel}")
    for kind in ("srt", "vtt"):
        rel = m.get("captions", {}).get(kind)
        if rel and not (proj.dir / rel).exists():
            issues.append(f"caption file missing: {rel}")

    for pp in m.get("per_platform", []):
        plat = pp.get("platform", "?")
        asp = pp.get("aspect")
        if asp and asp not in vids:
            issues.append(f"per_platform '{plat}' wants aspect {asp} which was not rendered")
        if not pp.get("caption"):
            issues.append(f"per_platform '{plat}' has no caption")

    # Length ceiling (2026-09-24). Until now the only length the toolchain tested was the
    # minimum, so rrp-2026-09-23 rendered 180.37 s against a 180 s Shorts wall and this
    # returned ok. A show sets the ceiling with `scaffold --max-length`; exclusive.
    dur = m.get("duration_s")
    if proj.max_length and dur and dur >= proj.max_length:
        issues.append(f"duration {dur}s is not under max_length {proj.max_length}s — "
                      f"cut a segment and re-render")

    issues += _package_issues(proj, skip)
    content_issues, advisories = _package_content_issues(proj, m, skip)
    issues += content_issues
    st_issues, st_advise = _shorts_thumbnail_issues(proj)
    issues += st_issues
    advisories += st_advise

    # Does every slide actually show something? Checked against the BUILT SPEC, because
    # the 2026-08-12 blank-slide bug lived in the deck -> spec translation and was
    # invisible to every gate that read deck.json. See slidecheck.py.
    from . import slidecheck
    blank, overlong = slidecheck.run(proj)
    issues += blank
    advisories += overlong

    status = m.get("status", {})
    if status.get("ready_for_post") and issues:
        issues.append("ready_for_post=true but the above issues exist — inconsistent")

    ok = not issues
    result = {"ok": ok, "issues": issues}
    if advisories:                      # never affect `ok` — worth reading, not worth blocking
        result["advisories"] = advisories
    proj.write_json(proj.work / "validate.json", result)
    return result
