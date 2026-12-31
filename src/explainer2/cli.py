# VENDORED_FROM: nemock/video-explainer-system @ d593aa41dc32d04e3b714b4731b1763f6e31843e (src/explainer/cli.py) — copied 2026-06-10; diverges freely (v1 is frozen).
"""explainer CLI — scaffolds a project and runs the pure-Python media pipeline.
The LLM generation stages (research/script/deck authoring) are done by the
/explainer skill, NOT here. This CLI never calls an LLM (PRD §5)."""
import argparse, json, os, re, sys, time
from datetime import date, datetime
from pathlib import Path

from .project import Project, ASPECTS
from . import deckbuild, manifest, wiki, ingest, themes, qa, presets, validate, handoff, brand, talktime, stills, renderlock, contenttypes, childproc, jobqueue
from .media import synth, align, render, mux, scriptguard, timelineguard

STAGES = [("narrate", synth.run), ("align", align.run), ("deck", deckbuild.run),
          ("render", render.run), ("mux", mux.run), ("manifest", manifest.run),
          ("qa", qa.run)]
STAGE_MAP = dict(STAGES)

# Channel music beds are PER-CHANNEL (operator 2026-07-16), parallel to the theme-branding
# isolation: each channel/theme owns its bed so changing one never disrupts another. Scaffold
# resolves the bed from the project's --theme via THEME_MUSIC; a theme not listed falls back to
# DEFAULT_MUSIC/DEFAULT_MUSIC_GAIN. --music/--music-gain override everything; a project's own
# project.json `music` wins at render time. Paths resolve relative to the repo root so they
# survive a move off /Volumes.
_REPO_ROOT = Path(__file__).resolve().parents[2]

# Fallback bed for any theme without its own THEME_MUSIC entry.
# Operator, 2026-08-14: "I don't want to use the licensed music from the Pixabay website
# anymore." The Magnific "sophisticated" bed becomes the default for EVERY theme, not just
# the two that named it in THEME_MUSIC. Provenance is Dave's Magnific subscription output,
# so the per-project Pixabay licence auto-copy (_copy_music_license) will not fire for it —
# that is expected, not a missing step. The old Pixabay beds stay in library/music/ because
# the back catalogue still references them from its own project.json files.
#
# 2026-11-01 (operator: viewers found the bed distracting; "get rid of any percussion sounds
# so there's no beat ... just soften the silence"): track 11 carried a kick and hi-hat on
# every 110 BPM beat. Track 12 is a beatless 110 BPM ambient drone (Magnific / Lyria 3 Pro),
# prepared as a seamless 137 s loop at -14 LUFS (see its -provenance.txt). Gain 0.16 puts it
# at about -30 LUFS under the voice, 3 dB quieter than track 11 at 0.22. Track 11 stays in the
# library for the back catalogue, whose project.json files still name it.
BED = _REPO_ROOT / "library/music/12-magnific_beatless-ambient-drone-110bpm_KLcwzickqp_loop.mp3"
BED_GAIN = 0.16
DEFAULT_MUSIC = BED
DEFAULT_MUSIC_GAIN = BED_GAIN   # beds are -14 LUFS from track 12 on; 0.16 = ~ -30 LUFS bed

# Per-channel beds. Keep beds FLAT at render (no sidechain ducking — the gaps between spoken
# lines are too short, so ducking pumps; operator 2026-07-16). NOTE nemock-deep-dive's bed is
# operator-generated Magnific (NOT Pixabay): the per-project license auto-copy won't fire for
# it; monetization rights come from the Magnific subscription. The bed is a prepared seamless
# loop (137 s), so its repeats under a long video have no audible seam.
THEME_MUSIC = {
    "nemock-deep-dive": {
        "path": BED,
        "gain": BED_GAIN,
    },
    # The Operator's Guide to Product Leadership rides alongside the deep dives on the
    # same channel, so it gets the same bed rather than the global fallback. Added
    # 2026-08-12, after module 1 rendered on the fallback Pixabay bed at 0.12 — which is
    # the DESIGNED behaviour for an unlisted theme, not a bug, but 0.12 was already found
    # inaudible under narration (that is why nemock moved to 0.22).
    "plg-guide": {
        "path": BED,
        "gain": BED_GAIN,
    },
    # The PM Guide (2026-10-19) is plg-guide's sister series on the same channel; same bed,
    # decided at theme creation so module 1 never renders on the inaudible fallback.
    "pmg-guide": {
        "path": BED,
        "gain": BED_GAIN,
    },
    # 3D Papercraft Matrix (2026-10-23, the medtech cybersecurity series): the standard bed,
    # set at theme creation for the same reason.
    "papercraft-matrix": {
        "path": BED,
        "gain": BED_GAIN,
    },
}


def _log(proj, msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    with (proj.work / "run.log").open("a") as f:
        f.write(line + "\n")
    print(line)


# --- the render queue (jobqueue.py) ------------------------------------------------
# A heavy verb run from inside a Claude session does not run there. It submits itself
# to the launchd-run queue and waits cheaply for the result, so the command a session
# already types is the correct one and nothing renders in a session's process tree.
# Outside a session (launchd, the queue runner, a terminal) the verb runs inline.

def _routed_argv(args):
    """The argv to re-run this same verb as a queued job: the project path made
    canonical, and the wait flags (which belong to the submitting side) dropped."""
    raw, out, skip = list(getattr(args, "_argv", [])), [], False
    pd = getattr(args, "project_dir", None)
    for tok in raw:
        if skip:
            skip = False
            continue
        if tok == "--no-wait":
            continue
        if tok == "--wait-secs":
            skip = True
            continue
        if tok.startswith("--wait-secs="):
            continue
        out.append(jobqueue.resolve(tok) if pd is not None and tok == pd else tok)
    return out


def _route(args, kind):
    """Submit this invocation to the queue and wait. Returns the exit code."""
    proj = jobqueue.resolve(args.project_dir)
    return jobqueue.submit_and_wait(
        kind, jobqueue.cli_argv(*_routed_argv(args)), project=proj, env=jobqueue.cli_env(),
        wait_secs=getattr(args, "wait_secs", None) or jobqueue.WAIT_DEFAULT_S,
        no_wait=getattr(args, "no_wait", False))


def _is_heavy(only):
    """Does a `media` run with this --only set load a model or encode?"""
    return only is None or bool(only & jobqueue.HEAVY_STAGES)


# --- canonical project numbering (folder is the source of truth, never a hand-typed counter) ---
_PROJ_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_(\d+)_")


def _scan_projects(outdir):
    """Numbered channel projects in outdir as sorted (number:int, Path). Non-numbered
    dirs (e.g. phase0-parity, or another routine's week-based outputs) are ignored."""
    d = Path(outdir).resolve()
    rows = []
    if d.exists():
        for p in sorted(d.iterdir()):
            if p.is_dir():
                m = _PROJ_RE.match(p.name)
                if m:
                    rows.append((int(m.group(1)), p))
    return rows


def _project_state(p):
    if (p / "package").is_dir():
        return "packaged"
    if (p / "video").is_dir() or any(p.glob("video*/*.mp4")):
        return "rendered"
    if (p / "script.json").exists():
        return "scripted"
    if (p / "intel" / "intel.json").exists():
        return "intel"
    return "scaffolded"


def _catalog_path(outdir):
    return Path(outdir).resolve().parent / "channel" / "CATALOG.md"


def _refresh_catalog_counter(outdir):
    """Regenerate the single counter line in channel/CATALOG.md from the folder scan.
    Returns True if the file existed and was updated. No-op (False) when there's no
    channel/CATALOG.md next to outdir (e.g. a non-channel scaffold). Best-effort."""
    cat = _catalog_path(outdir)
    if not cat.exists():
        return False
    rows = _scan_projects(outdir)
    count = len(rows)
    nxt = (max(n for n, _ in rows) + 1) if rows else 1
    line = (f"**Projects to date: {count}**  ·  next canonical number: **{nxt}**  "
            f"_(auto-derived from `projects/` by `explainer2 catalog` — do not hand-edit)_")
    txt = cat.read_text(encoding="utf-8")
    new = re.sub(r"(?m)^\*\*(?:Lifetime videos generated|Projects to date):.*$", line, txt, count=1)
    if new == txt:
        return False
    cat.write_text(new, encoding="utf-8")
    return True


def cmd_catalog(args):
    """Derive the canonical project count/next number + per-project state from the
    projects/ folder. The folder is the source of truth; this never trusts a stored counter."""
    rows = _scan_projects(args.outdir)
    highest = max((n for n, _ in rows), default=0)
    print(f"Projects to date: {len(rows)}   |   highest #: {highest}   |   next #: {highest + 1}\n")
    for n, p in rows:
        print(f"  #{n:02d}  {_project_state(p):<10}  {p.name}")
    if args.write:
        ok = _refresh_catalog_counter(args.outdir)
        print(f"\nCATALOG.md counter {'refreshed' if ok else 'NOT updated (counter line / channel/CATALOG.md not found)'}.")


def cmd_scaffold(args):
    aspect, safe_bottom, min_length = args.aspect, 0.14, args.min_length
    aspects = [a.strip() for a in args.aspects.split(",")] if args.aspects else None
    if args.platform:
        pre = presets.resolve(args.platform)
        if pre:
            aspect = pre["aspect"]
            safe_bottom = pre.get("safe_bottom", 0.14)
            if pre.get("min_length") and not min_length:
                min_length = pre["min_length"]
    if not aspects:
        aspects = [aspect]
    primary = aspects[0]
    w, h = ASPECTS[primary]
    ctype = args.content_type or contenttypes.infer_from_aspect(primary)
    if ctype == "masterclass":
        if not args.series or args.episode is None:
            sys.exit("content-type masterclass needs --series <slug> and --episode <n> "
                     "(the series outline is the source of both; see masterclass-playbook.md)")
    elif args.series or args.episode is not None:
        sys.exit(f"--series/--episode are masterclass-only flags (content type here: {ctype}); "
                 "pass --content-type masterclass")
    if ctype == "promo" and not args.promotes:
        sys.exit("content-type promo needs --promotes \"<the one offer this video sells>\" "
                 "(a promo with no named offer is a failed promo; see promo-playbook.md)")
    if args.promotes and ctype != "promo":
        sys.exit(f"--promotes is a promo-only flag (content type here: {ctype}); "
                 "pass --content-type promo")
    # Auto-number ONLY for the numbered channel `projects/` collection. Other routines
    # (Monday MedTech, Founder Tip Tuesday) scaffold into their own non-numbered outdirs;
    # leave those exactly as before. Trigger auto-numbering when the outdir already holds
    # numbered projects, OR is literally named "projects", OR --number was passed.
    existing = _scan_projects(args.outdir)
    autonum = (args.number is not None) or bool(existing) or Path(args.outdir).resolve().name == "projects"
    if autonum:
        raw_slug = re.sub(r"^\d+[-_]+", "", args.slug)  # drop a number if the caller baked one in
        slug = wiki.slugify(raw_slug)
        nums = {n for n, _ in existing}
        num = args.number if args.number is not None else (max(nums) + 1 if nums else 1)
        if num in nums and not args.force:
            sys.exit(f"project #{num} already exists in {args.outdir}; auto-number gives "
                     f"#{(max(nums) + 1) if nums else 1}. Pass --number to override or --force to duplicate.")
        out = Path(args.outdir).resolve() / f"{date.today().isoformat()}_{num:02d}_{slug}"
    else:
        slug = wiki.slugify(args.slug)
        num = None
        out = Path(args.outdir).resolve() / f"{date.today().isoformat()}_{slug}"
    # COMPLETION GUARD (2026-09-03). The mkdir below is exist_ok=True, so scaffold used to
    # land silently on top of whatever was already in the directory and still report
    # success. A run working from a STALE resume-check could therefore author
    # script.json / deck.json / meta.json straight over a finished, published episode, and
    # nothing anywhere would fail. That is exactly what happened to The Teardown
    # 2026-09-03: the 9am fire originated, Dave recorded, the watcher rendered (10:36) and
    # published (10:46). The same session resumed ~2h later still holding its opening
    # "nothing matched" answer, re-scaffolded into the same dir, and overwrote all three
    # source-of-record JSONs. Recovery was possible only because the render artifacts
    # (work/segments.json, package/meta.json, work/remotion/props.json) happened to survive.
    #
    # This is the mirror of the originating sentinel written below: that one stops the
    # WATCHER opening a booth on a project a run is still authoring; this one stops a RUN
    # writing into a project that is already done. See
    # make_money/routine_changes/2026-09-03-ttd-stale-resume-check-clobbered-published-episode.md
    _done_markers = (
        ("README.md", out / "README.md", "the episode is written up and was published or skipped"),
        ("work/render_complete.json", out / "work" / "render_complete.json", "the render finished"),
        ("uploads.json", out / "uploads.json", "the publish step ran"),
        ("handoff.json", out / "handoff.json", "the render handoff was built"),
    )
    _found = [(name, why) for name, path, why in _done_markers if path.exists()]
    if _found and not args.force:
        lines = [f"REFUSING to scaffold: {out} already holds a finished episode.", ""]
        lines += [f"  {name:28} — {why}" for name, why in _found]
        lines += [
            "",
            "A scaffold here would overwrite the source-of-record JSONs of work that is",
            "already done. If you got here from a resume-check that said 'nothing matched',",
            "that answer is stale: re-run the check NOW, and if a project matches, STOP —",
            "the episode is handled (published, or intentionally skipped).",
            "",
            "If you genuinely mean to re-scaffold over this, pass --force.",
        ]
        sys.exit("\n".join(lines))
    out.mkdir(parents=True, exist_ok=True)
    # `--theme paper` is a legacy shorthand for Dave's nemock paper world. The standalone
    # "paper" theme key is NOT recognized as a paper theme by the Remotion engine
    # (PAPER_THEMES = nemock-deep-dive / cut-bond / brg-paper), so it renders in the MIDNIGHT
    # navy look — a silent off-brand bug (caught on #47, 2026-07-24). Normalize it here so the
    # project.json theme + the theme's music bed both resolve to the real paper channel.
    if args.theme == "paper":
        args.theme = "nemock-deep-dive"
    proj = {"title": args.title or args.slug, "slug": slug, "aspect": primary,
            "aspects": aspects, "width": w, "height": h, "fps": args.fps,
            "voice": args.voice, "voice_source": args.voice_source,
            "language": "en", "theme": args.theme, "safe_bottom": safe_bottom,
            "content_type": ctype}
    if ctype == "masterclass":
        proj["series"] = {"slug": wiki.slugify(args.series), "title": args.series_title,
                          "episode": args.episode, "episodes_total": args.episodes_total,
                          "distribution": args.distribution,
                          "brand_label": contenttypes.brand_label(args.distribution)}
    if args.promotes:
        proj["promotes"] = args.promotes
    # No opening rocket bumper on long-form (operator directive 2026-09-11: "too much dead
    # air"). `"outro"` keeps the closing mark; see motion-playbook §2F. Only the paper
    # deep-dive themes get it, and only landscape: a portrait project's sting is off by
    # default, and "outro" would turn its closing card ON. Caught on #77, which rendered
    # the 3.5s intro because nobody added the key by hand.
    if (ctype in ("deepdive", "masterclass") and w >= h
            and args.theme in ("nemock-deep-dive", "brg-deep-dive")):
        proj["sting"] = "outro"
    if num is not None:
        proj["number"] = num
    if min_length:
        proj["min_length"] = min_length
    if args.max_length:
        proj["max_length"] = args.max_length
    if not args.no_music:
        # Resolve the bed PER CHANNEL: explicit --music wins; else the theme's own bed
        # (THEME_MUSIC); else the global fallback. --music-gain (when given) overrides the
        # resolved gain. Keeps each channel's music isolated from the others.
        if args.music:
            music_path, theme_gain = Path(args.music).resolve(), DEFAULT_MUSIC_GAIN
        else:
            tm = THEME_MUSIC.get(args.theme)
            if tm:
                music_path, theme_gain = Path(tm["path"]), tm["gain"]
            else:
                music_path, theme_gain = DEFAULT_MUSIC, DEFAULT_MUSIC_GAIN
        proj["music"] = str(music_path)
        proj["music_gain"] = args.music_gain if args.music_gain is not None else theme_gain
    if args.no_cta:
        proj["auto_cta"] = False  # branded but no CTA tail (deep-dive act sub-segments)
    brand_note = None
    if args.brand:
        bdir, bdata = brand.resolve(args.brand)
        if bdir:
            proj["brand"] = brand.copy_into(out, bdir, bdata, args.brand, cta_variant=args.cta)
            cv = proj["brand"].get("cta_variant")
            cta_part = "watermark only (no CTA, --no-cta)" if args.no_cta else "watermark + CTA auto-added"
            brand_note = (f"brand '{args.brand}' ({proj['brand']['name']}) — {cta_part}"
                          + (f" [cta: {cv}]" if (cv and not args.no_cta) else ""))
        else:
            brand_note = f"brand '{args.brand}' NOT FOUND in ./brand/ or ~/.claude/explainer-brands/ — skipped"
    (out / "project.json").write_text(json.dumps(proj, indent=2))
    # ORIGINATING SENTINEL (2026-08-25). Between this scaffold and the routine's
    # booth-open step there is a 5-10 minute authoring window in which the project
    # already looks bookable to the launchd recording watcher: today's date in the
    # dir name, a script.json on disk, no README yet. The watcher's NOT_OPEN safety
    # net fired inside that window and opened a booth on a HALF-AUTHORED script,
    # then the routine's own Step 7 popped a second Chrome tab on top of it (FTT
    # 2026-08-25 09:15:42, MMT 2026-08-24 09:23:02, and four earlier shows). Drop a
    # sentinel here so the watcher knows a live run still owns the project; the
    # launcher clears it the moment the booth is opened for real. It carries a
    # timestamp because the watcher expires it — a run that dies mid-authoring must
    # not disable the safety net forever. See
    # make_money/routine_changes/2026-08-25-booth-originating-sentinel.md
    (out / "work").mkdir(exist_ok=True)
    (out / "work" / "originating.json").write_text(json.dumps({
        "written_by": "explainer2 scaffold",
        "written_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "meaning": "a run is authoring this project; the recording watcher must not "
                   "open a booth for it yet. Cleared by tools/launch_booth.py on open.",
    }, indent=2))
    try:
        catalog_updated = _refresh_catalog_counter(args.outdir)
    except Exception:
        catalog_updated = False
    print(json.dumps({"project_dir": str(out), "number": num, "aspects": aspects,
                      "content_type": ctype, "series": proj.get("series"), "brand": brand_note,
                      "catalog_counter_updated": catalog_updated,
                      "next": "author script.json + deck.json, then `explainer media <dir>`"}, indent=2))


def cmd_media(args):
    proj = Project.load(args.project_dir)

    # SCRIPT/AUDIO STALENESS GUARD (scriptguard.py, 2026-08-10). Runs BEFORE any
    # stage and regardless of --only, because the detached `render` path skips
    # narrate entirely and would otherwise render a cached, stale segments.json.
    # A mismatch writes BLOCKED.md and exits non-zero, so Phase 1 never writes
    # render_complete.json and the watcher's Phase 2 never publishes.
    try:
        guard = scriptguard.enforce(proj, log=lambda m: _log(proj, m),
                                    allow_stale=getattr(args, "allow_stale_script", False))
    except scriptguard.StaleScriptError as e:
        print(json.dumps({"blocked": "stale_script", "reason": e.report["reason"],
                          "stale_segments": e.report["stale"],
                          "unstamped_segments": e.report["unstamped"],
                          "blocked_file": str(scriptguard.blocked_path(proj))}, indent=2))
        return 1
    if getattr(args, "recheck", False):
        print(json.dumps({"ok": True, "reason": guard["reason"],
                          "checked": len([s for s in guard["segments"]
                                          if s["status"] in ("match", "exempt")]),
                          "unstamped": guard["unstamped"],
                          "not_recorded": guard["not_recorded"]}, indent=2))
        return 0

    only = set(args.only.split(",")) if args.only else None

    # TIMELINE STALENESS GUARD (timelineguard.py, 2026-08-12). The scriptguard above
    # proves the TEXT matches; this proves the AUDIO does. `render` dispatches
    # --only render,mux,manifest,qa and never re-aligns, so a take re-recorded after
    # the last align used to render against the previous timeline — succeeding, and
    # producing a video desynced from the card onward. No-op when this run includes
    # align, which is about to rebuild the timeline anyway.
    try:
        timelineguard.enforce(proj, only=only, log=lambda m: _log(proj, m),
                              allow_stale=getattr(args, "allow_stale_timeline", False))
    except timelineguard.StaleTimelineError as e:
        print(json.dumps({"blocked": "stale_timeline", "reason": e.report["reason"],
                          "changed": e.report.get("changed", []),
                          "fix": "explainer2 media <dir> --only narrate,align, then render"},
                         indent=2))
        return 1

    # Both guards have passed in THIS process, so a blocked project is reported here
    # and now. Anything that loads a model or encodes then goes to the queue.
    if jobqueue.should_route() and _is_heavy(only):
        return _route(args, "media")

    engine = getattr(args, "engine", "deck")
    results, t0 = {}, time.time()
    lock = None  # machine-global render lock, held across render→mux (renderlock.py)
    # Trap termination so a killed render takes its remotion/chrome tree with it and
    # releases the render lock, instead of orphaning an encode that keeps writing
    # frames under a lockfile whose recorded pid is already dead (2026-08-10).
    childproc.on_terminate(lambda: renderlock.release(lock))
    childproc.install_handlers(log=lambda m: _log(proj, m))
    try:
        for name, fn in STAGES:
            if only and name not in only:
                continue
            # the Remotion engine outputs the final muxed mp4 itself — no deck/mux stages
            if engine == "remotion" and name in ("deck", "mux"):
                continue
            # Serialize the memory-heavy stages across every project and background
            # routine on this Mac (the #10-vs-CVG collision, 2026-06-21).
            # Taken from NARRATE onward (2026-08-26), not from render: the two
            # torch stages in front of the encode are the real peak. `narrate`
            # loads Kokoro (media/synth.py) and `align` loads torchaudio MMS_FA plus
            # the whole narration.wav (media/align.py) — 2.5-3.3 GB apiece. With the
            # lock starting at `render`, both ran unguarded, so N concurrent jobs
            # stacked N torch heaps while the lock dutifully serialized the encode
            # behind them. Four `shorts` jobs peaked at ~12 GB on this 16 GB Mac and
            # tripped the macOS out-of-memory dialog. Operator directive: a
            # background render must never make the machine unusable interactively,
            # even if serializing makes each run take longer.
            if name in ("narrate", "align", "render", "mux") and lock is None:
                lock = renderlock.acquire(proj, log=lambda m: _log(proj, m))
            ts = time.time()
            _log(proj, f"START {name}{' (remotion)' if engine == 'remotion' and name == 'render' else ''}")
            try:
                if engine == "remotion" and name == "render":
                    from . import remotion_engine
                    results[name] = remotion_engine.render(proj, log=lambda m: _log(proj, m))
                elif name == "manifest":
                    # the manifest records the engine; the files on disk cannot say which
                    results[name] = manifest.run(proj, engine=engine)
                else:
                    results[name] = fn(proj)
            except Exception as e:
                _log(proj, f"FAIL  {name}: {type(e).__name__}: {e}")
                print(json.dumps({"failed_stage": name, "error": str(e)}))
                return 1
            _log(proj, f"OK    {name} ({time.time()-ts:.1f}s) {json.dumps(results[name])}")
            if lock is not None and (name == "mux" or (engine == "remotion" and name == "render")):
                renderlock.release(lock); lock = None
    finally:
        renderlock.release(lock)
    results["wall_clock_s"] = round(time.time() - t0, 2)
    proj.write_json(proj.work / "results.json", results)
    print("\n=== RESULTS ===")
    print(json.dumps(results, indent=2))
    return 0


def cmd_stage(args):
    proj = Project.load(args.project_dir)
    # Same guard as cmd_media — a single-stage invocation must not be the way a
    # stale narrate/align sneaks through (scriptguard.py).
    try:
        scriptguard.enforce(proj, log=lambda m: _log(proj, m))
    except scriptguard.StaleScriptError as e:
        print(json.dumps({"blocked": "stale_script", "reason": e.report["reason"],
                          "stale_segments": e.report["stale"]}, indent=2))
        return 1
    heavy = args.stage in jobqueue.HEAVY_STAGES
    if heavy and jobqueue.should_route():
        return _route(args, args.stage)
    fn = STAGE_MAP[args.stage]
    # A single heavy stage takes the engine lock like `media` does. Until 2026-10-01
    # `explainer2 narrate|align|mux` ran unlocked: the same 2.5-3.3 GB torch peak the
    # lock was extended to cover on 2026-08-26, reached by a different verb.
    lock = renderlock.acquire(proj, log=lambda m: _log(proj, m)) if heavy else None
    kw = {"engine": args.engine} if hasattr(args, "engine") else {}   # `manifest` only
    try:
        print(json.dumps(fn(proj, **kw), indent=2))
    finally:
        renderlock.release(lock)


def cmd_render(args):
    """Queue render→mux→manifest→qa. The job runs under launchd, outside this session,
    serialized with every other render on this Mac. Returns at once unless --wait."""
    proj = Project.load(args.project_dir)  # validate the project exists before queuing
    only = args.only or renderlock.DEFAULT_STAGES
    if jobqueue.enabled() and not os.environ.get("EXPLAINER_QUEUE_RUNNER"):
        # Fail HERE on a stale script or timeline, not twenty minutes later in a log.
        try:
            scriptguard.enforce(proj, log=lambda m: _log(proj, m))
            timelineguard.enforce(proj, only=set(only.split(",")), log=lambda m: _log(proj, m))
        except scriptguard.StaleScriptError as e:
            print(json.dumps({"blocked": "stale_script", "reason": e.report["reason"],
                              "blocked_file": str(scriptguard.blocked_path(proj))}, indent=2))
            return 1
        except timelineguard.StaleTimelineError as e:
            print(json.dumps({"blocked": "stale_timeline", "reason": e.report["reason"],
                              "fix": "explainer2 render <dir> --only narrate,align,render,manifest,qa"},
                             indent=2))
            return 1
        pdir = jobqueue.resolve(args.project_dir)
        return jobqueue.submit_and_wait(
            "media", jobqueue.cli_argv("media", pdir, "--only", only, "--engine", args.engine),
            project=pdir, env=jobqueue.cli_env(), no_wait=not args.wait,
            wait_secs=args.wait_secs or jobqueue.WAIT_DEFAULT_S)
    # No queue on this machine: the original detached launcher.
    res = renderlock.launch_detached(args.project_dir, only=args.only, engine=args.engine, log=print)
    print(json.dumps(res, indent=2))
    return 0


def cmd_render_status(args):
    print(jobqueue.status_text())
    if not jobqueue.enabled():
        print(renderlock.status())
    return 0


def cmd_queue(args):
    if args.action == "cancel":
        if not args.job:
            print("queue cancel needs a job id (see `explainer2 queue`)")
            return 1
        j = jobqueue.cancel(args.job)
        print(f"no such job: {args.job}" if j is None else
              f"{jobqueue.describe(j)}: {j.get('state')}")
        return 0 if j else 1
    if args.action == "log":
        j = jobqueue.get(args.job) if args.job else None
        if j is None:
            print("queue log needs a job id (see `explainer2 queue`)")
            return 1
        print(jobqueue._tail(j.get("log"), n=args.lines))
        return 0
    print(jobqueue.status_text())
    return 0


def cmd_wait(args):
    """Block cheaply until a queued job finishes. 0 = done, 75 = still running."""
    job = jobqueue.get(args.job)
    if job is None:                       # allow a project dir in place of a job id
        try:
            want = jobqueue.resolve(args.job)
        except OSError:
            want = None
        cands = [j for j in jobqueue.jobs() if j.get("project") == want]
        active = [j for j in cands if j.get("state") in jobqueue.ACTIVE]
        cands = active or cands
        if not cands:
            print(f"no job matches {args.job!r} (see `explainer2 queue`)")
            return 1
        job = sorted(cands, key=lambda j: j["id"])[-1]
    return jobqueue.wait(job["id"], timeout=args.timeout)


def cmd_submit(args):
    """Queue an arbitrary render or encode command (a Remotion still, an ffmpeg splice).
    It runs under launchd, holding the engine lock, exactly like a render."""
    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        print("submit needs a command after `--`, e.g.\n"
              "  explainer2 submit --label thumb --cwd remotion -- npx remotion still …")
        return 1
    if not jobqueue.enabled():
        print("the render queue is not installed on this machine (see tools/render_queue.py)")
        return 1
    label = args.label or Path(cmd[0]).name
    pre = ["--label", label] + (["--no-lock"] if args.no_lock else []) + ["--"]
    argv = [sys.executable, "-m", "explainer2.jobqueue", "exec-locked"] + pre + cmd
    cwd = str(Path(args.cwd).resolve()) if args.cwd else os.getcwd()
    return jobqueue.submit_and_wait(
        "cmd", argv, project=args.project, label=label, cwd=cwd, env=jobqueue.cli_env(),
        priority=args.priority, no_wait=args.no_wait,
        wait_secs=args.wait_secs or jobqueue.WAIT_DEFAULT_S)


def cmd_intel(args):
    from .intel import run as intel_run
    proj_dir = Path(args.project_dir).resolve()
    topic = args.topic
    if not topic:
        pj = proj_dir / "project.json"
        if pj.exists():
            topic = json.loads(pj.read_text()).get("title")
    if not topic:
        print("no topic: pass --topic or scaffold the project with a --title")
        return 1
    queries = [q.strip() for q in args.queries.split(";")] if args.queries else None
    print(json.dumps(intel_run.run(proj_dir, topic, queries=queries,
                                   max_finalists=args.max_finalists,
                                   per_query=args.per_query), indent=2))


def cmd_ingest(args):
    proj = Project.load(args.project_dir)
    if args.pdf:
        print(json.dumps(ingest.ingest_pdf(proj, args.pdf, pages=args.pages), indent=2))
    elif args.url:
        print(json.dumps(ingest.ingest_url(proj, args.url, full_page=args.full_page), indent=2))
    else:
        print("provide --pdf <path> or --url <url>")
        return 1


VALIDATE_NOT_OK = 3     # the check RAN and the verdict is not ok (1 stays "could not run")


def cmd_validate(args):
    """Exit 0 when the manifest is a complete handoff contract, 3 when it is not.

    Until 2026-10-01 this printed {"ok": false} and exited 0, so no caller could gate
    on it. The verdict is still written to work/validate.json for the publish run to
    read; phase1_render.py treats 3 as "verdict recorded" rather than as a render
    failure, because re-rendering cannot change it."""
    out = validate.run(Project.load(args.project_dir), pre_upload=args.pre_upload)
    print(json.dumps(out, indent=2))
    return 0 if out.get("ok") else VALIDATE_NOT_OK


def cmd_handoff(args):
    print(json.dumps(handoff.run(Project.load(args.project_dir)), indent=2))


def cmd_deckcheck(args):
    """Everything about a deck that can be known before anyone records it (deckcheck.py).
    Renders nothing. Exit 0 = pass, 1 = problems: do not open the booth."""
    from . import deckcheck
    out = deckcheck.run(Project.load(args.project_dir))
    print(json.dumps(out, indent=2) if args.json else deckcheck.report(out))
    return 0 if out["ok"] else 1


def cmd_record(args):
    from . import recorder
    print(json.dumps(recorder.run(Project.load(args.project_dir), open_browser=not args.no_open), indent=2))


def cmd_book(args):
    """Audiobook booth (docs/audiobook-booth.md)."""
    from .audiobook import booth
    from .audiobook.project import Book
    if args.action == "init":
        if not args.script:
            raise SystemExit("book init needs --script <audiobook script.json>")
        b = Book.init(args.book_dir, args.script)
        print(f"book ready: {b.root} ({len(b.sections())} sections)")
    elif args.action == "record":
        if args.detach:
            booth.detach(args.book_dir, open_browser=not args.no_open)
        else:
            booth.run(args.book_dir, open_browser=not args.no_open)
    elif args.action in ("flag", "flags", "unflag"):
        from .audiobook import flags
        b = Book(args.book_dir)
        if args.action == "flag":
            if not args.section:
                raise SystemExit("book flag needs --section")
            try:
                f = flags.add(b, args.section, text=args.text, at=args.at, heard=args.heard,
                              note=args.note, by=args.by)
            except ValueError as e:
                raise SystemExit(f"not flagged: {e}")
            print(json.dumps(f, indent=2, ensure_ascii=False))
        elif args.action == "unflag":
            if not (args.section and args.flag):
                raise SystemExit("book unflag needs --section and --flag")
            print("cleared" if flags.clear(b, args.section, args.flag) else "no open flag with that id")
        else:
            for s in ([args.section] if args.section else [x["id"] for x in b.sections()]):
                for f in flags.resolve(b, s, include_closed=args.all):
                    where = "not in the recording" if f["t0"] is None else f"{int(f['t0'] // 60)}:{f['t0'] % 60:04.1f}"
                    print(f"{f['id']:<12} {f.get('status', 'open'):<6} {f['passage']:<10} {where:<22} "
                          f"{f['text']!r}" + (f"  heard {f['heard']!r}" if f.get("heard") else "")
                          + (f"  ({f['note']})" if f.get("note") else ""))
    elif args.action == "status":
        b = Book(args.book_dir)
        for s in booth.summary(b):
            print(f"{s['id']:<10} {s['state']:<12} {s['dur']:>8.1f}s  {s['title']}"
                  + ("  [script changed since recording]" if s["stale"] else ""))


def cmd_adlib(args):
    proj = Project.load(args.project_dir)
    if jobqueue.should_route():           # mlx-whisper over every take: a model load
        return _route(args, "adlib")
    from .media import adlib
    if args.unchecked:
        print(json.dumps(adlib.run_unchecked(proj), indent=2))
    else:
        print(json.dumps(adlib.run(proj, apply=args.apply), indent=2))


def cmd_shorts(args):
    # Admission gate FIRST, before `shorts` (and through it torch) is imported:
    # a refused job must cost nothing. See renderlock.py "job admission control"
    # for the 2026-08-26 incident this exists to prevent — a forked Claude session
    # launched two `shorts` jobs per module from each half, and the two on the same
    # module rendered the identical cut twice while four torch heaps sat resident.
    # Refuse rather than queue: a waiting process still holds everything it has
    # already imported, which is the cost we are trying not to pay.
    # wait=False: an interactive/ad-hoc shorts run should say so and stop rather
    # than sit in a queue. Unattended callers that must not drop a run pass
    # wait=True (daily_beats does).
    # Same text guard as cmd_media, which now also checks the Shorts hook/outro takes
    # against shorts/plan.json (scriptguard._check_shorts). A standalone `shorts` run
    # after `media` must not be the way a rewritten hook ships over its old audio.
    proj = Project.load(args.project_dir)
    try:
        scriptguard.enforce(proj, log=lambda m: _log(proj, m))
    except scriptguard.StaleScriptError as e:
        print(json.dumps({"blocked": "stale_script", "reason": e.report["reason"],
                          "stale_segments": e.report["stale"],
                          "blocked_file": str(scriptguard.blocked_path(proj))}, indent=2))
        return 1
    if jobqueue.should_route():
        return _route(args, "shorts")
    # Canonical path, so `projects/X` and its resolved spelling take the SAME admission
    # lock. Keyed on the string as typed, the duplicate-shorts gate could be walked past
    # by spelling the project a second way (projects/ is a symlink).
    pdir = jobqueue.resolve(args.project_dir)
    # Under the queue runner a job WAITS for an admission slot: it was queued on purpose
    # and dropping it loses the work. A hand-run job outside the queue still refuses.
    claim = renderlock.claim_job(pdir, kind="shorts",
                                 wait=bool(os.environ.get("EXPLAINER_QUEUE_RUNNER")))
    if claim is None:
        return 1
    # Same trap as cmd_media: a killed shorts job must take its remotion/chrome tree
    # down with it, or the tree keeps rendering under init.
    childproc.on_terminate(lambda: renderlock.release_job(claim))
    childproc.install_handlers(log=print)
    try:
        from . import shorts
        try:
            res = shorts.run(pdir, plan_path=args.plan, only=args.only_slug, engine=args.engine)
        except timelineguard.StaleTimelineError as e:
            print(json.dumps({"blocked": "stale_timeline", "reason": e.report["reason"],
                              "fix": "explainer2 render <dir> --only narrate,align,render,manifest,qa, "
                                     "then cut the Shorts"}, indent=2))
            return 1
        print(json.dumps(res, indent=2))
        failed = [slug for slug, r in res.items() if r.get("failed")]
        if failed:
            print(f"shorts: {len(failed)} of {len(res)} cut(s) FAILED: {', '.join(failed)}")
            return 1
    finally:
        renderlock.release_job(claim)
    return 0


def cmd_assets(args):
    from . import stockassist
    print(json.dumps(stockassist.run(Project.load(args.project_dir), args.action,
                                     slide=args.slide), indent=2))


def cmd_stills(args):
    proj = Project.load(args.project_dir)
    print(json.dumps(stills.run(proj, aspect=args.aspect, engine=args.engine), indent=2))


def cmd_promote(args):
    from . import promote
    print(json.dumps(promote.run(args.projects_dir, args.action, video=args.video,
                                 short=args.short, record=args.record,
                                 plan=args.plan, fire=args.fire), indent=2))


def cmd_publish(args):
    from . import publish
    # An aborted publish exits 1. It used to print {"aborted": true} and exit 0, which
    # reads as success to anything that checks the exit code.
    if args.set_privacy:
        out = publish.set_privacy(video_id=args.video_id, project_dir=args.project_dir,
                                  channel=args.channel, privacy=args.set_privacy,
                                  when=args.when)
        print(json.dumps(out, indent=2))
        return 1 if out.get("aborted") else 0
    if args.set_thumbnail:
        out = publish.set_thumbnail(video_id=args.video_id, project_dir=args.project_dir,
                                    channel=args.channel, thumb=args.thumb)
        print(json.dumps(out, indent=2))
        return 1 if out.get("aborted") else 0
    if args.set_title:
        if not args.project_dir and not (args.video_id and args.channel):
            print("--set-title needs a project_dir, or --video-id with --channel")
            return 1
        out = publish.set_title(args.project_dir, args.set_title, fire=args.fire,
                                channel=args.channel, reason=args.reason or "",
                                video_id=None if args.project_dir else args.video_id)
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 1 if out.get("aborted") else 0
    if not args.authorize and not args.project_dir:
        print("publish needs a project_dir (or --authorize --channel <key>, or --set-privacy)")
        return 1
    out = publish.run(args.project_dir, fire=args.fire, privacy=args.privacy,
                      when=args.when, channel=args.channel,
                      do_authorize=args.authorize, force_rebind=args.force_rebind,
                      reupload=args.reupload)
    print(json.dumps(out, indent=2))
    return 1 if out.get("aborted") else 0


def cmd_substack(args):
    from . import substack
    out = substack.run(args.project_dir, fire=args.fire, youtube_url=args.youtube_url,
                       tags=args.tag or None, redraft=args.redraft,
                       allow_new_tags=args.allow_new_tags)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 1 if out.get("aborted") else 0


def cmd_content(args):
    from . import contentdb
    if args.action == "substack":
        out = contentdb.match_substack(write=args.write)
        if args.write:
            out["sync"] = contentdb.sync()
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return 0
    if args.action == "sync":
        print(json.dumps(contentdb.sync(), indent=2))
        return 0
    if not contentdb.DB.exists():
        contentdb.sync()
    if args.action == "search":
        if not args.query:
            print("content search needs a query, e.g. content search tokenization")
            return 1
        for r in contentdb.search(" ".join(args.query), limit=args.limit):
            label = f"#{r['number']:<3}" if r["number"] else r["ref"]
            print(f"{label} {r['title']}\n     {r['youtube_url'] or '(not on YouTube)'}"
                  f"  substack: {r['substack_status']}\n     {r['hit']}")
        return 0
    if args.action == "show":
        if not args.query:
            print("content show needs a video number or a series episode, e.g. content show 81"
                  " or content show MedDevice_Cyber_Guide/module-05")
            return 1
        out = contentdb.show(args.query[0])
        print(json.dumps(out, indent=2, ensure_ascii=False) if out else "no such video")
        return 0 if out else 1
    for r in contentdb.status():
        label = f"#{r['number']:<3}" if r["number"] else r["ref"]
        print(f"{label} {'video' if r['produced'] else '     '} "
              f"{'YT' if r['youtube'] else '  '} substack:{r['substack_status']:<9} "
              f"{'LI' if r['linkedin'] else '  '} {(r['title'] or '')[:70]}")
    return 0


def cmd_talktime(args):
    tag, library = args.tag, args.library
    if args.brand and not (tag and library):
        _, bdata = brand.resolve(args.brand)
        tt = (bdata or {}).get("talk_time", {}) if bdata else {}
        tag = tag or tt.get("tag")
        library = library or tt.get("library")
    topics = [t.strip() for t in args.topics.split(",")] if args.topics else None
    try:
        print(talktime.run(library=library, tag=tag, topics=topics))
    except FileNotFoundError as e:
        print(e)
        return 1


def cmd_learn(args):
    from . import learn
    if args.action == "refresh":
        return learn.refresh(args.projects_dir)
    if args.action == "retention":
        return learn.retention(args.projects_dir)
    if args.action == "articles":
        return learn.articles(args.projects_dir)
    if args.action == "shorts":
        return learn.shorts(args.projects_dir)
    if args.action == "ingest":
        if not args.csv:
            print("ingest needs --csv <YouTube Studio content export>")
            return 1
        return learn.ingest(args.csv)
    return learn.report()


def cmd_wiki(args):
    if args.kind == "source":
        path = wiki.add_node(args.root, "source", args.name, args.body or args.name,
                             topic=args.topic, ref=args.ref)
    else:
        # Facts follow references/research-wiki.md: topic-scoped under
        # explainer-content/research/, not the project-local wiki/ tree.
        try:
            path = wiki.add_claim(args.research_root, args.topic, args.name, args.body,
                                  status=args.status, source=args.source, url=args.url,
                                  source_date=args.source_date, tier=args.tier)
        except ValueError as e:
            print(f"wiki fact: {e}")
            return 1
    print(json.dumps({"node": path}))


def main(argv=None):
    p = argparse.ArgumentParser(prog="explainer2")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scaffold", help="create a project dir + project.json")
    s.add_argument("slug", help="slug WITHOUT a number; the canonical number is auto-assigned "
                               "from projects/ (highest + 1). A leading number is stripped if present.")
    s.add_argument("--number", type=int, default=None,
                   help="force a specific canonical number (default: auto = highest in projects/ + 1)")
    s.add_argument("--force", action="store_true",
                   help="allow a duplicate canonical number, AND scaffold over a directory that "
                        "already holds a finished episode (README.md / render_complete.json / "
                        "uploads.json / handoff.json). Both are refusals by default.")
    s.add_argument("--title", default=None)
    s.add_argument("--outdir", default="projects")
    s.add_argument("--aspect", default="9:16", choices=list(ASPECTS))
    s.add_argument("--fps", type=int, default=30)
    s.add_argument("--voice", default="af_heart", help="Kokoro voice (when voice-source=kokoro)")
    s.add_argument("--voice-source", default="kokoro", choices=["kokoro", "operator"], dest="voice_source",
                   help="kokoro = local TTS; operator = your recorded voiceover (`explainer record`)")
    s.add_argument("--content-type", default=None, choices=list(contenttypes.CONTENT_TYPES),
                   dest="content_type",
                   help="canonical content type (contenttypes.py); default: inferred from the "
                        "primary aspect (16:9 = deepdive, else short)")
    s.add_argument("--series", default=None,
                   help="masterclass only: series slug (e.g. iso-14971); groups the episodes")
    s.add_argument("--series-title", default=None, dest="series_title",
                   help="masterclass only: the public series title (e.g. \"The Operator's Guide to ISO 14971\")")
    s.add_argument("--episode", type=int, default=None,
                   help="masterclass only: episode number within the series (1-based)")
    s.add_argument("--episodes-total", type=int, default=None, dest="episodes_total",
                   help="masterclass only: planned episode count (optional; from the series outline)")
    s.add_argument("--distribution", default="youtube", choices=list(contenttypes.DISTRIBUTIONS),
                   help="masterclass only: youtube = free, branded \"The Operator's Guide\"; "
                        "paywalled = paid, branded \"Masterclass\" (2026-07-05 naming rule)")
    s.add_argument("--promotes", default=None,
                   help="promo only: the ONE offer this video sells (e.g. \"Plan to Market cohort, "
                        "Sept 2026\"); recorded in project.json + manifest")
    s.add_argument("--theme", default="midnight", choices=list(themes.THEMES))
    s.add_argument("--platform", default=None, choices=list(presets.PLATFORMS),
                   help="sets aspect + safe-zone (+ min length) from a platform preset")
    s.add_argument("--aspects", default=None, help="comma list to render simultaneously, e.g. '9:16,1:1'")
    s.add_argument("--min-length", type=int, default=None, dest="min_length",
                   help="minimum playback seconds (sets manifest length_warning if unmet)")
    s.add_argument("--max-length", type=int, default=None, dest="max_length",
                   help="playback ceiling in seconds; the render must come in UNDER it "
                        "(e.g. 180 for the Shorts wall). Fails validate if not.")
    s.add_argument("--music", default=None,
                   help="background music path (default: the channel's own bed, resolved from --theme)")
    s.add_argument("--music-gain", type=float, default=None, dest="music_gain",
                   help="music bed gain (default: the channel's own gain, resolved from --theme)")
    s.add_argument("--no-music", action="store_true", dest="no_music",
                   help="scaffold without a music bed")
    s.add_argument("--brand", default=None,
                   help="brand slug (e.g. ACME); adds watermark + auto CTA end slide from the brand library")
    s.add_argument("--cta", default=None,
                   help="CTA variant name from the brand's cta_library.json (else the library default / brand.json cta)")
    s.add_argument("--no-cta", action="store_true", dest="no_cta",
                   help="keep the brand watermark but DON'T auto-append a CTA slide/narration "
                        "(for deep-dive act sub-segments — the CTA is the film's closing segment)")
    s.set_defaults(func=cmd_scaffold)

    c = sub.add_parser("catalog", help="derive the canonical project count + next number from projects/ (source of truth)")
    c.add_argument("--outdir", default="projects")
    c.add_argument("--write", action="store_true", help="refresh the counter line in channel/CATALOG.md")
    c.set_defaults(func=cmd_catalog)

    m = sub.add_parser("media", help="run the pure-Python media pipeline on a project dir")
    m.add_argument("project_dir")
    m.add_argument("--only", default=None, help="comma list: narrate,align,deck,render,mux,manifest")
    m.add_argument("--engine", default="remotion", choices=["deck", "remotion"],
                   help="remotion = motion-graphics engine (DEFAULT, skips deck/mux); deck = JS deck engine (fallback)")
    m.add_argument("--recheck", action="store_true",
                   help="run the script/audio staleness guard ONLY and exit (0 clean, 1 blocked); "
                        "renders nothing. Clears a resolved BLOCKED.md.")
    m.add_argument("--allow-stale-script", action="store_true", dest="allow_stale_script",
                   help="render even though the recorded audio disagrees with script.json "
                        "(same as EXPLAINER_ALLOW_STALE_SCRIPT=1). Logged loudly; the video "
                        "will say something other than what the script says.")
    m.add_argument("--allow-stale-timeline", action="store_true", dest="allow_stale_timeline",
                   help="render even though a take was re-recorded since the last align "
                        "(same as EXPLAINER_ALLOW_STALE_TIMELINE=1). Logged loudly; slides "
                        "and captions will drift out of sync with the narration.")
    m.set_defaults(func=cmd_media)

    def _wait_flags(sp):
        """From a Claude session a heavy verb is queued, then waited on. These tune the wait."""
        sp.add_argument("--no-wait", action="store_true", dest="no_wait",
                        help="when run from a session: queue the job and return at once")
        sp.add_argument("--wait-secs", type=int, default=None, dest="wait_secs",
                        help=f"when run from a session: how long to wait for the queued job "
                             f"(default {jobqueue.WAIT_DEFAULT_S}; exit 75 = still running, "
                             f"re-issue `explainer2 wait <id>`)")
    _wait_flags(m)

    rn = sub.add_parser("render", help="QUEUE render→mux→manifest→qa. The job runs under launchd, "
                                       "outside the session, one render at a time on this Mac")
    rn.add_argument("project_dir")
    rn.add_argument("--only", default=None,
                    help=f"stage list to run (default: {renderlock.DEFAULT_STAGES}). After a "
                         f"re-record use narrate,align,render,manifest,qa")
    rn.add_argument("--engine", default="remotion", choices=["deck", "remotion"],
                    help="remotion = motion-graphics engine (DEFAULT, motion-playbook.md); deck = JS deck engine (fallback)")
    rn.add_argument("--wait", action="store_true",
                    help="wait for the queued render instead of returning at once")
    rn.add_argument("--wait-secs", type=int, default=None, dest="wait_secs",
                    help=f"with --wait: seconds to wait (default {jobqueue.WAIT_DEFAULT_S}); "
                         f"exit 75 = still running")
    rn.set_defaults(func=cmd_render)

    rs = sub.add_parser("render-status", help="the render queue, the engine lock, and who is waiting on it")
    rs.set_defaults(func=cmd_render_status)

    qu = sub.add_parser("queue", help="show the render queue; `queue cancel <id>`; `queue log <id>`")
    qu.add_argument("action", nargs="?", default="status", choices=["status", "cancel", "log"])
    qu.add_argument("job", nargs="?", default=None)
    qu.add_argument("--lines", type=int, default=60, help="queue log: lines to show")
    qu.set_defaults(func=cmd_queue)

    wt = sub.add_parser("wait", help="block cheaply until a queued job finishes "
                                     "(0 done, 75 still running: re-issue)")
    wt.add_argument("job", help="job id from `explainer2 queue`, or a project dir (its newest job)")
    wt.add_argument("--timeout", type=int, default=jobqueue.WAIT_DEFAULT_S)
    wt.set_defaults(func=cmd_wait)

    sb = sub.add_parser("submit", help="queue an ad-hoc render or encode command: "
                                       "`explainer2 submit --label x -- npx remotion still …`")
    sb.add_argument("--label", default=None, help="short name shown in the queue")
    sb.add_argument("--cwd", default=None, help="directory to run the command in (default: here)")
    sb.add_argument("--project", default=None, help="project dir this job belongs to (optional)")
    sb.add_argument("--priority", type=int, default=None)
    sb.add_argument("--no-lock", action="store_true", dest="no_lock",
                    help="do not take the engine lock (only for work that neither encodes nor "
                         "launches a browser)")
    sb.add_argument("--no-wait", action="store_true", dest="no_wait")
    sb.add_argument("--wait-secs", type=int, default=None, dest="wait_secs")
    sb.add_argument("command", nargs=argparse.REMAINDER, help="-- <command and its arguments>")
    sb.set_defaults(func=cmd_submit)

    for st in STAGE_MAP:
        if st == "render":
            continue  # 'render' is the queued launcher above; inline stage = `media --only render`
        hlp = f"run only the {st} stage"
        if st == "deck":    # its file passed for a Remotion video's source (deck-playbook §5)
            hlp = ("--engine deck projects only: build the legacy deck/index.html, which "
                   "the Remotion render never reads")
        sp = sub.add_parser(st, help=hlp)
        sp.add_argument("project_dir")
        if st in jobqueue.HEAVY_STAGES:
            _wait_flags(sp)
        if st == "manifest":    # it records the engine, so it takes media's flag and default
            sp.add_argument("--engine", default="remotion", choices=["deck", "remotion"],
                            help="the engine that rendered the video (DEFAULT remotion)")
        sp.set_defaults(func=cmd_stage, stage=st)

    it = sub.add_parser("intel", help="YouTube competitive intelligence sweep → intel/intel.json (no API key; yt-dlp)")
    it.add_argument("project_dir")
    it.add_argument("--topic", default=None, help="topic to research (default: project.json title)")
    it.add_argument("--queries", default=None,
                    help="semicolon-separated search queries (default: auto-derived from topic; "
                         "the /explainer2 skill usually supplies richer ones)")
    it.add_argument("--max-finalists", type=int, default=12, dest="max_finalists")
    it.add_argument("--per-query", type=int, default=15, dest="per_query")
    it.set_defaults(func=cmd_intel)

    ing = sub.add_parser("ingest", help="ingest source material (PDF/URL) into sources/")
    ing.add_argument("project_dir")
    ing.add_argument("--pdf", default=None, help="path to a PDF to ingest")
    ing.add_argument("--url", default=None, help="URL to screenshot + extract")
    ing.add_argument("--pages", default=None, help="PDF pages to render, e.g. '1-3,5' (default first 4)")
    ing.add_argument("--full-page", action="store_true", help="full-page URL screenshot")
    ing.set_defaults(func=cmd_ingest)

    rc = sub.add_parser("record", help="launch the integrated voiceover recorder (browser teleprompter)")
    rc.add_argument("project_dir")
    rc.add_argument("--no-open", action="store_true", help="don't auto-open the browser")
    rc.set_defaults(func=cmd_record)

    bk = sub.add_parser("book", help="audiobook booth: init a book project, record chapters with "
                                     "punch-and-roll, show status (docs/audiobook-booth.md)")
    bk.add_argument("action", choices=["init", "record", "status", "flag", "flags", "unflag"])
    bk.add_argument("book_dir")
    bk.add_argument("--script", help="init: the audiobook script JSON (sections -> passages)")
    bk.add_argument("--detach", action="store_true", help="record: run detached under caffeinate")
    bk.add_argument("--no-open", action="store_true", help="record: don't open the browser")
    bk.add_argument("--section", help="flag/flags/unflag: section id, e.g. INTRO")
    bk.add_argument("--text", help="flag: the script words to mark for a listen")
    bk.add_argument("--at", help="flag: time in the section's recording, m:ss or seconds")
    bk.add_argument("--heard", help="flag: what the transcript heard instead")
    bk.add_argument("--note", help="flag: why it is worth a listen")
    bk.add_argument("--by", help="flag: who flagged it")
    bk.add_argument("--flag", help="unflag: the flag id, e.g. INTRO-f1")
    bk.add_argument("--all", action="store_true", help="flags: include cleared flags")
    bk.set_defaults(func=cmd_book)

    ad = sub.add_parser("adlib", help="FALLBACK drift check: the booth now ASR-checks takes live and writes "
                                      "work/adlib_report.json at Finish; run this only when that report is "
                                      "missing or has 'unchecked' segments (--unchecked transcribes only "
                                      "those and keeps the rest of the report). --apply rewrites drifted "
                                      "segment text to raw ASR (normally avoid)")
    ad.add_argument("project_dir")
    ad_mode = ad.add_mutually_exclusive_group()
    ad_mode.add_argument("--apply", action="store_true")
    ad_mode.add_argument("--unchecked", action="store_true",
                         help="check only the takes the report has no verdict for")
    _wait_flags(ad)
    ad.set_defaults(func=cmd_adlib)

    sh = sub.add_parser("shorts", help="cut 9:16 Shorts from a finished deep dive per shorts/plan.json (reuses operator narration)")
    sh.add_argument("project_dir")
    sh.add_argument("--plan", default=None, help="path to plan.json (default <project>/shorts/plan.json)")
    sh.add_argument("--only", default=None, dest="only_slug", help="render just one cut by slug")
    sh.add_argument("--engine", default="remotion", choices=["deck", "remotion"],
                    help="remotion = the motion-graphics engine (DEFAULT, motion-playbook.md); deck = the JS deck engine (fallback)")
    _wait_flags(sh)
    sh.set_defaults(func=cmd_shorts)

    ass = sub.add_parser("assets", help="Adobe Stock assist: open suggested searches / ingest the inbox / status")
    ass.add_argument("project_dir")
    ass.add_argument("action", choices=["open", "ingest", "status"])
    ass.add_argument("--slide", default=None, help="limit `open` to one slide id (e.g. s21)")
    ass.set_defaults(func=cmd_assets)

    pr = sub.add_parser("promote", help="pick the next produced video + Short to re-share "
                                        "(rotation: never-promoted first, then least-recent) and "
                                        "track promotions in the global ledger")
    pr.add_argument("action", choices=["select", "status", "log", "report", "post"])
    pr.add_argument("--projects-dir", default="projects", dest="projects_dir",
                    help="projects root (default: projects); the ledger sits beside it")
    pr.add_argument("--video", default=None, help="override video selection by folder slug")
    pr.add_argument("--short", default=None, help="override short selection by slug")
    pr.add_argument("--record", default=None, help="path to a JSON promotion record (for `log`)")
    pr.add_argument("--plan", default=None, help="path to a promotion plan JSON (for `post`)")
    pr.add_argument("--fire", action="store_true",
                    help="actually publish (default is a dry-run preview of the Blotato payloads)")
    pr.set_defaults(func=cmd_promote)

    pub = sub.add_parser("publish", help="hybrid YouTube upload of the PRIMARY video via the "
                         "operator's own OAuth (dry-run default; --fire to upload). API sets "
                         "file+metadata+thumbnail+playlist+schedule; prints a Chrome checklist for "
                         "the API-blind steps (end screen, pinned comment, 'AI use' disclosure)")
    pub.add_argument("project_dir", nargs="?", help="omit only with --authorize")
    pub.add_argument("--fire", action="store_true", help="actually upload (default: dry-run plan)")
    pub.add_argument("--privacy", choices=["public", "unlisted", "private"], default="unlisted",
                     help="visibility on --fire (default: unlisted for review; flip with --set-privacy public)")
    pub.add_argument("--when", help="RFC3339 UTC timestamp to schedule (forces private + publishAt)")
    pub.add_argument("--channel", default=None,
                     help="target channel KEY; overrides project.json 'youtube_channel' "
                          "(default: nemock). With --authorize, the key to bind.")
    pub.add_argument("--force-rebind", action="store_true", dest="force_rebind",
                     help="with --authorize: allow re-binding a channel key to a DIFFERENT channel "
                          "than it is currently bound to (default: abort + restore on mismatch, so an "
                          "accidental wrong-channel pick can't clobber a working binding)")
    pub.add_argument("--reupload", action="store_true",
                     help="with --fire: upload again even though meta.json already records a "
                          "youtube_url (default: refuse, so a re-run cannot post a duplicate)")
    pub.add_argument("--authorize", action="store_true",
                     help="one-time: run OAuth consent for --channel <key>, bind its token + "
                          "record the channel in the registry (pick the right channel on Google's screen)")
    pub.add_argument("--set-privacy", choices=["public", "unlisted", "private"], default=None,
                     help="change privacy of an ALREADY-uploaded video (the 'validate unlisted, "
                          "then flip public' flip). Target via project_dir (uses its meta youtube_url) "
                          "or --video-id. Same channel guard as --fire.")
    pub.add_argument("--video-id", default=None,
                     help="explicit video id for --set-privacy (else read from the project's meta.json)")
    pub.add_argument("--set-thumbnail", action="store_true",
                     help="replace the thumbnail on an ALREADY-uploaded video (a revised thumbnail "
                          "otherwise stays local while the old one stays live). Uses the project's "
                          "meta thumbnails.a unless --thumb. Same channel guard as --fire.")
    pub.add_argument("--thumb", default=None,
                     help="explicit thumbnail path for --set-thumbnail (else meta.json thumbnails.a)")
    pub.add_argument("--set-title", default=None, metavar="TITLE",
                     help="retitle an ALREADY-published video (retitle pilot, 2026-12-19). Dry-run "
                          "shows old -> new and the live view count; add --fire to change it. Logs "
                          "to channel/learn/retitles.json and keeps the old title in meta.json "
                          "title_history. Same channel guard as --fire.")
    pub.add_argument("--reason", default=None,
                     help="with --set-title: one line on why, recorded in retitles.json")
    pub.set_defaults(func=cmd_publish)

    ss = sub.add_parser("substack", help="close-out: post package/article.md to Substack as a "
                        "DRAFT (title + dek subtitle, YouTube embed before the first subheading, "
                        "tags). Dry-run default; --fire creates the draft. Never publishes.")
    ss.add_argument("project_dir")
    ss.add_argument("--fire", action="store_true", help="create the draft (default: dry-run plan)")
    ss.add_argument("--youtube-url", default=None, dest="youtube_url",
                    help="video to embed (default: package/meta.json youtube_url)")
    ss.add_argument("--tag", action="append", default=[],
                    help="a Substack tag; repeat for more (default: article.md "
                         "front matter substack_tags)")
    ss.add_argument("--allow-new-tags", action="store_true", dest="allow_new_tags",
                    help="let a tag that is not on the publication yet be created")
    ss.add_argument("--redraft", action="store_true",
                    help="make a new draft even though meta.json already records one")
    ss.set_defaults(func=cmd_substack)

    ct = sub.add_parser("content", help="the content database (channel/content.db), an index of "
                        "every video project rebuilt from the project dirs: `sync`, `search "
                        "<words>`, `show <n or Series/module-NN>`, `status`, `substack [--write]` (match Substack "
                        "posts to videos and record them in meta.json)")
    ct.add_argument("action", choices=["sync", "search", "show", "status", "substack"])
    ct.add_argument("query", nargs="*", help="search words, or the video number for show")
    ct.add_argument("--limit", type=int, default=10, help="search: max results (default 10)")
    ct.add_argument("--write", action="store_true",
                    help="substack: record matches in meta.json and re-sync (default: report only)")
    ct.set_defaults(func=cmd_content)

    va = sub.add_parser("validate", help="check the manifest is a complete handoff contract")
    va.add_argument("project_dir")
    va.add_argument("--pre-upload", action="store_true", dest="pre_upload",
                    help="the check before `publish --fire`: skip package/article.md, which is "
                         "written after the upload (article-playbook §7)")
    va.set_defaults(func=cmd_validate)

    ho = sub.add_parser("handoff", help="emit per-platform blotato-ready post specs from the manifest")
    ho.add_argument("project_dir")
    ho.set_defaults(func=cmd_handoff)

    dc = sub.add_parser("deckcheck", help="PRE-BOOTH: check the deck before anyone records "
                                          "(empty slides, dropped fields, bad marks, projected "
                                          "length). Renders nothing. Exit 1 = do not open the booth")
    dc.add_argument("project_dir")
    dc.add_argument("--json", action="store_true")
    dc.set_defaults(func=cmd_deckcheck)

    stl = sub.add_parser("stills", help="export one PNG per slide from the rendered video (for repurposing)")
    stl.add_argument("project_dir")
    stl.add_argument("--aspect", default=None, choices=list(ASPECTS), help="aspect to capture (default: project primary)")
    # Same flag and default as `media`: phase1_render.py runs both without --engine, and the
    # stills must come from the engine that rendered the video, whatever else is on disk.
    stl.add_argument("--engine", default="remotion", choices=["deck", "remotion"],
                     help="the engine that rendered the video: remotion = frames from "
                          "video/explainer_<aspect>.mp4 (DEFAULT); deck = screenshots of "
                          "deck/index.html (fallback)")
    stl.set_defaults(func=cmd_stills)

    tt = sub.add_parser("talktime", help="surface the operator's talk-time takes (read-only) to write the script in their voice")
    tt.add_argument("--brand", default=None, help="brand slug; pulls talk_time.tag (+library) from brand.json")
    tt.add_argument("--tag", default=None, help="brand tag to filter by (e.g. brg, fwf); overrides --brand")
    tt.add_argument("--topics", default=None, help="comma list of topic keywords to narrow candidates")
    tt.add_argument("--library", default=None, help="override the talk-time library path")
    tt.set_defaults(func=cmd_talktime)

    ln = sub.add_parser("learn", help="channel feedback loop: snapshot published-video performance "
                                      "(yt-dlp public stats / YouTube Studio CSV) and report what's working")
    ln.add_argument("action", choices=["refresh", "ingest", "retention", "articles", "shorts",
                                       "report"],
                    help="retention = 0:30 / 1:00 audience retention from YouTube Analytics "
                         "(uses the publish token; run after refresh); articles = Substack "
                         "post stats; shorts = promote re-share reach per platform (Blotato)")
    ln.add_argument("--csv", default=None, help="YouTube Studio content export (for `ingest`)")
    ln.add_argument("--projects-dir", default=str(_REPO_ROOT / "projects"), dest="projects_dir",
                    help="projects root scanned for published meta.json files")
    ln.set_defaults(func=cmd_learn)

    wk = sub.add_parser("wiki", help="add a wiki node")
    wk.add_argument("kind", choices=["source", "fact"],
                    help="fact = a research-wiki claim node (references/research-wiki.md); "
                         "source = a Phase-1 project-local source node")
    wk.add_argument("name", help="fact: the claim_id, e.g. klarna-700-is-an-equivalence")
    wk.add_argument("--root", default=".", help="source nodes only: project-local wiki/ root")
    wk.add_argument("--research-root", dest="research_root",
                    default=str(_REPO_ROOT / "research"),
                    help="fact nodes only; defaults to explainer-content/research/ via the "
                         "repo symlink, so the node lands correctly from any cwd")
    wk.add_argument("--topic", default="",
                    help="fact: REQUIRED, the topic-slug directory the claim lives in")
    wk.add_argument("--body", default="")
    wk.add_argument("--ref", default="")
    wk.add_argument("--source", default="", help="human-readable source name")
    wk.add_argument("--url", default="", help="fact: the source URL")
    wk.add_argument("--source-date", dest="source_date", default="",
                    help="fact: date the SOURCE is dated (not today)")
    wk.add_argument("--tier", default="", choices=("",) + wiki.TIERS,
                    help="fact: REQUIRED. SECONDARY-SUMMARY means an outlet summarizing "
                         "another outlet, which is how a soft claim hardens into a fact")
    wk.add_argument("--status", default="",
                    help="fact: REQUIRED, must start with one of: "
                         + " | ".join(wiki.STATUS_PREFIXES))
    wk.set_defaults(func=cmd_wiki)

    args = p.parse_args(argv)
    args._argv = list(argv if argv is not None else sys.argv[1:])
    return args.func(args) or 0


if __name__ == "__main__":
    sys.exit(main())
