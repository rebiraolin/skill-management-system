"""Vercel entrypoint: expose the FastAPI app from the src/ package.

Vercel's Python runtime imports this file from the project root, and the
package lives under src/, so the path has to be added before the import.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))
from skill_gap_system.api.main import app  # noqa: F401
