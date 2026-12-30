"""Explicit failure types for the parsing pipeline.

Parsing is LLM-only by design: there are no heuristic fallbacks that quietly
produce a degraded result. Whenever an LLM is required but unavailable, or a
stage fails, one of these errors propagates to the API layer and surfaces in
the UI.
"""
from __future__ import annotations


class ParsingError(RuntimeError):
    """Base class for parsing-pipeline failures."""


class LLMNotConfiguredError(ParsingError):
    """No LLM provider is configured, so an LLM-only stage cannot run."""
