"""
LLM adapter for Mini-Agent framework.

Provides Anthropic-compatible interface for LLM models (Ollama/OpenRouter),
enabling Mini-Agent to use GPT-OSS, Qwen3, DeepSeek, etc.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import structlog

from src.core.config import settings
from src.services.llm_client import LLMClientProtocol, get_llm_client

if TYPE_CHECKING:
    from src.services.llm_client import LLMClientProtocol

logger = structlog.get_logger(__name__)


@dataclass
class Message:
    """Chat message compatible with Mini-Agent."""

    role: str  # 'user', 'assistant', 'system'
    content: str
    name: str | None = None
    tool_calls: list[dict] | None = None
    tool_call_id: str | None = None


@dataclass
class ChatCompletion:
    """Chat completion response compatible with Mini-Agent."""

    id: str
    model: str
    choices: list[dict]
    usage: dict


@dataclass
class ModelConfig:
    """Configuration for an Ollama model."""

    name: str
    context_length: int = 32768
    supports_tools: bool = True
    supports_vision: bool = False
    temperature: float = 0.7


class LLMAdapter:
    """
    Adapter to make LLM clients compatible with Mini-Agent framework.

    Mini-Agent expects an Anthropic-like API interface.
    This adapter translates between the interfaces.
    Supports both Ollama and OpenRouter providers.
    """

    # Model configurations
    MODELS = {
        "gpt-oss": ModelConfig(
            name="gpt-oss",
            context_length=32768,
            supports_tools=True,
            temperature=0.7,
        ),
        "qwen3": ModelConfig(
            name="qwen3",
            context_length=32768,
            supports_tools=True,
            temperature=0.3,
        ),
        "deepseek-ocr:3b": ModelConfig(
            name="deepseek-ocr:3b",
            context_length=4096,
            supports_tools=False,
            supports_vision=True,
            temperature=0.1,
        ),
        # OpenRouter models
        "deepseek/deepseek-v3.2": ModelConfig(
            name="deepseek/deepseek-v3.2",
            context_length=131072,
            supports_tools=True,
            temperature=0.7,
        ),
        "qwen/qwen3-vl-8b-instruct": ModelConfig(
            name="qwen/qwen3-vl-8b-instruct",
            context_length=32768,
            supports_tools=False,
            supports_vision=True,
            temperature=0.1,
        ),
    }

    def __init__(
        self,
        model: str = "gpt-oss",
        llm_client: "LLMClientProtocol | None" = None,
    ):
        self.model = model
        self._client = llm_client
        self.config = self.MODELS.get(model, self.MODELS["gpt-oss"])
        self._conversation_history: list[Message] = []

    @property
    def client(self) -> "LLMClientProtocol":
        """Get or create LLM client based on provider setting."""
        if self._client is None:
            self._client = get_llm_client()
        return self._client

    async def chat(
        self,
        messages: list[dict | Message],
        tools: list[dict] | None = None,
        temperature: float | None = None,
        max_tokens: int = 2048,
        stream: bool = False,
    ) -> ChatCompletion | AsyncIterator[dict]:
        """
        Send chat request to Ollama model.

        Compatible with Mini-Agent's expected interface.

        Args:
            messages: List of chat messages
            tools: Tool definitions (for function calling)
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            stream: Whether to stream response

        Returns:
            ChatCompletion or async iterator of stream chunks
        """
        # Convert messages to Ollama format
        ollama_messages = self._convert_messages(messages)

        # Build system prompt with tools if provided
        system_prompt = None
        if tools:
            system_prompt = self._build_tool_system_prompt(tools)

        # Get temperature from config if not provided
        temp = temperature if temperature is not None else self.config.temperature

        if stream:
            return self._stream_response(
                ollama_messages,
                system_prompt,
                temp,
                max_tokens,
            )
        else:
            return await self._complete(
                ollama_messages,
                system_prompt,
                temp,
                max_tokens,
                tools,
            )

    async def _complete(
        self,
        messages: list[dict],
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
        tools: list[dict] | None,
    ) -> ChatCompletion:
        """Complete chat request."""
        import time
        import uuid

        # Combine messages into single prompt if needed
        prompt = self._messages_to_prompt(messages)

        response = await self.client.generate(
            prompt=prompt,
            model=self.model,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        # Parse tool calls if tools were provided
        tool_calls = None
        content = response.content

        if tools:
            tool_calls, content = self._parse_tool_calls(response.content, tools)

        return ChatCompletion(
            id=str(uuid.uuid4()),
            model=self.model,
            choices=[
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": content,
                        "tool_calls": tool_calls,
                    },
                    "finish_reason": "tool_calls" if tool_calls else "stop",
                }
            ],
            usage={
                "prompt_tokens": 0,  # Not available from Ollama
                "completion_tokens": response.tokens_used,
                "total_tokens": response.tokens_used,
            },
        )

    async def _stream_response(
        self,
        messages: list[dict],
        system_prompt: str | None,
        temperature: float,
        max_tokens: int,
    ) -> AsyncIterator[dict]:
        """Stream chat response."""
        prompt = self._messages_to_prompt(messages)

        async for chunk in self.client.generate_stream(
            prompt=prompt,
            model=self.model,
            system_prompt=system_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        ):
            yield {
                "choices": [
                    {
                        "index": 0,
                        "delta": {"content": chunk},
                        "finish_reason": None,
                    }
                ]
            }

        # Final chunk
        yield {
            "choices": [
                {
                    "index": 0,
                    "delta": {},
                    "finish_reason": "stop",
                }
            ]
        }

    def _convert_messages(self, messages: list[dict | Message]) -> list[dict]:
        """Convert messages to Ollama format."""
        result = []
        for msg in messages:
            if isinstance(msg, Message):
                result.append({"role": msg.role, "content": msg.content})
            else:
                result.append({"role": msg["role"], "content": msg.get("content", "")})
        return result

    def _messages_to_prompt(self, messages: list[dict]) -> str:
        """Convert messages to single prompt string."""
        parts = []
        for msg in messages:
            role = msg["role"]
            content = msg.get("content", "")
            if role == "system":
                continue  # System is handled separately
            elif role == "user":
                parts.append(f"User: {content}")
            elif role == "assistant":
                parts.append(f"Assistant: {content}")
            elif role == "tool":
                parts.append(f"Tool Result: {content}")
        return "\n\n".join(parts)

    def _build_tool_system_prompt(self, tools: list[dict]) -> str:
        """Build system prompt with tool definitions."""
        import json

        tool_descriptions = []
        for tool in tools:
            func = tool.get("function", tool)
            desc = f"- {func['name']}: {func.get('description', '')}"
            if "parameters" in func:
                params = func["parameters"].get("properties", {})
                param_strs = [f"  - {k}: {v.get('description', v.get('type', 'any'))}"
                             for k, v in params.items()]
                if param_strs:
                    desc += "\n" + "\n".join(param_strs)
            tool_descriptions.append(desc)

        return f"""You have access to the following tools:

{chr(10).join(tool_descriptions)}

To use a tool, respond with a JSON object in this format:
```json
{{"tool": "tool_name", "arguments": {{"param1": "value1"}}}}
```

Only use tools when necessary to complete the task."""

    def _parse_tool_calls(
        self, content: str, tools: list[dict]
    ) -> tuple[list[dict] | None, str]:
        """Parse tool calls from response content."""
        import json
        import re
        import uuid

        # Look for JSON tool calls in response
        json_pattern = r"```json\s*(\{.*?\})\s*```"
        matches = re.findall(json_pattern, content, re.DOTALL)

        tool_calls = []
        for match in matches:
            try:
                data = json.loads(match)
                if "tool" in data:
                    tool_calls.append({
                        "id": str(uuid.uuid4()),
                        "type": "function",
                        "function": {
                            "name": data["tool"],
                            "arguments": json.dumps(data.get("arguments", {})),
                        },
                    })
            except json.JSONDecodeError:
                continue

        if tool_calls:
            # Remove tool call JSON from content
            cleaned_content = re.sub(json_pattern, "", content).strip()
            return tool_calls, cleaned_content

        return None, content

    def add_message(self, message: Message) -> None:
        """Add message to conversation history."""
        self._conversation_history.append(message)

    def clear_history(self) -> None:
        """Clear conversation history."""
        self._conversation_history.clear()

    def get_history(self) -> list[Message]:
        """Get conversation history."""
        return self._conversation_history.copy()


class MiniAgentBridge:
    """
    Bridge between Mini-Agent framework and our LIDAR research system.

    Provides:
    - Session management
    - Tool registration
    - Context summarization hooks
    """

    def __init__(
        self,
        supervisor_model: str = "gpt-oss",
        worker_model: str = "qwen3",
    ):
        self.supervisor = LLMAdapter(model=supervisor_model)
        self.worker = LLMAdapter(model=worker_model)
        self._session_notes: dict[str, str] = {}
        self._registered_tools: dict[str, callable] = {}

    def register_tool(
        self,
        name: str,
        func: callable,
        description: str,
        parameters: dict[str, Any],
    ) -> None:
        """Register a tool for the agent."""
        self._registered_tools[name] = {
            "function": func,
            "definition": {
                "name": name,
                "description": description,
                "parameters": parameters,
            },
        }
        logger.info("Tool registered", tool=name)

    async def execute_tool(
        self,
        name: str,
        arguments: dict[str, Any],
    ) -> Any:
        """Execute a registered tool."""
        if name not in self._registered_tools:
            raise ValueError(f"Tool not registered: {name}")

        tool = self._registered_tools[name]
        func = tool["function"]

        # Handle async and sync functions
        import asyncio

        if asyncio.iscoroutinefunction(func):
            return await func(**arguments)
        else:
            return func(**arguments)

    def get_tool_definitions(self) -> list[dict]:
        """Get all tool definitions for the agent."""
        return [t["definition"] for t in self._registered_tools.values()]

    def save_session_note(self, session_id: str, note: str) -> None:
        """Save a session note."""
        if session_id not in self._session_notes:
            self._session_notes[session_id] = ""
        self._session_notes[session_id] += f"\n{note}"

    def get_session_notes(self, session_id: str) -> str:
        """Get session notes."""
        return self._session_notes.get(session_id, "")

    async def summarize_context(
        self,
        context: str,
        max_tokens: int = 500,
    ) -> str:
        """Summarize long context to fit in context window."""
        if len(context.split()) < max_tokens:
            return context

        summary_prompt = f"""Summarize the following research context, preserving key facts, entities, and findings:

{context[:10000]}

Provide a concise summary that captures:
1. Main entities mentioned (companies, products)
2. Key relationships discovered
3. Important evidence found
4. Research progress and next steps"""

        response = await self.supervisor.chat(
            messages=[{"role": "user", "content": summary_prompt}],
            max_tokens=max_tokens,
        )

        return response.choices[0]["message"]["content"]


# =============================================================================
# Factory Functions
# =============================================================================


def get_llm_adapter(model: str = "gpt-oss") -> LLMAdapter:
    """Get LLM adapter for specified model."""
    return LLMAdapter(model=model)


# Backward compatibility alias
OllamaAdapter = LLMAdapter
get_ollama_adapter = get_llm_adapter


def get_mini_agent_bridge() -> MiniAgentBridge:
    """Get Mini-Agent bridge instance."""
    return MiniAgentBridge()
