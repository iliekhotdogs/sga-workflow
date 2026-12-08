"""Reviewer fallback order: which agent reviews when the reserved reviewer is unavailable (C5)."""

from pathlib import Path
from typing import Callable, List, Optional, Set

from atlas_bots import load_models

DEFAULT_FALLBACK = ("codex", "claude", "gemini")


def load_fallback(kit_root: Path) -> List[str]:
    """Agent IDs from `review_fallback` in models.json, in preference order."""
    return list(load_models(kit_root).get("review_fallback", DEFAULT_FALLBACK))


def next_review_agent(fallback_agents: List[str], author_vendors: Set[str],
                      unavailable_agents: Set[str], vendor_of: Callable[[str], str]) -> Optional[str]:
    """First available agent whose vendor wrote none of the work, or None when none qualifies."""
    return next((agent for agent in fallback_agents
                 if agent not in unavailable_agents and vendor_of(agent) not in author_vendors), None)
