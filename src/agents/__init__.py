"""
Agent module for LIDAR Research Agent.

Contains Mini-Agent adapter and custom tools.
"""

from src.agents.mini_agent_adapter import (
    MiniAgentBridge,
    OllamaAdapter,
    get_mini_agent_bridge,
    get_ollama_adapter,
)

__all__ = [
    "MiniAgentBridge",
    "OllamaAdapter",
    "get_mini_agent_bridge",
    "get_ollama_adapter",
]
