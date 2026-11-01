"""Generate the SillyTavern module surface from a reference SillyTavern tree.

Reads export identifiers (names only — no implementation code is copied) from
SillyTavern's ``public/script.js``, ``public/lib.js``, and ``public/scripts/**``,
plus DOM element IDs from ``public/index.html``.

Writes:
  - ``frontend/public/et-st/surface.json``
  - Every generated module file under ``frontend/public/`` (``/script.js``,
    ``/lib.js``, ``/scripts/**``) re-exporting implemented symbols from
    ``/et-st/impl.js`` and binding remaining symbols to telemetry-recording
    safe stubs.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Set

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_EXPORT_DECL = re.compile(
    r"^\s*export\s+(?:async\s+)?(?:function\*?|const|let|var|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)",
    re.MULTILINE,
)
_EXPORT_LIST = re.compile(
    r"export\s*\{([^}]+)\}(?:\s*from\s*['\"][^'\"]+['\"])?",
    re.MULTILINE | re.DOTALL,
)
_EXPORT_STAR = re.compile(
    r"export\s*\*\s*as\s+([A-Za-z_$][A-Za-z0-9_$]*)\s+from\s*['\"][^'\"]+['\"]",
    re.MULTILINE,
)
_EXPORT_DEFAULT = re.compile(r"^\s*export\s+default\b", re.MULTILINE)
_HTML_ID = re.compile(r'\bid=["\']([A-Za-z0-9_:-]+)["\']')

_JS_RESERVED = {
    "default",
    "from",
    "as",
    "type",
    "function",
    "class",
    "const",
    "let",
    "var",
    "if",
    "else",
    "for",
    "while",
    "return",
    "import",
    "export",
}

IMPL_EXPORTS: Set[str] = {
    "eventSource",
    "event_types",
    "extension_prompt_types",
    "extension_prompt_roles",
    "setExtensionPrompt",
    "generateQuietPrompt",
    "generateRaw",
    "saveChat",
    "saveChatConditional",
    "saveChatDebounced",
    "saveSettings",
    "saveSettingsDebounced",
    "saveMetadata",
    "saveMetadataDebounced",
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
    "SlashCommandEnumValue",
    "SlashCommandScope",
    "SlashCommandClosure",
    "SlashCommandAbortController",
    "ARGUMENT_TYPE",
    "enumTypes",
    "commonEnumProviders",
    "enumIcons",
    "executeSlashCommands",
    "executeSlashCommandsWithOptions",
    "registerSlashCommand",
    "activateSendButtons",
    "deactivateSendButtons",
    "is_send_press",
    "streamingProcessor",
    "animation_duration",
    "animation_easing",
    "getMaxPromptTokens",
    "getContext",
    "extension_settings",
    "renderExtensionTemplate",
    "renderExtensionTemplateAsync",
    "writeExtensionField",
    "getApiUrl",
    "doExtrasFetch",
    "modules",
    "ModuleWorkerWrapper",
    "openThirdPartyExtensionMenu",
    "runGenerationInterceptors",
    "LoadLocal",
    "SaveLocal",
    "LoadLocalBool",
    "getStringHash",
    "debounce",
    "throttle",
    "delay",
    "waitUntilCondition",
    "extractAllWords",
    "isTrueBoolean",
    " uuidv4",
    "uuidv4",
    "escapeRegex",
    "unescapeRegex",
    "onlyUnique",
    " equalsIgnoreCaseAndAccents",
    "equalsIgnoreCaseAndAccents",
    "getCharaFilename",
    " parseRegexFromString",
    "parseRegexFromString",
    "slash_commands",
    "is_group_generating",
    "selected_group",
    "groups",
    "openGroupById",
    "loadMovingUIState",
    "power_user",
    "dragElement",
    "getTextTokens",
    "getTokenCount",
    "getTokenCountAsync",
    "tokenizers",
    "debounce_timeout",
    "removeReasoningFromString",
    "MacrosParser",
    "macros",
    "MacroCategory",
    "registerMacro",
    "evaluateMacros",
    "countWebLlmTokens",
    "generateWebLlmChatPrompt",
    "getWebLlmContextSize",
    "isWebLlmSupported",
    "Popup",
    "callGenericPopup",
    "callPopup",
    "POPUP_TYPE",
    "POPUP_RESULT",
    "world_info",
    "world_names",
    "loadWorldInfo",
    "saveWorldInfo",
    "getSortedEntries",
    "createWorldInfoEntry",
    "deleteWorldInfoEntry",
    "getWorldInfoPrompt",
    " getRegexedString",
    "getRegexedString",
    "regex_placement",
    "main_api",
    "online_status",
    "system_messages",
    "system_message_types",
    "sendSystemMessage",
    "addOneMessage",
    "reloadCurrentChat",
    "clearChat",
    "deleteLastMessage",
    "Generate",
    "user_avatar",
    "messageFormatting",
    "CONNECT_API_MAP",
    "amount_gen",
    "createRawPrompt",
    "getCharacterCardFields",
    "getMaxContextSize",
    "scrollChatToBottom",
    "fixToastrForDialogs",
    "getTopmostModalLayer",
    "toggleDrawer",
    "copyText",
    "download",
    "parseJsonFile",
    "stringToRange",
    "trimToEndSentence",
    "setCharacterId",
    "setCharacterName",
    "formatInstructModePrompt",
    "getRegexScripts",
    "runRegexScript",
    "itemizedPrompts",
    "openGroupId",
    "EventEmitter",
    "$",
    "jQuery",
    "toastr",
    "DOMPurify",
    "Handlebars",
    "moment",
    "showdown",
    "lodash",
    "_",
    "Fuse",
    "localforage",
    "Popper",
}

IMPL_EXPORTS = {x.strip() for x in IMPL_EXPORTS if x.strip()}


def parse_exports_from_source(text: str) -> Set[str]:
    names: Set[str] = set()
    cleaned = re.sub(r"//.*?$", "", text, flags=re.MULTILINE)
    cleaned = re.sub(r"/\*[\s\S]*?\*/", "", cleaned)
    for m in _EXPORT_DECL.finditer(cleaned):
        ident = m.group(1).strip()
        if ident and ident not in _JS_RESERVED:
            names.add(ident)
    for m in _EXPORT_STAR.finditer(cleaned):
        ident = m.group(1).strip()
        if ident and ident not in _JS_RESERVED:
            names.add(ident)
    for m in _EXPORT_LIST.finditer(cleaned):
        block = m.group(1)
        for part in block.split(","):
            piece = part.strip()
            if not piece:
                continue
            if piece.startswith("type "):
                piece = piece[5:].strip()
            tokens = re.split(r"\s+as\s+", piece)
            exported = tokens[-1].strip()
            if re.match(r"^[A-Za-z_$][A-Za-z0-9_$]*$", exported) and exported not in _JS_RESERVED:
                names.add(exported)
    return names


def should_include_public_js(rel_posix: str) -> bool:
    if rel_posix in {"script.js", "lib.js"}:
        return True
    if not rel_posix.startswith("scripts/"):
        return False
    if rel_posix.startswith("scripts/extensions/"):
        parts = rel_posix.split("/")
        if len(parts) == 3 and parts[2] == "shared.js":
            return True
        if len(parts) >= 4 and parts[2] in {"quick-reply", "regex", "memory", "vectors", "tts", "caption", "expressions", "translate", "assets", "gallery", "attachments", "token-counter", "connection-manager", "stable-diffusion"}:
            return True
        return False
    return True


def extract_surface(st_public: Path) -> Dict[str, Any]:
    modules: Dict[str, List[str]] = {}
    has_default: Dict[str, bool] = {}

    for js_file in sorted(st_public.rglob("*.js")):
        rel = str(js_file.relative_to(st_public)).replace("\\", "/")
        if not should_include_public_js(rel):
            continue
        try:
            src = js_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        exports = parse_exports_from_source(src)
        if rel == "script.js":
            exports |= {
                "eventSource",
                "event_types",
                "extension_prompt_types",
                "extension_prompt_roles",
                "setExtensionPrompt",
                "generateQuietPrompt",
                "generateRaw",
                "saveChat",
                "saveChatConditional",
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
            }
        elif rel == "scripts/extensions.js":
            exports |= {
                "getContext",
                "extension_settings",
                "renderExtensionTemplate",
                "renderExtensionTemplateAsync",
                "saveMetadataDebounced",
                "writeExtensionField",
                "getApiUrl",
                "doExtrasFetch",
                "modules",
                "ModuleWorkerWrapper",
                "openThirdPartyExtensionMenu",
                "runGenerationInterceptors",
                "generateQuietPrompt",
                "generateRaw",
                "setExtensionPrompt",
                "saveChat",
                "saveSettingsDebounced",
                "eventSource",
                "event_types",
            }
        elif rel == "lib.js":
            exports |= {
                "jQuery",
                "$",
                "toastr",
                "DOMPurify",
                "Handlebars",
                "moment",
                "showdown",
                "lodash",
                "Fuse",
                "localforage",
                "Popper",
            }
        modules[rel] = sorted(exports)
        if _EXPORT_DEFAULT.search(src):
            has_default[rel] = True

    index_html = st_public / "index.html"
    dom_ids: List[str] = []
    if index_html.is_file():
        html_text = index_html.read_text(encoding="utf-8", errors="replace")
        dom_ids = sorted(set(_HTML_ID.findall(html_text)))

    return {
        "modules": modules,
        "default_exports": sorted(k for k, v in has_default.items() if v),
        "implemented_exports": sorted(IMPL_EXPORTS),
        "dom_ids": dom_ids,
    }


def render_module_source(rel: str, export_names: List[str], include_default: bool) -> str:
    impl_names = [n for n in export_names if n in IMPL_EXPORTS]
    stub_names = [n for n in export_names if n not in IMPL_EXPORTS]

    lines = [
        "/**",
        f" * Generated SillyTavern compatibility surface for /{rel}.",
        " * Names only — delegates implemented hooks to /et-st/impl.js and stubs the rest.",
        " */",
        'import * as __impl from "/et-st/impl.js";',
        "",
    ]
    for name in impl_names:
        lines.append(f"export const {name} = __impl.{name};")
    for name in stub_names:
        lines.append(f'export const {name} = __impl.__etStub("{rel}", "{name}");')
    if include_default:
        if impl_names:
            lines.append(f"export default __impl.{impl_names[0]};")
        else:
            lines.append(f'export default __impl.__etStub("{rel}", "default");')
    lines.append("")
    return "\n".join(lines)


def write_generated_surface(surface: Dict[str, Any], public_root: Path) -> None:
    et_st_dir = public_root / "et-st"
    et_st_dir.mkdir(parents=True, exist_ok=True)
    (et_st_dir / "surface.json").write_text(
        json.dumps(surface, indent=2, sort_keys=True),
        encoding="utf-8",
    )

    default_set = set(surface.get("default_exports") or [])
    for rel, names in (surface.get("modules") or {}).items():
        target = public_root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        code = render_module_source(rel, list(names), rel in default_set)
        target.write_text(code, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate SillyTavern module surface.")
    parser.add_argument("--st-repo", type=str, default="")
    args = parser.parse_args()

    if args.st_repo:
        st_repo = Path(args.st_repo)
    else:
        from scripts.st_ext_corpus import default_corpus_dir, ensure_st_repo

        st_repo = ensure_st_repo(default_corpus_dir())

    st_public = st_repo / "public"
    if not st_public.is_dir():
        raise SystemExit(f"Missing public/ directory in {st_repo}")

    surface = extract_surface(st_public)
    public_root = ROOT / "frontend" / "public"
    write_generated_surface(surface, public_root)
    print(
        f"Generated {len(surface['modules'])} modules and {len(surface['dom_ids'])} DOM ids into {public_root}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
