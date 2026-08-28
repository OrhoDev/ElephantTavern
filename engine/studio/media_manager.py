import json
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional
from engine.authoring import WORLDS_DIR


STANDALONE_SLUG = "standalone"

PORTRAIT_EXT_RE = re.compile(r"\.(png|jpg|jpeg|webp|gif)$", re.I)

TRACK_AUDIO_EXT = {".mp3", ".wav", ".ogg", ".flac"}

TRACK_NAME_SAFE_RE = re.compile(r"[^a-zA-Z0-9._-]+")

PORTRAIT_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")

# Chat HUD avatars are ~52px CSS; serve ~4× for retina without downscaling huge covers.
CHAT_AVATAR_PX = 208
CHAT_AVATAR_SUFFIX = ".avatar.webp"


def detect_image_ext(data: bytes, filename: str = "") -> str:
    """
    Detect image extension from magic bytes first, then filename fallback.
    Raises ValueError for unsupported/non-image payloads.
    """
    b = data or b""
    if len(b) < 12:
        raise ValueError("image payload too small")
    if b.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if b.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if b.startswith(b"RIFF") and b[8:12] == b"WEBP":
        return ".webp"
    if b.startswith(b"GIF87a") or b.startswith(b"GIF89a"):
        return ".gif"
    ext = (Path(filename or "").suffix or "").lower()
    if ext in PORTRAIT_EXTS:
        return ext
    raise ValueError("unsupported image format (use PNG/JPG/WEBP/GIF)")

def remove_existing_portrait_variants(world_id: str, char_id: str) -> None:
    """Delete old portrait files for this char across supported extensions."""
    cid = (char_id or "").strip()
    if not cid:
        return
    wid = (world_id or "").strip().lower()
    roots: List[Path] = []
    if wid and wid != STANDALONE_SLUG:
        roots.append(WORLDS_DIR / wid / "portraits")
    else:
        roots.append(library_portraits_dir())
    for root in roots:
        if not root.is_dir():
            continue
        for ext in PORTRAIT_EXTS:
            p = root / f"{cid}{ext}"
            try:
                if p.is_file():
                    p.unlink()
            except OSError:
                continue
        avatar = root / f"{cid}{CHAT_AVATAR_SUFFIX}"
        try:
            if avatar.is_file():
                avatar.unlink()
        except OSError:
            pass


def _pillow_available() -> bool:
    try:
        from PIL import Image  # noqa: F401

        return True
    except Exception:
        return False


def ensure_chat_avatar(source: Path) -> Optional[Path]:
    """
    Return a square ~208px WebP beside ``source`` for chat avatars.
    Falls back to None when Pillow is missing or the source cannot be decoded.
    """
    src = Path(source) if source else None
    if not src or not src.is_file():
        return None
    if not _pillow_available():
        return None
    try:
        from PIL import Image
    except Exception:
        return None

    dest = src.with_name(f"{src.stem}{CHAT_AVATAR_SUFFIX}")
    try:
        if dest.is_file() and dest.stat().st_mtime_ns >= src.stat().st_mtime_ns:
            return dest
    except OSError:
        pass

    try:
        with Image.open(src) as im:
            im = im.convert("RGBA") if im.mode in ("P", "RGBA", "LA") else im.convert("RGB")
            w, h = im.size
            side = min(w, h)
            if side <= 0:
                return None
            left = (w - side) // 2
            top = (h - side) // 2
            cropped = im.crop((left, top, left + side, top + side))
            if side > CHAT_AVATAR_PX:
                cropped = cropped.resize((CHAT_AVATAR_PX, CHAT_AVATAR_PX), Image.Resampling.LANCZOS)
            elif side < CHAT_AVATAR_PX and side > 0:
                # Upscale very small sources slightly so 52px CSS is less blocky.
                target = min(CHAT_AVATAR_PX, max(side * 2, 96))
                cropped = cropped.resize((target, target), Image.Resampling.LANCZOS)
            save_im = cropped.convert("RGB")
            dest.parent.mkdir(parents=True, exist_ok=True)
            save_im.save(dest, format="WEBP", quality=88, method=4)
        return dest if dest.is_file() else None
    except Exception:
        return None


def resolve_image_for_response(path: Path, *, size: Optional[str] = None) -> Path:
    """Pick original or chat-avatar variant for HTTP FileResponse."""
    p = Path(path)
    if str(size or "").strip().lower() == "avatar":
        avatar = ensure_chat_avatar(p)
        if avatar is not None:
            return avatar
    return p


def library_portraits_dir() -> Path:
    d = WORLDS_DIR.parent / "library" / "portraits"
    d.mkdir(parents=True, exist_ok=True)
    return d


def remove_existing_technique_icon_variants(technique_id: str) -> None:
    """Delete old icon files for a library technique across supported extensions."""
    from engine.library_ops import technique_icon_dir

    tid = (technique_id or "").strip()
    if not tid:
        return
    try:
        root = technique_icon_dir(tid)
    except ValueError:
        return
    if not root.is_dir():
        return
    for ext in PORTRAIT_EXTS:
        p = root / f"icon{ext}"
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            continue


def remove_existing_item_icon_variants(item_id: str) -> None:
    """Delete old icon files for a library item across supported extensions."""
    from engine.library_ops import item_icon_dir

    iid = (item_id or "").strip()
    if not iid:
        return
    root = item_icon_dir(iid)
    if not root.is_dir():
        return
    for ext in PORTRAIT_EXTS:
        p = root / f"icon{ext}"
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            continue


def remove_existing_status_icon_variants(status_id: str) -> None:
    """Delete old icon files for a status effect across supported extensions."""
    from engine.library_ops import status_icon_dir

    sid = (status_id or "").strip()
    if not sid:
        return
    try:
        root = status_icon_dir(sid)
    except ValueError:
        return
    if not root.is_dir():
        return
    for ext in PORTRAIT_EXTS:
        p = root / f"icon{ext}"
        try:
            if p.is_file():
                p.unlink()
        except OSError:
            continue

def portrait_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "portraits"
    d.mkdir(parents=True, exist_ok=True)
    return d

def world_tracks_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "tracks"
    d.mkdir(parents=True, exist_ok=True)
    return d

def world_cover_dir(world_id: str) -> Path:
    d = WORLDS_DIR / world_id / "cover"
    d.mkdir(parents=True, exist_ok=True)
    return d

def list_world_track_files(world_id: str) -> List[str]:
    td = world_tracks_dir(world_id)
    if not td.is_dir():
        return []
    out: List[str] = []
    for p in sorted(td.iterdir()):
        if not p.is_file():
            continue
        if p.name.lower() == "metadata.json":
            continue
        if p.suffix.lower() in TRACK_AUDIO_EXT:
            out.append(p.name)
    return out

def load_music_metadata_file(world_id: str) -> Dict[str, Any]:
    p = world_tracks_dir(world_id) / "metadata.json"
    if not p.is_file():
        return {}
    try:
        with open(p, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}

def save_music_metadata_file(world_id: str, meta: Dict[str, Any]) -> None:
    p = world_tracks_dir(world_id) / "metadata.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)

def sanitize_track_filename(raw_name: str) -> tuple[str, str]:
    """Return (safe_basename_with_ext, error_or_empty)."""
    name = (raw_name or "track").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name in (".", ".."):
        return "", "invalid filename"
    if "\x00" in name:
        return "", "invalid filename"
    stem = Path(name).stem
    ext = Path(name).suffix.lower()
    if ext not in TRACK_AUDIO_EXT:
        return "", f"allowed types: {', '.join(sorted(TRACK_AUDIO_EXT))}"
    stem_clean = TRACK_NAME_SAFE_RE.sub("_", stem).strip("._-")
    if not stem_clean:
        stem_clean = "track"
    safe = f"{stem_clean}{ext}"
    return safe, ""

def write_world_track_file(world_id: str, safe_filename: str, data: bytes) -> Path:
    td = world_tracks_dir(world_id)
    dest = (td / safe_filename).resolve()
    if not str(dest).startswith(str(td.resolve())):
        raise ValueError("path escape")
    with open(dest, "wb") as out:
        out.write(data)
    return dest

def delete_world_track_file(world_id: str, filename: str) -> bool:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name.lower() == "metadata.json":
        return False
    allowed = set(list_world_track_files(world_id))
    if name not in allowed:
        return False
    td = world_tracks_dir(world_id)
    p = (td / name).resolve()
    if not str(p).startswith(str(td.resolve())) or not p.is_file():
        return False
    try:
        p.unlink()
    except OSError:
        return False
    meta = load_music_metadata_file(world_id)
    if name in meta:
        del meta[name]
        save_music_metadata_file(world_id, meta)
    return True

def set_track_mood_tags(world_id: str, filename: str, tags: List[str]) -> None:
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not name or name.lower() == "metadata.json":
        raise ValueError("invalid filename")
    allowed = set(list_world_track_files(world_id))
    if name not in allowed:
        raise FileNotFoundError(name)
    meta = load_music_metadata_file(world_id)
    cleaned = [str(t).strip().lower() for t in (tags or []) if str(t).strip()]
    if cleaned:
        meta[name] = cleaned
    else:
        meta.pop(name, None)
    save_music_metadata_file(world_id, meta)

def _portrait_stem_candidates(char_id: str) -> List[str]:
    """
  Generate filename stems to try when resolving library/world portraits.
  Handles clone suffixes (`jack_doyle_2`) and standalone slugs (`geto_jjk_standalone`).
  """
    cid = (char_id or "").strip()
    if not cid:
        return []
    out: List[str] = []
    seen: set[str] = set()

    def _add(stem: str) -> None:
        s = (stem or "").strip()
        if not s:
            return
        key = s.lower()
        if key in seen:
            return
        seen.add(key)
        out.append(s)

    _add(cid)
    lowered = cid.lower()
    for suffix in ("_jjk_standalone", "_standalone"):
        if lowered.endswith(suffix):
            _add(cid[: -len(suffix)])
    m = re.match(r"^(?P<base>.+)_(\d+)$", cid)
    if m:
        _add(m.group("base"))
    return out


def _find_portrait_in_dir(base: Path, stems: List[str]) -> Optional[Path]:
    if not base.is_dir():
        return None
    stem_set = {s.lower() for s in stems if s}
    for p in base.iterdir():
        if p.is_file() and p.stem.lower() in stem_set:
            return p
    return None


def find_portrait_path(world_id: str, char_id: str) -> Optional[Path]:
    stems = _portrait_stem_candidates(char_id)
    if not stems:
        return None
    wid = (world_id or "").strip()
    # 1. World portraits/ (any image whose stem matches char_id or alias)
    if wid:
        hit = _find_portrait_in_dir(WORLDS_DIR / wid / "portraits", stems)
        if hit:
            return hit
        # 2. Card-ingest avatars/ (avatars/{char_id}.png etc.)
        av = WORLDS_DIR / wid / "avatars"
        if av.is_dir():
            for stem in stems:
                for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif"):
                    p = av / f"{stem}{ext}"
                    if p.is_file():
                        return p
    # 3. Global library portraits
    hit = _find_portrait_in_dir(library_portraits_dir(), stems)
    if hit:
        return hit
    return None

def resolve_play_portrait_url(
    portrait: Optional[str], world_id: str, char_key: str
) -> Optional[str]:
    """
    Return a portrait URL that works during world play (API + Vite on different ports).

    Prefer any on-disk portrait (worlds/<w>/portraits|avatars, then library/portraits).
    Keep http(s)/data URLs from cards. For /api/studio/portrait links, add world_id when
    it is missing so world-scoped files resolve.
    """
    wid = (world_id or "").strip().lower()
    ck = (char_key or "").strip()
    if not ck:
        return (str(portrait).strip() if portrait else None) or None

    if wid and wid != STANDALONE_SLUG:
        p = find_portrait_path(wid, ck)
        if p:
            ts = int(p.stat().st_mtime_ns)
            return f"/api/studio/portrait?world_id={wid}&char_id={ck}&t={ts}"

    p = find_portrait_path("", ck)
    if p:
        ts = int(p.stat().st_mtime_ns)
        if wid and wid != STANDALONE_SLUG:
            return f"/api/studio/portrait?world_id={wid}&char_id={ck}&t={ts}"
        return f"/api/studio/portrait?char_id={ck}&t={ts}"

    s = (portrait or "").strip() if isinstance(portrait, str) else ""
    if not s:
        return None
    lo = s.lower()
    if s.startswith("data:"):
        return s
    if s.startswith("http://") or s.startswith("https://"):
        # Demo placeholders often fail in-browser (TLS/blocked CDN); prefer monogram / disk art.
        if "via.placeholder.com" in lo or "placehold.co" in lo:
            return None
        if "/studio/portrait" in lo:
            try:
                from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

                u = urlparse(s)
                if "/studio/portrait" in (u.path or ""):
                    q = dict(parse_qsl(u.query, keep_blank_values=True))
                    req_char = str(q.get("char_id") or ck).strip() or ck
                    req_world = str(q.get("world_id") or wid).strip().lower()
                    p2 = find_portrait_path(req_world, req_char) or find_portrait_path("", req_char)
                    if not p2:
                        return None
                    q["char_id"] = req_char
                    if req_world and req_world != STANDALONE_SLUG:
                        q["world_id"] = req_world
                    else:
                        q.pop("world_id", None)
                    q["t"] = str(int(p2.stat().st_mtime_ns))
                    return urlunparse(
                        (u.scheme, u.netloc, u.path, u.params, urlencode(q), u.fragment)
                    )
            except Exception:
                return None
        return s
    if "/studio/portrait" in lo:
        try:
            from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

            u = urlparse(s if s.startswith("/") else f"/{s}")
            q = dict(parse_qsl(u.query, keep_blank_values=True))
            req_char = str(q.get("char_id") or ck).strip() or ck
            req_world = str(q.get("world_id") or wid).strip().lower()
            p2 = find_portrait_path(req_world, req_char) or find_portrait_path("", req_char)
            if not p2:
                return None
            q["char_id"] = req_char
            if req_world and req_world != STANDALONE_SLUG:
                q["world_id"] = req_world
            else:
                q.pop("world_id", None)
            q["t"] = str(int(p2.stat().st_mtime_ns))
            return urlunparse(("", "", "/api/studio/portrait", "", urlencode(q), ""))
        except Exception:
            return None
    return s

def find_world_cover_path(world_id: str) -> Optional[Path]:
    base = WORLDS_DIR / world_id / "cover"
    if not base.is_dir():
        return None
    for p in base.iterdir():
        if not p.is_file():
            continue
        if p.name.endswith(CHAT_AVATAR_SUFFIX):
            continue
        if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
            return p
    return None


def world_cover_api_url(world_id: str) -> str:
    """Relative API URL for a world's cover image, with mtime cache-bust when present."""
    wid = (world_id or "").strip().lower()
    if not wid:
        return ""
    p = find_world_cover_path(wid)
    if not p:
        return ""
    ts = int(p.stat().st_mtime_ns)
    return f"/api/studio/world/cover?world_id={wid}&t={ts}"


def clear_world_cover(world_id: str) -> bool:
    """Remove all cover images for a world. Returns True if any file was deleted."""
    wid = (world_id or "").strip().lower()
    if not wid:
        return False
    base = WORLDS_DIR / wid / "cover"
    if not base.is_dir():
        return False
    removed = False
    for p in base.iterdir():
        if p.is_file():
            try:
                p.unlink()
                removed = True
            except OSError:
                continue
    return removed