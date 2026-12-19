"""publish.py — hybrid YouTube publish for the PRIMARY long-form video.

The generation pipeline stops at the package (PRD boundary). `publish` is a
SEPARATE, operator-invoked step (like `promote`, but for the main video, not the
Shorts) that pushes the finished package to YouTube via the operator's OWN OAuth
against the official YouTube Data API v3 — no third-party SaaS, no per-token
billing, secrets stay local. A cut Short can go up the same way from its own cut dir
(content_type "short", no thumbnail over the API; its card goes up in Studio).

HYBRID: the API sets file + core metadata + ONE thumbnail + playlist + schedule.
It CANNOT do end screens or pinned comments (no public
endpoint) — so those print as a Chrome checklist.

MULTI-CHANNEL (the Blotato model, done locally):
  One Google account (nemock@gmail.com) owns several channels — Dave Saunders
  (@nemock), Waveform (@Waveform-fm), Circumvent, etc. There is NO reliable
  "active channel" over the API either, so we DON'T rely on one. Instead:
    * Each channel gets its OWN token file, bound to that channel at OAuth consent
      (you pick the channel on Google's screen). `publish --authorize <key>`.
    * A registry (~/.config/explainer2/channels.json) records each key's real
      channel id + title + handle, captured at authorize time.
    * Each project declares its target channel: project.json "youtube_channel"
      (falls back to --channel, else "nemock").
    * Before every upload the CHANNEL GUARD confirms the loaded token's real
      channel id == the registry id for that key, and ABORTS on mismatch.
  Net: the Binaural generator's projects target "waveform" and can never leak onto
  the main channel; FWF projects target "nemock" and never touch Waveform.

Dry-run by DEFAULT; --fire uploads. --fire defaults to privacyStatus=UNLISTED (operator
directive 2026-09-30: every upload lands unlisted for review; --when still forces
private + publishAt, and --privacy private remains available on request).
The google-api-python-client import is LAZY so dry-run needs no deps/creds.
"""
import json
import shutil
import time
from pathlib import Path

DEFAULT_CATEGORY_ID = "22"        # People & Blogs (override via meta "category_id")
THUMBNAIL_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_CHANNEL = "nemock"        # the FWF / Dave Saunders main channel
SCOPES = ["https://www.googleapis.com/auth/youtube"]


def _cfg_dir():
    p = Path.home() / ".config" / "explainer2"; p.mkdir(parents=True, exist_ok=True); return p

def _registry_path():   return _cfg_dir() / "channels.json"
def _token_path(key):   return _cfg_dir() / f"token_{key}.json"
def _client_secret():   return _cfg_dir() / "client_secret.json"

def load_registry():
    p = _registry_path()
    return json.loads(p.read_text()) if p.exists() else {}

def _save_registry(reg):
    _registry_path().write_text(json.dumps(reg, indent=2))


def resolve_channel(proj, explicit=None):
    """Which channel does this project publish to? explicit > project.json
    'youtube_channel' > default. Returns a channel KEY (e.g. 'waveform')."""
    if explicit:
        return explicit.lstrip("@")
    return (proj.data.get("youtube_channel") or DEFAULT_CHANNEL).lstrip("@")


def _meta(proj):
    p = proj.dir / "package" / "meta.json"
    if not p.exists():
        raise FileNotFoundError(f"no package/meta.json at {p} — run packaging first")
    return json.loads(p.read_text())


# ------------------------------------------------------------------ planning
def build_plan(proj, channel, privacy="unlisted", when=None):
    """Pure: derive the exact API payload + browser checklist. No network/deps."""
    meta = _meta(proj)
    reg = load_registry()
    chan = reg.get(channel)
    warnings, notes = [], []
    if not chan:
        warnings.append(f"channel '{channel}' not authorized yet — run "
                        f"`explainer2 publish --authorize --channel {channel}` before --fire")

    video_rel = meta.get("video", "video/explainer_16x9.mp4")
    video_path = (proj.dir / video_rel).resolve()
    if not video_path.exists():
        warnings.append(f"video file missing: {video_path}")

    title = meta.get("title") or (meta.get("titles_ranked") or [""])[0]
    title_ab = meta.get("title_ab") or []
    alt_title = title_ab[1] if len(title_ab) > 1 and title_ab[1] != title else None

    is_short = (proj.data or {}).get("content_type") == "short"
    thumbs = meta.get("thumbnails") or {}
    thumb_a, thumb_b = thumbs.get("a"), thumbs.get("b")
    thumb_a_path = (proj.dir / "package" / thumb_a).resolve() if thumb_a else None
    if thumb_a_path and thumb_a_path.exists():
        sz = thumb_a_path.stat().st_size
        if sz > THUMBNAIL_MAX_BYTES:
            notes.append(f"thumbnail A is {sz/1_048_576:.1f}MB (>2MB) — will be auto-compressed "
                         f"to a <2MB JPEG at upload")
    elif thumb_a:
        warnings.append(f"thumbnail A not found: {thumb_a_path}")
    elif is_short:
        # A Short's thumbnail can't be set over the API (it writes the 16:9 slot and Studio
        # still shows the Short blank), so a cut Short has no `thumbnails` key on purpose:
        # its vertical card goes up in Studio (thumbnail-playbook §10). Module 12 of the
        # Product Leadership series, 2026-10-18, was the first cut Short sent through here.
        notes.append("Short: no thumbnail over the API; upload its vertical card in Studio")
    else:
        # No `thumbnails` key at all. This used to fall through in SILENCE and ship a
        # video with YouTube's auto-generated frame, which is exactly what happened to
        # #55 on 2026-08-05: package/thumbnails/thumb_a.png existed and was never sent,
        # `warnings` came back empty, and nothing said so. A built thumbnail sitting on
        # disk unused is a defect, so say it out loud.
        built = (proj.dir / "package" / "thumbnails" / "thumb_a.png")
        warnings.append(
            "no `thumbnails` key in meta.json — uploading with NO custom thumbnail"
            + (f", even though {built.name} exists on disk. Add "
               '"thumbnails": {"a": "thumbnails/thumb_a.png", "b": "thumbnails/thumb_b.png"}'
               if built.exists() else ""))

    body = {
        "snippet": {
            "title": title,
            "description": meta.get("description", ""),
            "tags": meta.get("tags", []),
            "categoryId": str(meta.get("category_id", DEFAULT_CATEGORY_ID)),
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": bool(meta.get("made_for_kids", False)),
        },
    }
    if when:
        body["status"]["privacyStatus"] = "private"
        body["status"]["publishAt"] = when

    return {
        "project": proj.dir.name,
        "target_channel": {"key": channel,
                           "title": (chan or {}).get("title"),
                           "handle": (chan or {}).get("handle"),
                           "id": (chan or {}).get("id"),
                           "authorized": bool(chan)},
        "video_file": str(video_path),
        "api_will_set": {
            "title": title,
            "description_chars": len(meta.get("description", "")),
            "tags": meta.get("tags", []),
            "categoryId": body["snippet"]["categoryId"],
            "privacyStatus": body["status"]["privacyStatus"],
            "publishAt": body["status"].get("publishAt"),
            "madeForKids": body["status"]["selfDeclaredMadeForKids"],
            "playlist": _playlist_for(proj, meta, warnings),
            "thumbnail_A": str(thumb_a_path) if thumb_a_path else None,
        },
        "browser_todo": _browser_checklist(meta, thumb_b, alt_title, chan or {"handle": channel},
                                           is_short=is_short),
        "notes": notes,
        "warnings": warnings,
        "_body": body,
    }


#: A deep dive joins this playlist at upload. Standing operator rule since 2026-06-12
#: (SKILL.md 8, channel/CATALOG.md). Keyed on the EXPLICIT content_type so the six
#: unattended shows, which omit the field entirely, are never touched by this default.
_DEFAULT_PLAYLIST = {"deepdive": "Deep Dives", "masterclass": "Deep Dives"}


def _playlist_for(proj, meta, warnings):
    """The playlist the API adds the upload to.

    Was `meta.get("playlist")` alone, which made a standing rule depend on a hand-typed
    JSON key. It decayed exactly as that always does: #47 through #53 carry the key and
    #54 through #59 do not, so six consecutive deep dives were published without ever
    joining Deep Dives. The break is at #54, the session that was interrupted and also
    shipped a wrong upload order; the habit went with it and nothing noticed for six
    videos, because nothing was watching.

    meta still wins when it is set, including an explicit null to mean "no playlist".
    """
    if "playlist" in meta:
        return meta.get("playlist")
    ctype = (proj.data or {}).get("content_type", "") or ""
    default = _DEFAULT_PLAYLIST.get(ctype)
    if default:
        warnings.append(
            f"meta.json has no 'playlist' key; defaulting to '{default}' for content_type "
            f"'{ctype}' (standing rule 2026-06-12). Set \"playlist\": null in meta.json to "
            f"publish without one."
        )
    return default


def _browser_checklist(meta, thumb_b, alt_title, chan, is_short=False):
    handle = chan.get("handle") or "the target channel"
    todo = []
    if is_short:
        todo.append("SHORT THUMBNAIL: Studio > the Short > Details > Thumbnail > upload the parent "
                    "project's package/thumbnails/shorts/<slug>.jpg, set AI use in the same visit, "
                    "Save. Verify at i.ytimg.com/vi/<id>/sardefault.jpg (never hqdefault).")
    # A/B Test & Compare was RETIRED 2026-07-26 (the channel's per-video volume never
    # reaches significance, so it buys friction and not information) and re-confirmed
    # 2026-08-20. thumb_b is still built, but as a PROMO asset the operator uses by hand
    # for social/newsletter/LinkedIn — never as a test variant. This checklist kept
    # telling him to open Test & Compare on every upload for four weeks after the
    # decision, because the retirement was written into the playbook and nowhere else.
    if thumb_b:
        todo.append(f"THUMBNAIL B is built at package/{thumb_b} — a promo asset for social "
                    f"and the newsletter, to use at will. Do NOT open Test & Compare; A/B "
                    f"is retired.")
    if not is_short:                  # Shorts have no end screens
        todo.append("END SCREEN: add subscribe + a video element (Best for viewer) over the last ~20s.")
    pc = meta.get("pinned_comment")
    if pc:
        todo.append(f"PINNED COMMENT: VERIFY the active channel is {handle} (photo avatar, "
                    f"verified badge) before posting, then post + pin:\n    \"{pc}\"")
    todo.append("AI USE disclosure (REQUIRED — the API CANNOT set this and it is NOT "
                "auto-defaulted; it ships UNSET until you set it by hand): Studio > Details > "
                "'Show more' > 'AI use' (\"Was AI used to generate or edit your content...?\"; "
                "labeled 'Altered content' until Sept 2026) > actively select 'No', then Save. 'No' is correct "
                "for real operator voice + deterministic motion (an AI-assisted thumbnail does not "
                "count). TTS projects (synthetic voice): decide per YouTube's synthetic-content policy.")
    return todo


# ------------------------------------------------------------------ API layer (lazy)
def _flow_imports():
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        return InstalledAppFlow, Request, Credentials, build
    except ImportError as e:
        raise SystemExit(
            "publish --fire/--authorize needs the Google client libs. One-time:\n"
            "  ~/myenv/bin/pip install google-api-python-client google-auth-oauthlib\n"
            f"(import error: {e})")


def _service(key, interactive):
    """Authenticated Data API client for channel `key`. interactive=True runs the consent
    flow (used by --authorize); otherwise it only reuses/refreshes a cached token."""
    _, _, _, build = _flow_imports()
    return build("youtube", "v3", credentials=_credentials(key, interactive))


def analytics_service(key):
    """YouTube Analytics v2 client for channel `key`, on the same token as publish (its
    `youtube` scope covers Analytics). Used by `learn retention` (2026-11-27)."""
    _, _, _, build = _flow_imports()
    return build("youtubeAnalytics", "v2", credentials=_credentials(key, False))


def _credentials(key, interactive):
    InstalledAppFlow, Request, Credentials, build = _flow_imports()
    cs, tok = _client_secret(), _token_path(key)
    if not cs.exists():
        raise SystemExit(f"no OAuth client_secret at {cs} — create a Google Cloud OAuth "
                         f"client (Desktop), download it there.")
    creds = Credentials.from_authorized_user_file(str(tok), SCOPES) if tok.exists() else None
    if not creds or not creds.valid:
        refreshed = False
        if creds and creds.expired and creds.refresh_token:
            # A REVOKED (not merely expired) token raises here. Previously that aborted
            # --authorize too, so a revoked channel could never be re-authorized without
            # hand-deleting the token file. Fall through to fresh consent instead.
            try:
                creds.refresh(Request())
                refreshed = True
            except Exception as e:  # noqa: BLE001 — google.auth RefreshError et al
                if not interactive:
                    raise SystemExit(
                        f"channel '{key}' token is expired/revoked ({e}). Re-authorize:\n"
                        f"  explainer2 publish --authorize --channel {key}")
                creds = None
        if refreshed:
            pass
        elif interactive:
            creds = InstalledAppFlow.from_client_secrets_file(str(cs), SCOPES).run_local_server(port=0)
        else:
            raise SystemExit(f"channel '{key}' not authorized — run "
                             f"`explainer2 publish --authorize --channel {key}` first.")
        tok.write_text(creds.to_json())
    return creds


def _thumb_for_upload(path):
    """Return a path to a <2MB thumbnail. If `path` is already under the limit,
    return it unchanged; otherwise write a resized (<=1280x720, or <=1080x1920 for a
    vertical Shorts thumbnail) JPEG to the scratch dir, stepping quality down until it
    fits. Falls back to the original if Pillow isn't available (YouTube will then
    reject it — surfaced as a warning)."""
    p = Path(path)
    if p.stat().st_size <= THUMBNAIL_MAX_BYTES:
        return str(p), None
    try:
        from PIL import Image
    except ImportError:
        return str(p), "Pillow not installed; could not auto-compress thumbnail (>2MB)"
    img = Image.open(p).convert("RGB")
    img.thumbnail((1080, 1920) if img.height > img.width else (1280, 720))
    out = _cfg_dir() / f"_thumb_{p.stem}.jpg"
    for q in (90, 85, 80, 72, 65, 55):
        img.save(out, "JPEG", quality=q, optimize=True)
        if out.stat().st_size <= THUMBNAIL_MAX_BYTES:
            return str(out), None
    return str(out), f"thumbnail still {out.stat().st_size/1_048_576:.1f}MB after max compression"


def _video_id_from_meta(proj):
    """Pull the video id out of meta.json's youtube_url (youtu.be/<id> or watch?v=<id>)."""
    import re
    url = _meta(proj).get("youtube_url") or ""
    m = re.search(r"(?:youtu\.be/|[?&]v=)([A-Za-z0-9_-]{6,})", url)
    return m.group(1) if m else None


def set_privacy(video_id=None, project_dir=None, channel=None, privacy="private", when=None):
    """Change the privacy of an ALREADY-uploaded video (the 'validate unlisted, then
    flip public' pattern). Same channel guard as --fire: verifies the loaded token's
    real channel id against the registry before touching the video. Target the video
    by --video-id or by a project dir whose meta.json carries youtube_url."""
    from .project import Project
    proj = None
    if project_dir:
        proj = Project.load(project_dir)
        channel = channel or None
        key = resolve_channel(proj, explicit=channel)
        video_id = video_id or _video_id_from_meta(proj)
    else:
        key = (channel or DEFAULT_CHANNEL).lstrip("@")
    if not video_id:
        return {"aborted": True, "reason": "no video id (pass --video-id, or a project dir "
                "whose package/meta.json has youtube_url)"}
    reg = load_registry()
    if key not in reg:
        return {"aborted": True, "reason": f"channel '{key}' not authorized",
                "fix": f"explainer2 publish --authorize --channel {key}"}
    yt = _service(key, interactive=False)
    live = _channel_of(yt)
    if not live or live["id"] != reg[key]["id"]:
        return {"aborted": True, "reason": "channel guard: token no longer matches registry",
                "expected": reg[key], "got": live}
    cur = yt.videos().list(part="status", id=video_id).execute().get("items", [])
    if not cur:
        return {"aborted": True, "reason": f"video {video_id} not found on channel '{key}' "
                f"({live['title']}) — wrong channel or wrong id?"}
    old = cur[0]["status"]
    # send only writable status fields; publishAt only valid with privacyStatus=private
    status = {"privacyStatus": "private" if when else privacy}
    for f in ("selfDeclaredMadeForKids", "license", "embeddable", "publicStatsViewable"):
        if f in old:
            status[f] = old[f]
    if "selfDeclaredMadeForKids" not in status and "madeForKids" in old:
        status["selfDeclaredMadeForKids"] = old["madeForKids"]
    if when:
        status["publishAt"] = when
    yt.videos().update(part="status", body={"id": video_id, "status": status}).execute()
    return {"ok": True, "video_id": video_id, "channel": live,
            "privacyStatus": status["privacyStatus"], "publishAt": status.get("publishAt")}


def set_thumbnail(video_id=None, project_dir=None, channel=None, thumb=None):
    """Replace the thumbnail on an ALREADY-uploaded video. `run()` sets thumbnail A at
    upload time and there was no way back: a thumbnail revised afterwards stayed local
    while the old one stayed live (modules 3 and 4 of the Product Leadership series,
    2026-09-14). Same channel guard as --fire; same <2MB auto-compress as the upload
    path. Defaults to the project's meta.json `thumbnails.a`."""
    from .project import Project
    proj = None
    if project_dir:
        proj = Project.load(project_dir)
        key = resolve_channel(proj, explicit=channel or None)
        video_id = video_id or _video_id_from_meta(proj)
    else:
        key = (channel or DEFAULT_CHANNEL).lstrip("@")
    if not video_id:
        return {"aborted": True, "reason": "no video id (pass --video-id, or a project dir "
                "whose package/meta.json has youtube_url)"}
    if thumb:
        tp = Path(thumb)
    elif proj is not None:
        rel = (_meta(proj).get("thumbnails") or {}).get("a")
        if not rel:
            return {"aborted": True, "reason": "meta.json has no thumbnails.a; pass --thumb <path>"}
        tp = proj.dir / "package" / rel
    else:
        return {"aborted": True, "reason": "pass --thumb <path> when targeting by --video-id"}
    if not tp.exists():
        return {"aborted": True, "reason": f"thumbnail not found: {tp}"}
    reg = load_registry()
    if key not in reg:
        return {"aborted": True, "reason": f"channel '{key}' not authorized",
                "fix": f"explainer2 publish --authorize --channel {key}"}
    yt = _service(key, interactive=False)
    live = _channel_of(yt)
    if not live or live["id"] != reg[key]["id"]:
        return {"aborted": True, "reason": "channel guard: token no longer matches registry",
                "expected": reg[key], "got": live}
    cur = yt.videos().list(part="snippet", id=video_id).execute().get("items", [])
    if not cur:
        return {"aborted": True, "reason": f"video {video_id} not found on channel '{key}' "
                f"({live['title']}) — wrong channel or wrong id?"}
    upload_thumb, tw = _thumb_for_upload(str(tp))
    from googleapiclient.http import MediaFileUpload
    yt.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(upload_thumb)).execute()
    return {"ok": True, "video_id": video_id, "channel": live,
            "title": cur[0]["snippet"]["title"],
            "thumbnail": str(tp) + ("" if upload_thumb == str(tp) else " (auto-compressed)"),
            "warnings": [tw] if tw else []}


RETITLES = Path(__file__).resolve().parents[2] / "channel" / "learn" / "retitles.json"


def set_title(project_dir, title, fire=False, channel=None, reason="", video_id=None):
    """Retitle an ALREADY-published video (the retitle pilot, 2026-12-19). Dry-run unless
    `fire`: it reads the live title and view count and shows old -> new. With `fire` it
    rewrites only snippet.title (description, tags, category and language are sent back
    unchanged, because videos.update replaces the whole snippet), reads the video again
    to confirm, records the change in channel/learn/retitles.json with the view count at
    the moment of change (the pilot compares views/day 30 days either side), and updates
    package/meta.json, keeping the old title in `title_history`. Same channel guard as
    --set-privacy.

    Without a project (the Dailies are not explainer2 projects), pass `video_id` and
    `channel`; the change is logged to retitles.json only."""
    from .project import Project
    title = (title or "").strip()
    if not title:
        return {"aborted": True, "reason": "empty title"}
    if "<" in title or ">" in title:
        return {"aborted": True, "reason": "YouTube rejects angle brackets in titles"}
    if len(title) > 100:
        return {"aborted": True, "reason": f"title is {len(title)} characters; YouTube's limit is 100"}
    if project_dir:
        proj = Project.load(project_dir)
        key = resolve_channel(proj, explicit=channel or None)
        video_id = _video_id_from_meta(proj)
        if not video_id:
            return {"aborted": True, "reason": "package/meta.json has no youtube_url"}
    else:
        if not (video_id and channel):
            return {"aborted": True, "reason": "without a project_dir, give --video-id and --channel"}
        proj, key = None, channel
    reg = load_registry()
    if key not in reg:
        return {"aborted": True, "reason": f"channel '{key}' not authorized",
                "fix": f"explainer2 publish --authorize --channel {key}"}
    yt = _service(key, interactive=False)
    live = _channel_of(yt)
    if not live or live["id"] != reg[key]["id"]:
        return {"aborted": True, "reason": "channel guard: token no longer matches registry",
                "expected": reg[key], "got": live}
    cur = yt.videos().list(part="snippet,statistics", id=video_id).execute().get("items", [])
    if not cur:
        return {"aborted": True, "reason": f"video {video_id} not found on channel '{key}' "
                f"({live['title']}) — wrong channel or wrong id?"}
    snip, stats = cur[0]["snippet"], cur[0].get("statistics", {})
    if snip.get("channelId") != reg[key]["id"]:
        return {"aborted": True, "reason": f"video {video_id} belongs to another channel, not "
                f"'{key}' ({live['title']})", "video_channel": snip.get("channelTitle")}
    old = snip["title"]
    plan = {"video_id": video_id, "channel": live["title"], "old_title": old,
            "new_title": title, "old_chars": len(old), "new_chars": len(title),
            "views_now": int(stats.get("viewCount", 0)), "published": snip.get("publishedAt")}
    warnings = []
    # Same measure as validate: a series tag after " | " and a trailing part number
    # (the PM Guide convention, "<title> 5") don't count.
    import re
    core = re.sub(r"\s+\d{1,2}$", "", title.split(" | ")[0]).strip()
    if len(core) >= 60:
        warnings.append(f"new title is {len(core)} characters before any series tag; aim for "
                        f"under 60 (blueprint-playbook §7)")
    if old == title:
        return {"aborted": True, "reason": "the new title is the same as the live one", **plan}
    if not fire:
        return {"dry_run": True, **plan, "warnings": warnings,
                "next": "re-run with --fire to change the live title"}
    body = {k: snip[k] for k in ("title", "description", "tags", "categoryId",
                                 "defaultLanguage", "defaultAudioLanguage") if k in snip}
    body["title"] = title
    try:
        resp = yt.videos().update(part="snippet", body={"id": video_id, "snippet": body}).execute()
    except Exception as e:  # googleapiclient HttpError
        if "UPDATE_TITLE_NOT_ALLOWED_DURING_TEST_AND_COMPARE" in str(e):
            return {"aborted": True, "reason": "a Test & Compare is running on this video in "
                    "YouTube Studio; YouTube refuses title changes until it ends (the "
                    "operator's call)", **plan}
        raise
    if resp.get("snippet", {}).get("title") != title:
        return {"aborted": True, "reason": "YouTube's update reply does not carry the new title",
                "reply_title": resp.get("snippet", {}).get("title"), **plan}
    # The update's own reply is the confirmation. A read straight after it can still serve
    # the old title for several seconds (seen on the pilot's first video, 2026-12-19), so the
    # re-read is retried and a lagging read is a warning, not a failure.
    check = None
    for _ in range(6):
        check = yt.videos().list(part="snippet", id=video_id).execute()["items"][0]["snippet"]
        if check["title"] == title:
            break
        time.sleep(5)
    if check["title"] != title:
        warnings.append("YouTube accepted the update but a read 30 s later still shows the old "
                        "title; re-check with a dry run in a minute")
    elif check.get("description", "") != snip.get("description", "") or \
            check.get("tags") != snip.get("tags"):
        warnings.append("description or tags differ after the update; check the video in Studio")
    recorded = record_retitle(proj, video_id, old, title, plan["views_now"],
                              plan["published"], reason, channel=key)
    return {"ok": True, **plan, "warnings": warnings, "recorded": recorded}


def record_retitle(proj, video_id, old, title, views, published, reason, channel=None):
    """Log a retitle to channel/learn/retitles.json and update the project's meta.json,
    keeping the old title in `title_history`."""
    import datetime
    today = datetime.date.today().isoformat()
    ledger = json.loads(RETITLES.read_text()) if RETITLES.exists() else []
    ledger.append({"date": today, "project": proj.dir.name if proj else None,
                   "channel": channel, "video_id": video_id,
                   "old_title": old, "new_title": title, "views_at_change": views,
                   "published": published, "reason": reason})
    RETITLES.parent.mkdir(parents=True, exist_ok=True)
    RETITLES.write_text(json.dumps(ledger, indent=2, ensure_ascii=False) + "\n")
    if proj is None:
        return [str(RETITLES)]
    mp = proj.dir / "package" / "meta.json"
    meta = json.loads(mp.read_text())
    meta.setdefault("title_history", []).append({"title": old, "until": today})
    meta["title"] = title
    mp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    return [str(RETITLES), str(mp)]


def _backfill_meta(proj, url):
    """Close the loop: write youtube_url + posted date into package/meta.json,
    and replace the `<URL>` placeholders in linkedin.md with the live link.

    linkedin.md was added here 2026-08-05. SKILL 8c has always said to write a
    clear `<URL>` placeholder when the video isn't live yet and backfill it once
    it is — but the backfill was a step someone had to remember, and on #55 it was
    missed: the post was written, hashtagged, reviewed, and still carried four
    literal `<URL>` markers after upload. A placeholder only works if something
    replaces it, so the same call that knows the URL now does."""
    import datetime
    p = proj.dir / "package" / "meta.json"
    meta = json.loads(p.read_text())
    meta["youtube_url"] = url
    meta["posted"] = datetime.date.today().isoformat()
    # ensure_ascii=False + trailing newline, matching how every other operator-facing
    # JSON in this repo is written (recorder.py's plan/script, promote.py's ledger).
    # Bare json.dumps escaped the § in meta.json's own notes to § and dropped the
    # final newline, so every publish dirtied the diff with two changes nobody made.
    p.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n")
    touched = [str(p)]

    li = proj.dir / "package" / "linkedin.md"
    if li.exists():
        t = li.read_text()
        if "<URL>" in t:
            li.write_text(t.replace("`<URL>`", url).replace("<URL>", url))
            touched.append(str(li))
    return touched


def _channel_of(yt):
    resp = yt.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        return None
    c = items[0]
    return {"id": c["id"], "title": c["snippet"]["title"],
            "handle": c["snippet"].get("customUrl", "")}


def authorize(key, force_rebind=False):
    """Bind channel `key` to a token by running consent (pick the channel on Google's
    screen) and record its real id/title/handle in the registry.

    RE-BIND GUARD: if `key` is ALREADY bound to a different channel in the registry
    (i.e. you picked the wrong channel on Google's consent screen, or this key already
    belongs to another channel), abort WITHOUT changing anything — the prior token is
    restored and the registry is left untouched. This makes an accidental wrong-channel
    pick a no-op instead of silently clobbering a working binding. Pass
    force_rebind=True to intentionally move `key` to a new channel."""
    tok = _token_path(key)
    prior = load_registry().get(key)
    # Snapshot the working token so a wrong-channel consent can be fully reverted.
    backup = tok.with_name(tok.name + ".prev") if tok.exists() else None
    if backup:
        shutil.copy2(tok, backup)
    try:
        yt = _service(key, interactive=True)   # runs consent; (re)writes tok
        chan = _channel_of(yt)
    except Exception:
        if backup:
            shutil.move(str(backup), str(tok))
        raise
    if not chan:
        if backup:
            shutil.move(str(backup), str(tok))
        return {"ok": False, "reason": "no channel returned for this token (prior token restored)"}
    if prior and prior.get("id") != chan["id"] and not force_rebind:
        # Wrong-channel pick: revert the token, leave the registry alone, abort.
        if backup:
            shutil.move(str(backup), str(tok))
        else:
            tok.unlink(missing_ok=True)
        return {"ok": False, "aborted": True,
                "reason": (f"re-bind guard: '{key}' is already bound to {prior.get('title')} "
                           f"({prior.get('handle')}, id {prior.get('id')}), but you just consented as "
                           f"{chan['title']} ({chan.get('handle')}, id {chan['id']}). "
                           f"Nothing was changed and the prior token was restored."),
                "prior": prior, "consented_as": chan,
                "fix": (f"Re-run and pick {prior.get('title')} on Google's screen, "
                        f"or pass --force-rebind to intentionally move '{key}' to {chan['title']}.")}
    # Match, first-time bind, or an intentional forced re-bind: commit.
    if backup:
        backup.unlink(missing_ok=True)
    reg = load_registry(); reg[key] = chan; _save_registry(reg)
    return {"ok": True, "channel_key": key, "bound_to": chan,
            "token": str(_token_path(key)),
            "rebound_from": prior if (prior and prior.get("id") != chan["id"]) else None,
            "note": f"'{key}' now permanently targets {chan['title']} ({chan['handle']}). "
                    f"Set project.json \"youtube_channel\": \"{key}\" on projects for this channel."}


# ------------------------------------------------------------------ entry point
def run(project_dir=None, fire=False, privacy="unlisted", when=None,
        channel=None, do_authorize=False, force_rebind=False, reupload=False):
    # --authorize is project-independent
    if do_authorize:
        key = (channel or DEFAULT_CHANNEL).lstrip("@")
        return authorize(key, force_rebind=force_rebind)

    from .project import Project
    proj = Project.load(project_dir)
    key = resolve_channel(proj, explicit=channel)
    plan = build_plan(proj, key, privacy=privacy, when=when)

    if not fire:
        out = {k: v for k, v in plan.items() if k != "_body"}
        out["dry_run"] = True
        out["note"] = ("DRY RUN. Re-run with --fire to upload. --fire defaults to "
                       "privacyStatus=unlisted; flip it with --set-privacy public after review.")
        return out

    if plan["warnings"]:
        return {"aborted": True, "reason": "warnings present (fix or override)",
                "warnings": plan["warnings"]}

    # ALREADY-UPLOADED GUARD (2026-10-01). Nothing here used to look: a session that
    # re-ran --fire, or resumed after a crash between the upload and the write-back
    # below, uploaded the same video a second time. meta.json's youtube_url is written
    # the moment the upload returns (see below), so its presence means "this is live".
    already = (_meta(proj).get("youtube_url") or "").strip()
    if already and not reupload:
        return {"aborted": True, "reason": f"already uploaded: {already}",
                "fix": "to change it in place use --set-privacy / --set-thumbnail; to upload "
                       "a second copy on purpose pass --reupload"}

    reg = load_registry()
    if key not in reg:
        return {"aborted": True, "reason": f"channel '{key}' not authorized",
                "fix": f"explainer2 publish --authorize --channel {key}"}

    yt = _service(key, interactive=False)
    live = _channel_of(yt)
    # CHANNEL GUARD: exact channel-ID match against the registry — the hard stop.
    if not live or live["id"] != reg[key]["id"]:
        return {"aborted": True, "reason": "channel guard: token no longer matches registry",
                "expected": reg[key], "got": live,
                "fix": f"re-authorize: explainer2 publish --authorize --channel {key}"}

    from googleapiclient.http import MediaFileUpload
    media = MediaFileUpload(plan["video_file"], chunksize=-1, resumable=True)
    ins = yt.videos().insert(part="snippet,status", body=plan["_body"], media_body=media)
    resp, tries = None, 0
    while resp is None:
        try:
            _s, resp = ins.next_chunk()
        except Exception as e:                       # noqa: BLE001
            # A resumable upload survives a dropped connection or a 5xx: next_chunk()
            # picks up where it stopped. One network blip used to kill a long upload.
            status = getattr(getattr(e, "resp", None), "status", None)
            transient = status in (500, 502, 503, 504) or isinstance(e, (OSError, TimeoutError))
            tries += 1
            if not transient or tries > 5:
                raise
            time.sleep(min(60, 2 ** tries))
    vid = resp["id"]
    result = {"video_id": vid, "youtube_url": f"https://youtu.be/{vid}",
              "uploaded_to": live, "set_via_api": ["title/description/tags/category/privacy/madeForKids"],
              "browser_todo": plan["browser_todo"], "warnings": []}
    # Record the id NOW, before the thumbnail and playlist calls. It used to be written
    # last, so a failure in either lost the only record that the video was live, and the
    # next --fire uploaded it again.
    result["meta_backfilled"] = _backfill_meta(proj, result["youtube_url"])
    from . import contentdb
    result["content_index"] = contentdb.refresh_quietly()

    ta = plan["api_will_set"]["thumbnail_A"]
    if ta and Path(ta).exists():
        upload_thumb, tw = _thumb_for_upload(ta)
        if tw:
            result["warnings"].append(tw)
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(upload_thumb)).execute()
            tag = Path(ta).name + ("" if upload_thumb == ta else " (auto-compressed)")
            result["set_via_api"].append(f"thumbnail A ({tag})")
        except Exception as e:
            result["warnings"].append(f"thumbnail set failed: {e}")

    pl_name = plan["api_will_set"]["playlist"]
    if pl_name:
        try:
            pls = yt.playlists().list(part="snippet", mine=True, maxResults=50).execute()
            pid = next((p["id"] for p in pls.get("items", [])
                        if p["snippet"]["title"].strip().lower() == pl_name.strip().lower()), None)
            if pid:
                yt.playlistItems().insert(part="snippet", body={"snippet": {
                    "playlistId": pid,
                    "resourceId": {"kind": "youtube#video", "videoId": vid}}}).execute()
                result["set_via_api"].append(f"playlist '{pl_name}'")
            else:
                result["warnings"].append(f"playlist '{pl_name}' not found on this channel")
        except Exception as e:
            result["warnings"].append(f"playlist add failed: {e}")

    return result
