"""Generate and validate evidence-backed learning storyboards."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


VISUAL_TYPES = {"graphic", "chart", "semantic_map", "diagram"}
LAYERS = {"overview", "intent", "architecture", "implementation"}


class StoryboardValidationError(ValueError):
    """Raised when generated storyboard content cannot be rendered safely."""


DEFAULT_AI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_AI_MODEL = "gpt-4o-mini"


@dataclass(frozen=True)
class AISettings:
    base_url: str
    api_key: str
    model: str

    @classmethod
    def from_env(cls) -> "AISettings":
        api_key = (
            os.getenv("AI_API_KEY", "").strip()
            or os.getenv("CARTOGRAPH_API_KEY", "").strip()
            or os.getenv("OPENAI_API_KEY", "").strip()
        )
        if not api_key:
            raise ValueError("Set AI_API_KEY (or CARTOGRAPH_API_KEY / OPENAI_API_KEY)")
        base_url = os.getenv("AI_BASE_URL", "").strip() or DEFAULT_AI_BASE_URL
        model = os.getenv("AI_MODEL", "").strip() or DEFAULT_AI_MODEL
        return cls(base_url, api_key, model)


def _strip_code_fences(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return cleaned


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
        return json.loads(_strip_code_fences(content))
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
            require(scene.get("visual", {}).get("type") in VISUAL_TYPES, f"{path}.visual.type must be one of {', '.join(sorted(VISUAL_TYPES))}")
            require(isinstance(scene.get("visual", {}).get("description"), str) and scene["visual"]["description"].strip(), f"{path}.visual.description must specify deterministic rendering content")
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
    storyboard = run(
        "Instructional designer: return JSON matching storyboard contract. Include opening_summary and sections (exact count matching input intent_groups). Each section has relevance and scenes; within each section, layers progress overview, intent, architecture, implementation. Each scene has layer, visual {type, description}, narration, evidence_ids. Supported visual types: graphic, chart, semantic_map, diagram (use 'Step A -> Step B -> Step C' for diagrams and 'Label: Value' pairs for charts). Cite only supplied evidence IDs; no invented facts.",
        {"change_model": change_model, "change_explanation": analysis},
    )
    validate_storyboard(storyboard, change_model)
    return storyboard
