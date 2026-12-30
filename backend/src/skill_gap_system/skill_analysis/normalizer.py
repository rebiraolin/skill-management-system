"""Match exact catalogue names locally; use the LLM only for unresolved labels."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from skill_gap_system.parsing.errors import LLMNotConfiguredError
from skill_gap_system.shared.json_utils import coerce_list
from skill_gap_system.shared.llm.base import Message
from skill_gap_system.shared.llm.client import LLMClient
from skill_gap_system.shared.llm.json_task import complete_validated_json
from skill_gap_system.shared.llm.registry import Task
from skill_gap_system.skill_analysis.prompts import (
    NORMALIZE_SKILLS_SYSTEM_PROMPT,
    NORMALIZE_SKILLS_USER_TEMPLATE,
)
from skill_gap_system.skill_analysis.skill_graph import SkillGraphContext

logger = logging.getLogger(__name__)


@dataclass
class NormalizationResult:
    matched: dict[str, str] = field(default_factory=dict)  # label -> skill_key
    unmatched: list[str] = field(default_factory=list)

    def map_labels(self, labels: list[str]) -> tuple[list[str], list[str]]:
        """Split labels into (resolved_keys, still_unmatched)."""
        resolved = [self.matched[l] for l in labels if l in self.matched]
        unresolved = [l for l in labels if l not in self.matched]
        return resolved, unresolved


def _build_normalizer(graph: SkillGraphContext, input_labels: list[str]):
    # Case-insensitive lookups for both keys and labels
    lower_to_actual_key = {k.lower(): k for k in graph.keys}
    lower_to_actual_label = {l.lower(): l for l in input_labels}

    def build(data: object) -> NormalizationResult:
        if not isinstance(data, dict):
            raise TypeError(f"expected JSON object, got {type(data).__name__}")
        result = NormalizationResult()
        seen_labels: set[str] = set()
        
        for item in coerce_list(data.get("mappings")):
            if not isinstance(item, dict):
                continue
            raw_label = str(item.get("label", "")).strip()
            if not raw_label:
                continue
                
            # Fallback to case-insensitive label match
            label = lower_to_actual_label.get(raw_label.lower(), raw_label)
            if label in seen_labels:
                continue
            seen_labels.add(label)
            
            key = str(item.get("skill_key") or "").strip()
            # Fallback to case-insensitive key match
            if key and not graph.known(key):
                key = lower_to_actual_key.get(key.lower(), "")
                
            if key and graph.known(key):
                result.matched[label] = key
            else:
                # null, unknown key, or hallucinated key -> not a graph skill
                result.unmatched.append(label)
                
        return result

    return build


class SkillNormalizer:
    def __init__(self, llm_client: LLMClient | None, skill_graph: SkillGraphContext):
        self.llm_client = llm_client
        self.skill_graph = skill_graph

    async def normalize_labels(self, labels: list[str]) -> NormalizationResult:
        """Match exact catalogue names and known aliases before asking the LLM.

        Unresolved labels go to the model assigned to skill normalization.
        Provider failures are raised rather than silently losing skills; a
        task with NO model assigned degrades to "unmatched" instead.
        """
        deduped = list(dict.fromkeys(l.strip() for l in labels if l and l.strip()))
        if not deduped:
            return NormalizationResult()

        index = {}
        for key in sorted(self.skill_graph.keys):
            for name in (key, self.skill_graph.label(key)):
                index.setdefault(name.casefold(), set()).add(key)
        aliases = {"reactjs": "react", "postgresql": "postgres", "postgres": "postgres", "bash/shell": "bash", "sql fundamentals": "sql"}
        matched = {}
        for label in deduped:
            candidates = index.get(label.casefold(), set())
            if len(candidates) == 1:
                matched[label] = next(iter(candidates))
            elif not candidates and self.skill_graph.known(aliases.get(label.casefold(), "")):
                matched[label] = aliases[label.casefold()]
        unresolved = [label for label in deduped if label not in matched]
        if unresolved:
            # Jev first (no-op without TYPESAFE_API_KEY): one batched Choice
            # per label over code-shortlisted candidates plus a `none`
            # abstain, typed selection instead of free-form JSON mapping.
            # Anything still unresolved falls through to the LLM prompt below.
            from skill_gap_system.shared.jev import map_labels as jev_map_labels

            try:
                jev_matched, unresolved = await jev_map_labels(
                    unresolved, self.skill_graph
                )
                matched.update(jev_matched)
            except Exception:
                pass
        if not unresolved:
            return NormalizationResult(matched=matched)
        if self.llm_client is None:
            raise LLMNotConfiguredError(
                "No LLM provider is configured, so skill normalization cannot run."
            )

        from skill_gap_system.shared.llm.base import AllProvidersExhaustedError

        try:
            response = await complete_validated_json(
                self.llm_client,
                task=Task.SKILL_NORMALIZATION,
                messages=[
                    Message(role="system", content=NORMALIZE_SKILLS_SYSTEM_PROMPT),
                    Message(
                        role="user",
                        content=NORMALIZE_SKILLS_USER_TEMPLATE.format(
                            graph=self.skill_graph.render_for_prompt(),
                            labels="\n".join(f"- {l}" for l in unresolved),
                        ),
                    ),
                ],
                build=_build_normalizer(self.skill_graph, unresolved),
                temperature=0.0,
            )
        except AllProvidersExhaustedError as exc:
            if exc.attempts:
                raise
            # No model is assigned to normalization: exact matches and Jev
            # already did what they could, so report the rest as unmatched
            # instead of failing the whole parse.
            logger.warning(
                "No model assigned to skill normalization; %d label(s) left "
                "unmatched: %s",
                len(unresolved),
                ", ".join(unresolved[:10]),
            )
            return NormalizationResult(matched=matched, unmatched=unresolved)

        response.matched = {label: key for label, key in response.matched.items() if label in unresolved}
        response.matched.update(matched)
        response.unmatched = [label for label in response.unmatched if label in unresolved]
        # Anything the model dropped entirely counts as unmatched.
        for label in deduped:
            if label not in response.matched and label not in response.unmatched:
                response.unmatched.append(label)
        return response
