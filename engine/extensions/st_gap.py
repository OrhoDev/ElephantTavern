"""Static import scan for a SillyTavern extension folder.

Compares import specifiers and named exports to ``frontend/public/et-st/surface.json``
(with ``FACADE_EXPORTS`` kept as a compatibility dict). Unimplemented or stubbed
exports and ledger writes are labeled ``hook``, ``page``, or ``ledger`` so a port
checklist can be generated without executing the extension.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

from engine.paths import resource_root

_IMPORT_FROM = re.compile(
    r"""import\s+(?:type\s+)?([\s\S]*?)\s+from\s+['"]([^'"]+)['"]""",
    re.MULTILINE,
)
_IMPORT_BARE = re.compile(r"""import\s+['"]([^'"]+)['"]""")
_NAMED = re.compile(r"\{([^}]*)\}", re.DOTALL)
_SKIP_DIRS = {"node_modules", ".git", "dist", "build"}

FACADE_EXPORTS: Dict[str, Set[str]] = {
    "script.js": {
        "eventSource",
        "event_types",
        "extension_prompt_types",
        "extension_prompt_roles",
        "setExtensionPrompt",
        "generateQuietPrompt",
        "generateRaw",
        "saveChat",
        "saveSettingsDebounced",
        "getRequestHeaders",
        "getCurrentChatId",
        "substituteParams",
        "substituteParamsExtended",
        "chat",
        "chat_metadata",
        "characters",
        "this_chid",
        "name1",
        "name2",
        "SlashCommandParser",
        "SlashCommand",
        "SlashCommandArgument",
        "SlashCommandNamedArgument",
        "ARGUMENT_TYPE",
        "activateSendButtons",
        "deactivateSendButtons",
        "is_send_press",
        "streamingProcessor",
        "animation_duration",
        "animation_easing",
        "getMaxPromptTokens",
        "Generate",
        "saveChatConditional",
        "user_avatar",
        "messageFormatting",
        "CONNECT_API_MAP",
        "amount_gen",
        "createRawPrompt",
        "getCharacterCardFields",
        "getMaxContextSize",
        "main_api",
        "online_status",
        "scrollChatToBottom",
        "system_message_types",
    },
    "popup.js": {
        "Popup",
        "callGenericPopup",
        "callPopup",
        "POPUP_TYPE",
        "POPUP_RESULT",
        "fixToastrForDialogs",
        "getTopmostModalLayer",
    },
    "eventemitter.js": {
        "EventEmitter",
    },
    "i18n.js": {
        "t",
        "translate",
    },
    "secrets.js": {
        "SECRET_KEYS",
        "secret_state",
        "findSecret",
        "readSecretState",
        "writeSecret",
        "deleteSecret",
        "canViewSecrets",
    },
    "extensions.js": {
        "getContext",
        "extension_settings",
        "renderExtensionTemplateAsync",
        "saveMetadataDebounced",
        "writeExtensionField",
        "getApiUrl",
        "doExtrasFetch",
        "modules",
        "ModuleWorkerWrapper",
        "openThirdPartyExtensionMenu",
    },
    "f-localStorage.js": {"LoadLocal", "SaveLocal", "LoadLocalBool"},
    "utils.js": {
        "getStringHash",
        "debounce",
        "waitUntilCondition",
        "extractAllWords",
        "isTrueBoolean",
        "isFalseBoolean",
        "splitRecursive",
        "getBase64Async",
        "delay",
        "copyText",
        "download",
        "parseJsonFile",
        "stringToRange",
        "trimToEndSentence",
        "toggleDrawer",
    },
    "group-chats.js": {"is_group_generating", "selected_group", "openGroupId", "openGroupById"},
    "power-user.js": {"loadMovingUIState", "power_user"},
    "RossAscends-mods.js": {"dragElement"},
    "tokenizers.js": {"getTextTokens", "getTokenCountAsync", "tokenizers"},
    "constants.js": {"debounce_timeout"},
    "reasoning.js": {"removeReasoningFromString"},
    "macros.js": {"MacrosParser"},
    "macro-system.js": {"macros", "MacroCategory"},
    "SlashCommandParser.js": {"SlashCommandParser"},
    "SlashCommand.js": {"SlashCommand"},
    "SlashCommandArgument.js": {
        "ARGUMENT_TYPE",
        "SlashCommandArgument",
        "SlashCommandNamedArgument",
    },
    "SlashCommandCommonEnumsProvider.js": {"commonEnumProviders"},
    "shared.js": {
        "countWebLlmTokens",
        "generateWebLlmChatPrompt",
        "getWebLlmContextSize",
        "isWebLlmSupported",
    },
}

_HOOK_NAMES = {
    "setExtensionPrompt",
    "generateQuietPrompt",
    "generateRaw",
    "eventSource",
    "event_types",
    "SlashCommandParser",
    "SlashCommand",
    "SlashCommandArgument",
    "SlashCommandNamedArgument",
    "getContext",
    "extension_settings",
    "saveChat",
    "saveSettingsDebounced",
    "saveMetadataDebounced",
    "chat",
    "chat_metadata",
    "writeExtensionField",
}
_LEDGER_NAMES = {
    "saveWorldInfo",
    "createWorldInfoEntry",
    "deleteWorldInfoEntry",
    "loadWorldInfo",
    "getSortedEntries",
}
_LEDGER_WRITE_NAMES = {
    "saveWorldInfo",
    "createWorldInfoEntry",
    "deleteWorldInfoEntry",
}
_LEDGER_BITS = ("world-info.js", "inventory")
_PAGE_BITS = (
    "popup.js",
    "power-user.js",
    "RossAscends",
    "jquery",
    "openai.js",
    "secrets.js",
    "group-chats.js",
    "textgen-settings.js",
)

_LEDGER_NOTE = {
    "saveWorldInfo": "authored lore (NCE), not a live write from an extension",
    "createWorldInfoEntry": "authored lore (NCE), not a live write from an extension",
    "deleteWorldInfoEntry": "authored lore (NCE), not a live write from an extension",
    "loadWorldInfo": "authored lore (NCE)",
    "getSortedEntries": "authored lore (NCE)",
}

_SURFACE_CACHE: Optional[Dict[str, object]] = None


class StExtensionScanError(ValueError):
    """The path is not an extension directory we can scan."""


def load_surface() -> Dict[str, object]:
    global _SURFACE_CACHE
    if _SURFACE_CACHE is not None:
        return _SURFACE_CACHE
    surface_path = resource_root() / "frontend" / "public" / "et-st" / "surface.json"
    if surface_path.is_file():
        try:
            _SURFACE_CACHE = json.loads(surface_path.read_text(encoding="utf-8"))
            return _SURFACE_CACHE
        except (OSError, json.JSONDecodeError):
            pass
    _SURFACE_CACHE = {"modules": {}, "implemented_exports": []}
    return _SURFACE_CACHE


def surface_module_exports() -> Tuple[Dict[str, Set[str]], Set[str]]:
    data = load_surface()
    raw_mods = data.get("modules") if isinstance(data.get("modules"), dict) else {}
    by_basename: Dict[str, Set[str]] = {k: set(v) for k, v in FACADE_EXPORTS.items()}
    for rel, exports in raw_mods.items():
        if not isinstance(exports, list):
            continue
        base = str(rel).rstrip("/").split("/")[-1]
        by_basename.setdefault(base, set()).update(str(x) for x in exports)
        by_basename.setdefault(str(rel), set()).update(str(x) for x in exports)
    impl_raw = data.get("implemented_exports") if isinstance(data.get("implemented_exports"), list) else []
    impl_set: Set[str] = set(str(x) for x in impl_raw)
    for names in FACADE_EXPORTS.values():
        impl_set.update(names)
    return by_basename, impl_set


def facade_key(specifier: str) -> Optional[str]:
    """Map a SillyTavern import URL onto a known surface or facade module name."""
    text = str(specifier or "").replace("\\", "/").split("?", 1)[0]
    name = text.rstrip("/").split("/")[-1]
    if name in FACADE_EXPORTS:
        return name
    by_base, _ = surface_module_exports()
    if name in by_base:
        return name
    return None


def classify_gap(specifier: str, export_name: str = "") -> str:
    """hook, page, or ledger."""
    spec = str(specifier or "").replace("\\", "/")
    export = str(export_name or "").strip()
    if export in _LEDGER_NAMES or any(bit in spec for bit in _LEDGER_BITS):
        return "ledger"
    if export in _HOOK_NAMES:
        return "hook"
    if any(bit in spec for bit in _PAGE_BITS):
        return "page"
    if export in {"renderExtensionTemplateAsync", "dragElement", "toastr"}:
        return "page"
    return "page"


def ledger_field(export_name: str, specifier: str) -> str:
    export = str(export_name or "").strip()
    if export in _LEDGER_NOTE:
        return _LEDGER_NOTE[export]
    if "world-info" in specifier.replace("\\", "/"):
        return "authored lore (NCE)"
    if "inventory" in specifier.replace("\\", "/"):
        return "inventory"
    return "simulation state (SQLite), not extension text"


def _export_name(piece: str) -> str:
    text = piece.strip()
    if not text or text.startswith("type "):
        text = text[5:].strip() if text.startswith("type ") else text
    if not text:
        return ""
    left = re.split(r"\s+as\s+", text, maxsplit=1)[0].strip()
    if left in {"*", "default"} or left.startswith("*"):
        return ""
    return left


def _named_imports(clause: str) -> List[str]:
    match = _NAMED.search(clause)
    if not match:
        return []
    names = []
    for piece in match.group(1).split(","):
        name = _export_name(piece)
        if name:
            names.append(name)
    return names


def _iter_js(root: Path) -> Iterable[Path]:
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        if path.suffix.lower() not in {".js", ".mjs", ".jsx"}:
            continue
        if any(part in _SKIP_DIRS for part in path.parts):
            continue
        yield path


def _resolve_inside(root: Path, source: Path, specifier: str) -> Optional[Path]:
    if not specifier.startswith("."):
        return None
    target = (source.parent / specifier).resolve()
    candidates = [target]
    if target.suffix == "":
        candidates.extend(target.with_suffix(ext) for ext in (".js", ".mjs", ".jsx"))
    for candidate in candidates:
        try:
            candidate.relative_to(root.resolve())
        except ValueError:
            continue
        if candidate.is_file():
            return candidate
    return None


def scan_extension_dir(path: str) -> dict:
    """Scan one extension directory. Does not execute JavaScript."""
    root = Path(str(path or "").strip()).expanduser()
    try:
        root = root.resolve()
    except OSError as ex:
        raise StExtensionScanError(f"Could not read that folder: {ex}") from ex
    if not root.is_dir():
        raise StExtensionScanError("That path is not a folder.")
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise StExtensionScanError("No manifest.json in that folder.")
    try:
        manifest_data = json.loads(manifest_path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, json.JSONDecodeError):
        manifest_data = {}
    if isinstance(manifest_data, dict) and manifest_data.get("requires"):
        raise StExtensionScanError("This extension requires SillyTavern server plugins, which are disabled.")

    resolved: List[dict] = []
    missing: List[dict] = []
    seen: Set[Tuple[str, str, str]] = set()

    for source in _iter_js(root):
        try:
            text = source.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in _IMPORT_FROM.finditer(text):
            clause, specifier = match.group(1), match.group(2)
            _record(
                root,
                source,
                specifier,
                _named_imports(clause),
                resolved,
                missing,
                seen,
            )
        for match in _IMPORT_BARE.finditer(text):
            specifier = match.group(1)
            if _IMPORT_FROM.search(f"import x from '{specifier}'"):
                continue
            _record(root, source, specifier, [], resolved, missing, seen)

    missing.sort(key=lambda row: (row["kind"], row["specifier"], row.get("export") or ""))
    return {
        "root": str(root),
        "resolved": resolved,
        "missing": missing,
        "checklist": port_checklist(missing),
    }


def _record(
    root: Path,
    source: Path,
    specifier: str,
    names: List[str],
    resolved: List[dict],
    missing: List[dict],
    seen: Set[Tuple[str, str, str]],
) -> None:
    rel = str(source.relative_to(root)).replace("\\", "/")
    internal = _resolve_inside(root, source, specifier)
    if internal is not None:
        token = (rel, specifier, "")
        if token not in seen:
            seen.add(token)
            resolved.append({
                "file": rel,
                "specifier": specifier,
                "via": str(internal.relative_to(root)).replace("\\", "/"),
            })
        return

    by_base, _impl_set = surface_module_exports()
    key_name = facade_key(specifier)
    if key_name:
        strict_facade = FACADE_EXPORTS.get(key_name)
        exports = strict_facade if strict_facade is not None else by_base.get(key_name, set())
        is_page_module = any(bit in specifier.replace("\\", "/") for bit in _PAGE_BITS) and strict_facade is None
        if not names:
            token = (rel, specifier, "")
            if token not in seen:
                seen.add(token)
                resolved.append({"file": rel, "specifier": specifier, "via": key_name})
            return
        for name in names:
            token = (rel, specifier, name)
            if token in seen:
                continue
            seen.add(token)
            if name in _LEDGER_WRITE_NAMES:
                missing.append({
                    "file": rel,
                    "specifier": specifier,
                    "export": name,
                    "kind": "ledger",
                    "ledger": ledger_field(name, specifier),
                })
            elif is_page_module:
                missing.append({
                    "file": rel,
                    "specifier": specifier,
                    "export": name,
                    "kind": "page",
                })
            elif name in exports and (strict_facade is not None or name in _impl_set):
                resolved.append({
                    "file": rel,
                    "specifier": specifier,
                    "export": name,
                    "via": key_name,
                })
            else:
                kind = classify_gap(specifier, name)
                row = {
                    "file": rel,
                    "specifier": specifier,
                    "export": name,
                    "kind": kind,
                }
                if kind == "ledger":
                    row["ledger"] = ledger_field(name, specifier)
                missing.append(row)
        return

    labels = names or [""]
    for name in labels:
        token = (rel, specifier, name)
        if token in seen:
            continue
        seen.add(token)
        kind = classify_gap(specifier, name)
        row = {"file": rel, "specifier": specifier, "kind": kind}
        if name:
            row["export"] = name
        if kind == "ledger":
            row["ledger"] = ledger_field(name, specifier)
        missing.append(row)


def port_checklist(missing: List[dict]) -> str:
    """One page a person can follow when the runner cannot finish the extension."""
    lines = [
        "# Port this extension onto ElephantTavern hooks",
        "",
        "Write an Extension subclass. Do not import /script.js.",
        "A successful port puts text in <extension_prompt> and does not change HP or inventory.",
        "",
    ]
    if not missing:
        lines.append("The facade already covers every import this folder names.")
        lines.append("If the page is still blank, the script is querying a SillyTavern DOM node.")
        return "\n".join(lines) + "\n"
    for kind, title in (
        ("hook", "Map onto an existing hook"),
        ("page", "Needs a SillyTavern page element"),
        ("ledger", "Refused: this is simulation state"),
    ):
        rows = [row for row in missing if row.get("kind") == kind]
        if not rows:
            continue
        lines.append(f"## {title}")
        lines.append("")
        for row in rows:
            export = row.get("export") or ""
            label = f"`{export}` from `{row['specifier']}`" if export else f"`{row['specifier']}`"
            lines.append(f"- {label} ({row.get('file')})")
            if kind == "hook":
                lines.append("  - Use contribute, on_turn, commands, notebook, or quiet.")
            elif kind == "ledger":
                lines.append(f"  - Owned by {row.get('ledger') or 'SQLite'}. Do not write it from the extension.")
            else:
                lines.append("  - The runner has no matching DOM node. Rebuild the control on our page, or skip it.")
        lines.append("")
    return "\n".join(lines)
