"""Host-only SillyTavern extension endpoints: gap report, registry, file serve, facade calls."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from api.localhost_guard import require_localhost
from api.state import GAME_SESSION
from engine.paths import data_root, frontend_dist_dir, resource_root

router = APIRouter()

_mounted: Optional[Path] = None


def mounted_root() -> Optional[Path]:
    return _mounted


def _make_tree_writable(func, path, _exc_info) -> None:
    """Git marks objects read-only. A failed delete then leaves a husk clone cannot replace."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def _remove_extension_dir(path: Path) -> None:
    """Delete an extension folder completely. Refuse to clone over leftovers."""
    if not path.exists():
        return
    last_error: Optional[BaseException] = None
    for _attempt in range(5):
        try:
            shutil.rmtree(path, onerror=_make_tree_writable)
        except OSError as ex:
            last_error = ex
        if not path.exists():
            return
        time.sleep(0.2)
    detail = f"Could not replace the existing folder {path.name}."
    if last_error is not None:
        detail = f"{detail} {last_error}"
    raise HTTPException(status_code=400, detail=detail)


def _st_ext_data_dir() -> Path:
    d = data_root() / "data" / "st_extensions"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _settings_file() -> Path:
    return _st_ext_data_dir() / "extension_settings.json"


def _registry_file() -> Path:
    return _st_ext_data_dir() / "registry.json"


def load_persisted_extension_settings() -> Dict[str, Any]:
    p = _settings_file()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
        except (OSError, json.JSONDecodeError):
            pass
    return {"memory": {"source": "main", "promptInterval": 1}, "vectors": {}, "regex": []}


def save_persisted_extension_settings(patch: Dict[str, Any]) -> Dict[str, Any]:
    current = load_persisted_extension_settings()
    for k, v in (patch or {}).items():
        if isinstance(v, dict) and isinstance(current.get(k), dict):
            current[k] = {**current[k], **v}
        else:
            current[k] = v
    _settings_file().write_text(json.dumps(current, indent=2), encoding="utf-8")
    return current


def load_registry() -> List[Dict[str, Any]]:
    p = _registry_file()
    if p.is_file():
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, list):
                return [r for r in raw if isinstance(r, dict)]
        except (OSError, json.JSONDecodeError):
            pass
    return []


def save_registry(entries: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    ordered = sorted(
        entries,
        key=lambda r: (int(r.get("loading_order") or 100), str(r.get("name") or "")),
    )
    _registry_file().write_text(json.dumps(ordered, indent=2), encoding="utf-8")
    return ordered


def _live_context() -> dict:
    ctx = GAME_SESSION.get("context")
    if not isinstance(ctx, dict):
        raise HTTPException(status_code=400, detail="No live session")
    return ctx


@router.post("/extensions/st-gap")
def st_extension_gap(payload: dict, request: Request):
    """Scan one extension folder. Does not execute it."""
    require_localhost(request)
    from engine.extensions.st_gap import StExtensionScanError, scan_extension_dir

    try:
        return scan_extension_dir(str((payload or {}).get("path") or ""))
    except StExtensionScanError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex


def _register_extension_folder(folder: Path, enabled: bool = True) -> Dict[str, Any]:
    from engine.extensions.st_gap import scan_extension_dir

    report = scan_extension_dir(str(folder))
    root = Path(report["root"])
    try:
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        manifest = {}
    if not isinstance(manifest, dict):
        manifest = {}
    js = str(manifest.get("js") or "index.js").lstrip("/")
    css = str(manifest.get("css") or "").lstrip("/")
    name = root.name
    loading_order = int(manifest.get("loading_order") or 100)
    interceptor = str(manifest.get("generate_interceptor") or "").strip()
    display_name = str(manifest.get("display_name") or name)

    entry = {
        "name": name,
        "display_name": display_name,
        "root": str(root),
        "enabled": bool(enabled),
        "loading_order": loading_order,
        "generate_interceptor": interceptor,
        "script": f"/scripts/extensions/third-party/{name}/{js}",
        "legacy_script": f"/scripts/extensions/{name}/{js}",
        "css": f"/scripts/extensions/third-party/{name}/{css}" if css else "",
        "missing": report["missing"],
        "checklist": report["checklist"],
        "mount_id": "et-st-extension-mount",
    }

    reg = [r for r in load_registry() if r.get("name") != name]
    reg.append(entry)
    save_registry(reg)
    return entry


@router.post("/extensions/st-discover")
def st_extension_discover(payload: dict, request: Request):
    """List extensions beside a SillyTavern install or user folder. Does not run them."""
    require_localhost(request)
    from engine.extensions.st_discover import StDiscoverError, discover_extensions

    try:
        found = discover_extensions(str((payload or {}).get("path") or ""))
    except StDiscoverError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    known = {str(row.get("name") or ""): row for row in load_registry()}
    for item in found["extensions"]:
        prior = known.get(str(item.get("name") or ""))
        item["enabled"] = bool(prior.get("enabled", True)) if prior else False
        item["installed"] = prior is not None
    return found


@router.post("/extensions/st-adopt")
def st_extension_adopt(payload: dict, request: Request):
    """Register extension folders in place so they load on this and later visits."""
    require_localhost(request)
    from engine.extensions.st_gap import StExtensionScanError

    paths = (payload or {}).get("paths")
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, list) or not paths:
        raise HTTPException(status_code=400, detail="Choose at least one extension.")
    loaded = []
    skipped = []
    for raw in paths:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            loaded.append(_register_extension_folder(Path(text), enabled=True))
        except StExtensionScanError as ex:
            skipped.append({"path": text, "detail": str(ex)})
    if loaded:
        global _mounted
        _mounted = Path(loaded[-1]["root"])
    return {"extensions": loaded, "skipped": skipped}


@router.post("/extensions/st-mount")
def st_extension_mount(payload: dict, request: Request):
    """Mount and register an extension directory so /scripts/extensions/... can serve it."""
    require_localhost(request)
    global _mounted
    from engine.extensions.st_gap import StExtensionScanError

    raw = str((payload or {}).get("path") or "").strip()
    try:
        entry = _register_extension_folder(Path(raw), enabled=True)
    except StExtensionScanError as ex:
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    _mounted = Path(entry["root"])
    return {
        **entry,
        "script": f"/scripts/extensions/{entry['name']}/{Path(entry['script']).name}",
    }


@router.get("/extensions/st-registry")
def st_extension_registry_list(request: Request):
    require_localhost(request)
    return {"extensions": load_registry(), "settings": load_persisted_extension_settings()}


@router.post("/extensions/st-install")
def st_extension_install(payload: dict, request: Request):
    """Install an extension from a local folder path or git URL into data/st_extensions/third-party/<name>."""
    require_localhost(request)
    from engine.extensions.st_gap import StExtensionScanError, scan_extension_dir

    body = payload or {}
    source_path = str(body.get("path") or "").strip()
    git_url = str(body.get("url") or "").strip()
    tp_root = _st_ext_data_dir() / "third-party"
    tp_root.mkdir(parents=True, exist_ok=True)

    if git_url:
        if not (git_url.startswith("https://") or git_url.startswith("http://")):
            raise HTTPException(status_code=400, detail="Only http(s) git URLs are allowed")
        repo_name = git_url.rstrip("/").split("/")[-1]
        if repo_name.endswith(".git"):
            repo_name = repo_name[:-4]
        repo_name = "".join(c for c in repo_name if c.isalnum() or c in "-_.") or "extension"
        dest = tp_root / repo_name
        _remove_extension_dir(dest)
        try:
            proc = subprocess.run(
                ["git", "clone", "--depth", "1", git_url, str(dest)],
                check=False,
                timeout=120,
                capture_output=True,
                text=True,
            )
        except Exception as ex:
            _remove_extension_dir(dest)
            raise HTTPException(status_code=400, detail=f"git clone failed: {ex}") from ex
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "git clone failed").strip()
            try:
                _remove_extension_dir(dest)
            except HTTPException:
                pass
            raise HTTPException(status_code=400, detail=err)
        target_dir = dest
    elif source_path:
        src = Path(source_path).expanduser().resolve()
        if not src.is_dir():
            raise HTTPException(status_code=400, detail="That path is not a folder.")
        try:
            scan_extension_dir(str(src))
        except StExtensionScanError as ex:
            raise HTTPException(status_code=400, detail=str(ex)) from ex
        dest = tp_root / src.name
        if dest.resolve() != src.resolve():
            _remove_extension_dir(dest)
            shutil.copytree(src, dest)
        target_dir = dest
    else:
        raise HTTPException(status_code=400, detail="Provide 'path' or 'url'")

    try:
        entry = _register_extension_folder(target_dir, enabled=bool(body.get("enabled", True)))
    except StExtensionScanError as ex:
        if target_dir.exists() and target_dir.parent == tp_root:
            _remove_extension_dir(target_dir)
        raise HTTPException(status_code=400, detail=str(ex)) from ex
    global _mounted
    _mounted = Path(entry["root"])
    return entry


@router.post("/extensions/st-toggle")
def st_extension_toggle(payload: dict, request: Request):
    require_localhost(request)
    body = payload or {}
    name = str(body.get("name") or "").strip()
    enabled = bool(body.get("enabled", True))
    reg = load_registry()
    found = False
    for row in reg:
        if row.get("name") == name:
            row["enabled"] = enabled
            found = True
    if not found:
        raise HTTPException(status_code=404, detail="Extension not found")
    return {"extensions": save_registry(reg)}


def _resolve_registered_root(ext_name: str) -> Optional[Path]:
    if _mounted is not None and _mounted.name == ext_name and _mounted.is_dir():
        return _mounted
    tp_cand = _st_ext_data_dir() / "third-party" / ext_name
    if tp_cand.is_dir():
        return tp_cand
    for row in load_registry():
        if row.get("name") == ext_name:
            cand = Path(str(row.get("root") or ""))
            if cand.is_dir():
                return cand
    return None


_ST_MEDIA = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".html": "text/html",
    ".json": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".woff2": "font/woff2",
}


def _file_response(path: Path) -> FileResponse:
    media = _ST_MEDIA.get(path.suffix.lower())
    if media:
        return FileResponse(path, media_type=media)
    return FileResponse(path)


def serve_st_lib_file(full_path: str) -> FileResponse | Response:
    """Serve leftover SillyTavern public/lib assets, or a JS/CSS stub instead of HTML."""
    parts = [part for part in str(full_path or "").replace("\\", "/").split("/") if part and part != ".."]
    if not parts:
        raise HTTPException(status_code=404, detail="Not found")
    rel = "/".join(parts)
    bases = [
        resource_root() / "frontend" / "public" / "lib",
        frontend_dist_dir() / "lib" if frontend_dist_dir().is_dir() else None,
    ]
    for base in bases:
        if base is None:
            continue
        try:
            base_resolved = base.resolve()
        except OSError:
            continue
        candidate = (base / rel).resolve()
        try:
            candidate.relative_to(base_resolved)
        except ValueError:
            continue
        if candidate.is_file():
            return _file_response(candidate)
    suffix = Path(rel).suffix.lower()
    if suffix in {".js", ".mjs"}:
        return Response(content="export default {};\n", media_type="text/javascript")
    if suffix == ".css":
        return Response(content="/* et-st lib fallback */\n", media_type="text/css")
    raise HTTPException(status_code=404, detail="Not found")


def serve_extension_file(full_path: str) -> FileResponse:
    parts = [part for part in str(full_path or "").replace("\\", "/").split("/") if part and part != ".."]
    if not parts:
        raise HTTPException(status_code=404, detail="Not found")

    if parts[0] == "third-party" and len(parts) >= 2:
        ext_name = parts[1]
        rel_parts = parts[2:]
    else:
        ext_name = parts[0]
        rel_parts = parts[1:]

    root = _resolve_registered_root(ext_name)
    if root is not None and rel_parts:
        rel = "/".join(rel_parts)
        candidate = (root / rel).resolve()
        try:
            candidate.relative_to(root.resolve())
            if candidate.is_file():
                return _file_response(candidate)
        except ValueError:
            pass

    public_ext = resource_root() / "frontend" / "public" / "scripts" / "extensions"
    direct_public = (public_ext / "/".join(parts)).resolve()
    try:
        direct_public.relative_to(public_ext.resolve())
        if direct_public.is_file():
            return _file_response(direct_public)
    except ValueError:
        pass

    if root is None:
        raise HTTPException(status_code=404, detail="No extension folder is mounted")
    if not rel_parts:
        rel_parts = parts
    rel = "/".join(rel_parts)
    if not rel:
        raise HTTPException(status_code=404, detail="Not found")
    candidate = (root / rel).resolve()
    try:
        candidate.relative_to(root.resolve())
    except ValueError as ex:
        raise HTTPException(status_code=404, detail="Not found") from ex
    if not candidate.is_file():
        fallback = public_ext / rel
        if fallback.is_file():
            return _file_response(fallback)
        raise HTTPException(status_code=404, detail="Not found")
    return _file_response(candidate)


@router.get("/extensions/st-facade/context")
def st_facade_context():
    ctx = _live_context()
    from engine.extensions.host import notebook

    nb = notebook(ctx, "st-facade")
    chat_store = nb.get("chat") if isinstance(nb.get("chat"), dict) else {}
    saved_extras = chat_store.get("st_extra") if isinstance(chat_store.get("st_extra"), list) else []
    extra_by_idx = {
        int(item["index"]): item
        for item in saved_extras
        if isinstance(item, dict) and isinstance(item.get("index"), int)
    }
    chat_metadata = chat_store.get("chat_metadata") if isinstance(chat_store.get("chat_metadata"), dict) else {}

    history = ctx.get("history") if isinstance(ctx.get("history"), list) else []
    user = str(ctx.get("user_character") or "You")
    chars = ctx.get("characters") if isinstance(ctx.get("characters"), list) else []
    names = [str(c.get("name") or "") for c in chars if isinstance(c, dict)]
    other = next((name for name in names if name and name != user), "")

    chat = []
    for row in history[-40:]:
        if not isinstance(row, dict):
            text = str(row or "").strip()
            if text:
                idx = len(chat)
                saved = extra_by_idx.get(idx, {})
                chat.append({
                    "mes": text,
                    "is_user": False,
                    "name": other or "Narrator",
                    "extra": saved.get("extra") if isinstance(saved.get("extra"), dict) else {},
                    "swipes": saved.get("swipes") if isinstance(saved.get("swipes"), list) else [text],
                    "swipe_id": int(saved.get("swipe_id") or 0),
                })
            continue
        text = str(row.get("content") or row.get("text") or "").strip()
        if not text:
            continue
        role = str(row.get("role") or "")
        idx = len(chat)
        saved = extra_by_idx.get(idx, {})
        is_user = role == "player"
        chat.append({
            "mes": text,
            "is_user": is_user,
            "name": "You" if is_user else str(row.get("name") or other or "Narrator"),
            "extra": saved.get("extra") if isinstance(saved.get("extra"), dict) else {},
            "swipes": saved.get("swipes") if isinstance(saved.get("swipes"), list) else [text],
            "swipe_id": int(saved.get("swipe_id") or 0),
        })
    user_line = str(ctx.get("_turn_user_input") or "").strip()
    narration = str(ctx.get("_turn_narration") or "").strip()
    if user_line and (not chat or chat[-1].get("mes") != user_line):
        idx = len(chat)
        saved = extra_by_idx.get(idx, {})
        chat.append({
            "mes": user_line,
            "is_user": True,
            "name": "You",
            "extra": saved.get("extra") if isinstance(saved.get("extra"), dict) else {},
            "swipes": [user_line],
            "swipe_id": 0,
        })
    if narration and (not chat or chat[-1].get("mes") != narration):
        idx = len(chat)
        saved = extra_by_idx.get(idx, {})
        chat.append({
            "mes": narration,
            "is_user": False,
            "name": other or "Narrator",
            "extra": saved.get("extra") if isinstance(saved.get("extra"), dict) else {},
            "swipes": [narration],
            "swipe_id": 0,
        })

    st_chars = []
    for c in chars:
        if not isinstance(c, dict):
            continue
        c_name = str(c.get("name") or "")
        ext_fields = (
            c.get("data", {}).get("extensions", {})
            if isinstance(c.get("data"), dict) and isinstance(c.get("data", {}).get("extensions"), dict)
            else {}
        )
        st_chars.append({
            **c,
            "name": c_name,
            "avatar": str(c.get("avatar") or f"{c_name.lower().replace(' ', '_')}.png"),
            "description": str(c.get("description") or c.get("appearance") or c.get("background") or ""),
            "personality": str(c.get("personality") or ""),
            "scenario": str(c.get("scenario") or ""),
            "first_mes": str(c.get("first_mes") or ""),
            "data": {
                **(c.get("data") if isinstance(c.get("data"), dict) else {}),
                "name": c_name,
                "extensions": ext_fields,
            },
        })

    return {
        "chat": chat,
        "characters": st_chars,
        "name1": user,
        "name2": other,
        "chat_metadata": chat_metadata,
        "extension_settings": load_persisted_extension_settings(),
    }


@router.post("/extensions/st-facade/settings")
def st_facade_settings(payload: dict):
    body = payload or {}
    settings = body.get("settings") if isinstance(body.get("settings"), dict) else body
    saved = save_persisted_extension_settings(settings if isinstance(settings, dict) else {})
    return {"ok": True, "settings": saved}


@router.get("/extensions/st-facade/settings")
def st_facade_get_settings():
    return {"settings": load_persisted_extension_settings()}


@router.post("/extensions/st-facade/quiet")
def st_facade_quiet(payload: dict):
    from engine.extensions.host import quiet

    ctx = _live_context()
    body = payload or {}
    text = quiet(
        str(body.get("instruction") or ""),
        str(body.get("text") or ""),
        ctx,
    )
    return {"text": text}


@router.post("/extensions/st-facade/prompt")
def st_facade_prompt(payload: dict):
    from engine.extensions.host import Contribution

    ctx = _live_context()
    body = payload or {}
    item = Contribution(
        id=str(body.get("id") or "extension")[:80],
        text=str(body.get("text") or ""),
        position=str(body.get("position") or "in_prompt"),
        depth=int(body.get("depth") or 0),
        role=str(body.get("role") or "system"),
        ephemeral=bool(body.get("ephemeral")),
    )
    if item.ephemeral:
        if not item.text.strip():
            return {"stored": False}
        bucket = ctx.setdefault("_extension_ephemeral", [])
        if not isinstance(bucket, list):
            bucket = []
            ctx["_extension_ephemeral"] = bucket
        bucket.append(item)
        return {"stored": True}
    standing = ctx.get("_extension_prompts")
    if not isinstance(standing, dict):
        standing = {}
        ctx["_extension_prompts"] = standing
    if not item.text.strip():
        standing.pop(item.id, None)
        return {"stored": False}
    standing[item.id] = {
        "id": item.id,
        "text": item.text,
        "position": item.position,
        "depth": item.depth,
        "role": item.role,
        "ephemeral": False,
    }
    return {"stored": True}


@router.post("/extensions/st-facade/notebook")
def st_facade_notebook(payload: dict):
    from engine.extensions.host import notebook

    ctx = _live_context()
    body = payload or {}
    ext_id = str(body.get("id") or "st-facade")[:80]
    section = str(body.get("section") or "chat")
    patch = body.get("patch") if isinstance(body.get("patch"), dict) else {}
    store = notebook(ctx, ext_id)
    if section not in store:
        section = "chat"
    store[section].update(patch)
    if "st_extra" in patch and isinstance(GAME_SESSION.get("turn_log"), list):
        turn_log = GAME_SESSION["turn_log"]
        if turn_log and isinstance(turn_log[-1], dict):
            turn_log[-1]["st_extra"] = patch["st_extra"]
    return {"ok": True}


@router.get("/extensions/st-facade/world-info")
def st_facade_world_info(name: str = ""):
    """Read-only projection of ElephantTavern lore in SillyTavern World Info shape."""
    ctx = GAME_SESSION.get("context")
    entries_out: Dict[str, Any] = {}
    sm = ctx.get("state_manager") if isinstance(ctx, dict) else None
    lore_src = getattr(sm, "lore", None) if sm is not None else None
    if isinstance(lore_src, dict):
        for idx, (k, v) in enumerate(lore_src.items()):
            content = v.get("text") or v.get("content") if isinstance(v, dict) else str(v or "")
            keys = v.get("keywords") or [str(k)] if isinstance(v, dict) else [str(k)]
            entries_out[str(idx)] = {
                "uid": idx,
                "key": list(keys) if isinstance(keys, (list, tuple)) else [str(k)],
                "keysecondary": [],
                "comment": str(k),
                "content": str(content or ""),
                "constant": False,
                "selective": False,
                "order": 100,
                "position": 0,
                "disable": False,
            }
    return {"name": name or "world", "entries": entries_out}


@router.post("/extensions/st-facade/card-field")
def st_facade_card_field(payload: dict):
    """Write data.extensions.<key> on the active character without touching HP/inventory."""
    ctx = _live_context()
    body = payload or {}
    key = str(body.get("key") or "").strip()[:80]
    if not key:
        raise HTTPException(status_code=400, detail="Missing extension field key")
    idx = int(body.get("character_id") or 0)
    chars = ctx.get("characters") if isinstance(ctx.get("characters"), list) else []
    if 0 <= idx < len(chars) and isinstance(chars[idx], dict):
        data_blk = chars[idx].setdefault("data", {})
        if not isinstance(data_blk, dict):
            data_blk = {}
            chars[idx]["data"] = data_blk
        ext_blk = data_blk.setdefault("extensions", {})
        if not isinstance(ext_blk, dict):
            ext_blk = {}
            data_blk["extensions"] = ext_blk
        ext_blk[key] = body.get("value")
    from engine.extensions.host import notebook

    nb = notebook(ctx, "st-facade")
    nb["character"][key] = body.get("value")
    return {"ok": True}


@router.get("/extensions/discover")
def st_compat_extensions_discover():
    rows = []
    for item in load_registry():
        if item.get("enabled", True):
            rows.append({"name": f"third-party/{item.get('name')}", "type": "local"})
    return rows


@router.post("/worldinfo/get")
def st_compat_worldinfo_get(payload: dict):
    name = str((payload or {}).get("name") or "")
    return st_facade_world_info(name=name)


@router.post("/worldinfo/list")
def st_compat_worldinfo_list():
    return ["world"]


@router.post("/vectors/query")
def st_compat_vectors_query():
    return {"hashes": [], "metadata": []}


@router.post("/vectors/list")
def st_compat_vectors_list():
    return []


@router.post("/vectors/insert")
def st_compat_vectors_insert():
    return {"ok": True}


@router.post("/vectors/delete")
def st_compat_vectors_delete():
    return {"ok": True}


@router.post("/tokenizers/openai/encode")
def st_compat_tokenizer_encode(payload: dict):
    text = str((payload or {}).get("text") or "")
    words = [i for i, _ in enumerate(text.split())]
    return {"ids": words, "count": len(words)}


@router.post("/tokenizers/openai/count")
def st_compat_tokenizer_count(payload: dict):
    text = str((payload or {}).get("text") or "")
    return {"count": max(0, (len(text) + 3) // 4)}


@router.post("/settings/get")
def st_compat_settings_get():
    return {"extension_settings": load_persisted_extension_settings()}


@router.post("/settings/save")
def st_compat_settings_save(payload: dict):
    body = payload or {}
    ext_settings = body.get("extension_settings")
    if isinstance(ext_settings, dict):
        save_persisted_extension_settings(ext_settings)
    return {"ok": True}
