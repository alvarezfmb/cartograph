"""Generate and validate evidence-backed learning storyboards."""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


VISUAL_TYPES = {"graphic", "chart", "semantic_map", "diagram", "code"}
LAYERS = {"overview", "intent", "architecture", "implementation"}


class StoryboardValidationError(ValueError):
    """Raised when generated storyboard content cannot be rendered safely."""


DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"

DEFAULT_AI_BASE_URL = DEFAULT_GEMINI_BASE_URL
DEFAULT_AI_MODEL = DEFAULT_GEMINI_MODEL


@dataclass(frozen=True)
class AISettings:
    base_url: str
    api_key: str
    model: str

    @classmethod
    def from_env(cls) -> "AISettings":
        ai_key = os.getenv("AI_API_KEY", "").strip()
        gemini_key = os.getenv("GEMINI_API_KEY", "").strip()
        cartograph_key = os.getenv("CARTOGRAPH_API_KEY", "").strip()
        openai_key = os.getenv("OPENAI_API_KEY", "").strip()
        api_key = ai_key or gemini_key or cartograph_key or openai_key
        if not api_key:
            raise ValueError("Set GEMINI_API_KEY (or AI_API_KEY / CARTOGRAPH_API_KEY / OPENAI_API_KEY)")

        explicit_url = os.getenv("AI_BASE_URL", "").strip()
        explicit_model = os.getenv("AI_MODEL", "").strip()
        if explicit_url:
            base_url = explicit_url
            default_model = DEFAULT_GEMINI_MODEL if "generativelanguage.googleapis.com" in base_url else DEFAULT_OPENAI_MODEL
            model = explicit_model or default_model
        elif not ai_key and not gemini_key and not cartograph_key and openai_key:
            base_url = DEFAULT_OPENAI_BASE_URL
            model = explicit_model or DEFAULT_OPENAI_MODEL
        else:
            base_url = DEFAULT_GEMINI_BASE_URL
            model = explicit_model or DEFAULT_GEMINI_MODEL
        return cls(base_url, api_key, model)


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return cleaned


def _parse_json_lenient(text: str) -> dict[str, Any]:
    cleaned = _strip_code_fences(text)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        fixed = re.sub(r",(\s*[}\]])", r"\1", cleaned)
        return json.loads(fixed)


def _request_role(settings: AISettings, role: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        settings.base_url.rstrip("/") + "/chat/completions",
        data=json.dumps({
            "model": settings.model,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": role}, {"role": "user", "content": json.dumps(payload)}],
        }).encode(),
        headers={"Authorization": f"Bearer {settings.api_key}", "Content-Type": "application/json"},
    )
    try:
        with urlopen(request, timeout=90) as response:
            result = json.loads(response.read())
    except HTTPError as exc:
        detail = ""
        try:
            detail = exc.read().decode("utf-8", errors="replace").strip().replace(settings.api_key, "[REDACTED]")
        except OSError:
            detail = ""
        suffix = f": {detail[:240]}" if detail else ""
        raise RuntimeError(f"Storyboard AI request failed with HTTP {exc.code}{suffix}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Storyboard AI request failed: {exc}") from exc
    try:
        content = result["choices"][0]["message"]["content"]
        return _parse_json_lenient(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
        raise RuntimeError("AI role returned invalid JSON; retry with a valid storyboard response") from exc


def validate_storyboard(storyboard: dict[str, Any], change_model: dict[str, Any]) -> None:
    """Validate required structure, progression, visuals, and evidence references."""
    def require(condition: bool, message: str) -> None:
        if not condition:
            raise StoryboardValidationError(message)

    require(isinstance(storyboard, dict), "Storyboard must be a JSON object")
    require(isinstance(storyboard.get("opening_summary"), str) and storyboard["opening_summary"].strip(), "opening_summary must be non-empty text")
    groups = change_model.get("intent_groups", [])
    require(isinstance(groups, list) and groups, "Change model must contain intent_groups")
    sections = storyboard.get("sections")
    require(isinstance(sections, list) and len(sections) == len(groups), "sections must contain one section for each input intent group")
    evidence_ids = {str(item.get("id")) for item in change_model.get("evidence", []) if isinstance(item, dict) and item.get("id") is not None}
    evidence_ids.update(str(item.get("id")) for group in groups if isinstance(group, dict) for item in group.get("evidence", []) if isinstance(item, dict) and item.get("id") is not None)
    layer_order = {name: index for index, name in enumerate(("overview", "intent", "architecture", "implementation"))}
    for section_index, section in enumerate(sections):
        require(isinstance(section, dict), f"sections[{section_index}] must be an object")
        require(isinstance(section.get("relevance"), str) and section["relevance"].strip(), f"sections[{section_index}].relevance must explain why the intent matters")
        scenes = section.get("scenes")
        require(isinstance(scenes, list) and scenes, f"sections[{section_index}].scenes must be a non-empty list")
        layers_seen: list[int] = []
        for scene_index, scene in enumerate(scenes):
            path = f"sections[{section_index}].scenes[{scene_index}]"
            require(isinstance(scene, dict), f"{path} must be an object")
            visual = scene.get("visual")
            require(isinstance(visual, dict), f"{path}.visual must be an object")
            vtype = visual.get("type")
            require(vtype in VISUAL_TYPES, f"{path}.visual.type must be one of {', '.join(sorted(VISUAL_TYPES))}")
            vdesc = visual.get("description")
            require(isinstance(vdesc, str) and vdesc.strip(), f"{path}.visual.description must specify deterministic rendering content")
            if vtype == "chart":
                has_metrics = isinstance(visual.get("metrics"), list) and len(visual["metrics"]) >= 2
                has_numbers = len(re.findall(r"\d+(?:\.\d+)?", vdesc)) >= 2
                require(has_metrics or has_numbers, f"{path}.visual chart requires real numeric Label: Value pairs or metrics; use graphic or code when there are no numeric metrics")
            require(isinstance(scene.get("narration"), str) and scene["narration"].strip(), f"{path}.narration must be non-empty text")
            layer = scene.get("layer")
            require(layer in LAYERS, f"{path}.layer must be one of {', '.join(sorted(LAYERS))}")
            layers_seen.append(layer_order[layer])
            refs = scene.get("evidence_ids")
            require(isinstance(refs, list) and refs, f"{path}.evidence_ids must reference input evidence")
            require(all(str(ref) in evidence_ids for ref in refs), f"{path}.evidence_ids contains unknown IDs; use evidence from the change model")
        require(layers_seen == sorted(layers_seen), f"sections[{section_index}] scenes must progress from high-level layers toward implementation")


def create_storyboard(change_model: dict[str, Any], settings: AISettings | None = None, role_runner: Callable[[str, dict[str, Any]], dict[str, Any]] | None = None) -> dict[str, Any]:
    """Run change explanation and instructional design roles, then validate."""
    settings = settings or AISettings.from_env()
    def run(role: str, payload: dict[str, Any]) -> dict[str, Any]:
        return role_runner(role, payload) if role_runner else _request_role(settings, role, payload)

    analysis = run("Change explanation specialist: summarize each intent group using only supplied evidence; preserve evidence IDs. Return JSON.", {"change_model": change_model})
    designer_role = (
        "Instructional designer: return JSON matching storyboard contract. Include opening_summary and sections (exact count matching input intent_groups). "
        "Each section has relevance and scenes; within each section, layers progress overview, intent, architecture, implementation. "
        "Each scene has layer, visual {type, description, ...}, narration, evidence_ids. Cite only supplied evidence IDs; no invented facts.\n\n"
        "VISUAL SELECTION PROCESS — do NOT force specialized visuals where they do not fit. Choose the single clearest visual type per scene:\n"
        "1. 'code': Use whenever quoting or explaining concrete code, functions, signatures, or diff hunks (especially implementation scenes). "
        "Include 'file' (exact filename from cited evidence) and 'highlight' (array of 1-3 short exact tokens or lines from that evidence's diff to spotlight).\n"
        "2. 'diagram': Use ONLY when explaining a real multi-step execution or data flow. Put concise steps in 'steps' (array of 2-4 labels) or 'Step A -> Step B -> Step C' in 'description'.\n"
        "3. 'semantic_map': Use ONLY when showing how 3-5 distinct components relate to one central concept. Include a clear human-readable 'center' (2-4 words, NEVER an evidence ID like 'e1') and 'nodes' (array of 3-5 short labels).\n"
        "4. 'chart': Use ONLY when the diff has real quantitative counts/metrics to compare (e.g., 'Files Updated: 8, Tests Added: 3'). Never invent numbers or use 'chart' for non-numeric lists.\n"
        "5. 'graphic': Use for conceptual motivation, summaries, or before/after takeaways (optionally include 'points': array of 2-4 concise bullets)."
    )
    payload: dict[str, Any] = {"change_model": change_model, "change_explanation": analysis}
    for attempt in range(2):
        storyboard = run(designer_role, payload)
        try:
            validate_storyboard(storyboard, change_model)
            return storyboard
        except StoryboardValidationError as exc:
            if attempt == 1:
                raise
            payload = {**payload, "previous_validation_error": str(exc)}
    return storyboard
