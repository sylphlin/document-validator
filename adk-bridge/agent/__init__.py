"""Ultra-thin ADK 2.x bridge exposing the canonical document-validator skill."""

from .agent import app, build_agent, root_agent

__all__ = ["app", "build_agent", "root_agent"]
