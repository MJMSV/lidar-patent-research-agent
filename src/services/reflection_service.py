"""
Reflection Service

Implements the reflection pattern from Open Deep Research and Anthropic's multi-agent system:
- think_tool: Agent self-assessment before proceeding
- Reflection at decision points: Should I continue? Is this sufficient?
- Extended thinking: Visible scratchpad for reasoning

"The supervisor, given the brief and using reflection, spawns multiple research sub-agents
on demand, each with a dedicated sub-task."
- Open Deep Research

"Both lead and subagents use visible thinking as a controllable scratchpad"
- Anthropic Multi-Agent
"""

import uuid
import json
from datetime import datetime
from typing import Optional
from dataclasses import dataclass, field
from enum import Enum

import asyncpg

from src.services.llm_client import get_llm_client


class ReflectionType(str, Enum):
    """Types of reflection."""
    PLANNING = "planning"  # Before starting a task
    ASSESSMENT = "assessment"  # Evaluating current state
    DECISION = "decision"  # Making a choice
    COMPLETION = "completion"  # Checking if done
    ERROR = "error"  # After an error


class ReflectionDecision(str, Enum):
    """Possible decisions from reflection."""
    CONTINUE = "continue"  # Continue current task
    SPAWN_AGENTS = "spawn_agents"  # Delegate to sub-agents
    GATHER_MORE = "gather_more"  # Need more information
    SUFFICIENT = "sufficient"  # Have enough, proceed
    RETRY = "retry"  # Retry failed operation
    ESCALATE = "escalate"  # Escalate to human
    COMPLETE = "complete"  # Task is complete


@dataclass
class ThinkResult:
    """
    Result of think_tool reflection.

    The think_tool is a key pattern from Open Deep Research:
    "Similar to the supervisor, the research node invokes the think_tool
    to reflect on received search results and make a decision."
    """
    reflection_id: uuid.UUID
    reflection_type: ReflectionType
    thinking: str  # Extended thinking (visible scratchpad)
    decision: ReflectionDecision
    reasoning: str  # Why this decision
    confidence: float  # 0.0 - 1.0
    next_actions: list[str] = field(default_factory=list)
    gaps_identified: list[str] = field(default_factory=list)
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "reflection_id": str(self.reflection_id),
            "reflection_type": self.reflection_type.value,
            "thinking": self.thinking,
            "decision": self.decision.value,
            "reasoning": self.reasoning,
            "confidence": self.confidence,
            "next_actions": self.next_actions,
            "gaps_identified": self.gaps_identified,
            "metadata": self.metadata,
        }


@dataclass
class ReflectionContext:
    """Context provided to reflection."""
    task_description: str
    current_state: str
    results_so_far: list[str]
    constraints: list[str] = field(default_factory=list)
    iteration: int = 0
    max_iterations: int = 5
    token_budget_remaining: int = 80000


class ReflectionService:
    """
    Provides reflection capabilities for agents.

    Key patterns implemented:
    1. think_tool: Self-assessment before proceeding (Open Deep Research)
    2. Extended thinking: Visible scratchpad (Anthropic)
    3. Decision making: Should continue/spawn/complete (LangChain DeepAgents)

    Usage:
        reflection = await service.think(context, ReflectionType.ASSESSMENT)
        if reflection.decision == ReflectionDecision.SUFFICIENT:
            proceed_to_next_phase()
        elif reflection.decision == ReflectionDecision.SPAWN_AGENTS:
            spawn_sub_agents(reflection.next_actions)
    """

    # Reflection prompt templates
    REFLECTION_PROMPTS = {
        ReflectionType.PLANNING: """You are a planning agent reflecting on a research task.

TASK: {task_description}

Current state: {current_state}
Iteration: {iteration}/{max_iterations}
Token budget remaining: {token_budget_remaining}

THINK STEP BY STEP:
1. What are the key objectives?
2. How should this task be decomposed?
3. What sub-agents or tools are needed?
4. What are potential risks or gaps?

Provide your reflection in JSON format:
{{
    "thinking": "<your step-by-step reasoning>",
    "decision": "<continue|spawn_agents|gather_more>",
    "reasoning": "<why this decision>",
    "confidence": <0.0-1.0>,
    "next_actions": ["<action1>", "<action2>"],
    "gaps_identified": ["<gap1>", "<gap2>"]
}}""",

        ReflectionType.ASSESSMENT: """You are assessing research progress.

TASK: {task_description}

Current state: {current_state}
Results so far:
{results_formatted}

Iteration: {iteration}/{max_iterations}
Constraints: {constraints_formatted}

ASSESS:
1. What has been accomplished?
2. What is still missing?
3. Is the quality sufficient?
4. Should we continue or stop?

Provide your assessment in JSON format:
{{
    "thinking": "<your assessment reasoning>",
    "decision": "<continue|sufficient|gather_more|complete>",
    "reasoning": "<why this decision>",
    "confidence": <0.0-1.0>,
    "next_actions": ["<action1>", "<action2>"],
    "gaps_identified": ["<gap1>", "<gap2>"]
}}""",

        ReflectionType.DECISION: """You need to make a decision.

TASK: {task_description}

Current state: {current_state}
Results so far:
{results_formatted}

Options available:
1. CONTINUE - Keep working on current task
2. SPAWN_AGENTS - Delegate to specialized sub-agents
3. GATHER_MORE - Need more information before deciding
4. SUFFICIENT - Have enough, proceed to next phase
5. COMPLETE - Task is done

DECIDE:
1. What is the best path forward?
2. What are the tradeoffs?
3. What confidence do you have?

Provide your decision in JSON format:
{{
    "thinking": "<your decision reasoning>",
    "decision": "<continue|spawn_agents|gather_more|sufficient|complete>",
    "reasoning": "<why this decision>",
    "confidence": <0.0-1.0>,
    "next_actions": ["<action1>", "<action2>"],
    "gaps_identified": ["<gap1>", "<gap2>"]
}}""",

        ReflectionType.COMPLETION: """You are checking if research is complete.

TASK: {task_description}

Current state: {current_state}
All results:
{results_formatted}

Completion criteria:
{constraints_formatted}

CHECK:
1. Have all objectives been met?
2. Is the quality acceptable?
3. Are there any critical gaps?
4. Can we confidently say this is done?

Provide your check in JSON format:
{{
    "thinking": "<your completion check reasoning>",
    "decision": "<complete|continue|gather_more>",
    "reasoning": "<why this decision>",
    "confidence": <0.0-1.0>,
    "next_actions": ["<action1>", "<action2>"],
    "gaps_identified": ["<gap1>", "<gap2>"]
}}""",
    }

    CREATE_TABLE_SQL = """
    CREATE TABLE IF NOT EXISTS reflections (
        id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
        workflow_id UUID,
        reflection_type VARCHAR(50) NOT NULL,
        thinking TEXT,
        decision VARCHAR(50),
        reasoning TEXT,
        confidence FLOAT,
        next_actions JSONB DEFAULT '[]',
        gaps_identified JSONB DEFAULT '[]',
        metadata JSONB DEFAULT '{}',
        created_at TIMESTAMP DEFAULT NOW()
    );

    CREATE INDEX IF NOT EXISTS idx_reflections_workflow ON reflections(workflow_id);
    """

    def __init__(self, pool: asyncpg.Pool):
        self.pool = pool
        self.llm_client = None

    async def _ensure_tables(self) -> None:
        """Create tables if they don't exist."""
        async with self.pool.acquire() as conn:
            await conn.execute(self.CREATE_TABLE_SQL)

    async def _get_llm(self):
        """Get LLM client."""
        if self.llm_client is None:
            self.llm_client = await get_llm_client()
        return self.llm_client

    async def think(
        self,
        context: ReflectionContext,
        reflection_type: ReflectionType,
        workflow_id: Optional[uuid.UUID] = None,
    ) -> ThinkResult:
        """
        Execute think_tool reflection.

        This is the core reflection pattern from Open Deep Research:
        "The research node invokes the think_tool to reflect on received
        search results and make a decision about whether the results
        are sufficient or whether to continue."

        Args:
            context: ReflectionContext with task and state
            reflection_type: Type of reflection to perform
            workflow_id: Optional workflow to associate with

        Returns:
            ThinkResult with decision and reasoning
        """
        await self._ensure_tables()

        # Build prompt
        prompt_template = self.REFLECTION_PROMPTS.get(
            reflection_type,
            self.REFLECTION_PROMPTS[ReflectionType.ASSESSMENT],
        )

        prompt = prompt_template.format(
            task_description=context.task_description,
            current_state=context.current_state,
            results_formatted="\n".join(f"- {r}" for r in context.results_so_far[:10]),
            constraints_formatted="\n".join(f"- {c}" for c in context.constraints),
            iteration=context.iteration,
            max_iterations=context.max_iterations,
            token_budget_remaining=context.token_budget_remaining,
        )

        # Get LLM response
        llm = await self._get_llm()
        response = await llm.generate(prompt, max_tokens=2000)

        # Parse response
        result = self._parse_reflection_response(response, reflection_type)

        # Store in database
        await self._store_reflection(workflow_id, result)

        return result

    def _parse_reflection_response(
        self,
        response: str,
        reflection_type: ReflectionType,
    ) -> ThinkResult:
        """Parse LLM response into ThinkResult."""
        reflection_id = uuid.uuid4()

        try:
            # Try to extract JSON from response
            json_start = response.find("{")
            json_end = response.rfind("}") + 1
            if json_start >= 0 and json_end > json_start:
                json_str = response[json_start:json_end]
                data = json.loads(json_str)

                decision_str = data.get("decision", "continue").lower()
                try:
                    decision = ReflectionDecision(decision_str)
                except ValueError:
                    decision = ReflectionDecision.CONTINUE

                return ThinkResult(
                    reflection_id=reflection_id,
                    reflection_type=reflection_type,
                    thinking=data.get("thinking", response),
                    decision=decision,
                    reasoning=data.get("reasoning", ""),
                    confidence=float(data.get("confidence", 0.5)),
                    next_actions=data.get("next_actions", []),
                    gaps_identified=data.get("gaps_identified", []),
                )

        except (json.JSONDecodeError, ValueError):
            pass

        # Fallback: Parse as plain text
        return ThinkResult(
            reflection_id=reflection_id,
            reflection_type=reflection_type,
            thinking=response,
            decision=ReflectionDecision.CONTINUE,
            reasoning="Could not parse structured response",
            confidence=0.3,
            next_actions=[],
            gaps_identified=[],
        )

    async def _store_reflection(
        self,
        workflow_id: Optional[uuid.UUID],
        result: ThinkResult,
    ) -> None:
        """Store reflection in database."""
        async with self.pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO reflections
                (id, workflow_id, reflection_type, thinking, decision,
                 reasoning, confidence, next_actions, gaps_identified, metadata)
                VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)
                """,
                result.reflection_id,
                workflow_id,
                result.reflection_type.value,
                result.thinking,
                result.decision.value,
                result.reasoning,
                result.confidence,
                json.dumps(result.next_actions),
                json.dumps(result.gaps_identified),
                json.dumps(result.metadata),
            )

    async def assess_coverage(
        self,
        workflow_id: uuid.UUID,
        products_found: int,
        companies_found: int,
        min_products: int = 5,
        min_companies: int = 3,
        results_summary: str = "",
    ) -> ThinkResult:
        """
        Assess research coverage sufficiency.

        Specialized reflection for the patent research workflow.

        Args:
            workflow_id: Workflow UUID
            products_found: Number of products discovered
            companies_found: Number of companies identified
            min_products: Minimum required products
            min_companies: Minimum required companies
            results_summary: Summary of findings

        Returns:
            ThinkResult with coverage assessment
        """
        context = ReflectionContext(
            task_description="Assess if patent research has discovered sufficient products",
            current_state=f"Found {products_found} products from {companies_found} companies",
            results_so_far=[results_summary] if results_summary else [],
            constraints=[
                f"Minimum {min_products} products required",
                f"Minimum {min_companies} companies required",
                "Products must have technical specifications",
                "Sources must be verifiable",
            ],
        )

        # Quick heuristic check before LLM call
        if products_found >= min_products and companies_found >= min_companies:
            # Likely sufficient, but verify with LLM
            return await self.think(context, ReflectionType.COMPLETION, workflow_id)
        else:
            # Definitely need more
            return ThinkResult(
                reflection_id=uuid.uuid4(),
                reflection_type=ReflectionType.ASSESSMENT,
                thinking=f"Quick check: {products_found}/{min_products} products, "
                         f"{companies_found}/{min_companies} companies",
                decision=ReflectionDecision.GATHER_MORE,
                reasoning=f"Coverage insufficient: need {min_products - products_found} more products "
                          f"and {min_companies - companies_found} more companies",
                confidence=0.9,
                next_actions=[
                    "Expand web search",
                    "Search for related patents",
                    "Check industry reports",
                ],
                gaps_identified=[
                    f"Missing {min_products - products_found} products",
                    f"Missing {min_companies - companies_found} companies",
                ],
            )

    async def decide_spawn(
        self,
        workflow_id: uuid.UUID,
        task_description: str,
        available_agents: list[str],
        current_workload: int,
        max_parallel: int = 5,
    ) -> ThinkResult:
        """
        Decide whether to spawn sub-agents.

        Implements the spawn decision from Open Deep Research:
        "The supervisor determines if the research brief can be broken-down
        into independent sub-topics and delegates to sub-agents."

        Args:
            workflow_id: Workflow UUID
            task_description: What needs to be done
            available_agents: List of agent types available
            current_workload: Current number of active agents
            max_parallel: Maximum parallel agents allowed

        Returns:
            ThinkResult with spawn decision
        """
        context = ReflectionContext(
            task_description=task_description,
            current_state=f"Current workload: {current_workload}/{max_parallel} agents",
            results_so_far=[],
            constraints=[
                f"Available agents: {', '.join(available_agents)}",
                f"Max parallel: {max_parallel}",
                "Sub-agents should have isolated, focused tasks",
                "Results will be compressed before returning",
            ],
        )

        return await self.think(context, ReflectionType.PLANNING, workflow_id)

    async def get_reflections(
        self,
        workflow_id: uuid.UUID,
        limit: int = 20,
    ) -> list[dict]:
        """Get reflection history for a workflow."""
        async with self.pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT * FROM reflections
                WHERE workflow_id = $1
                ORDER BY created_at DESC
                LIMIT $2
                """,
                workflow_id,
                limit,
            )

        return [
            {
                "id": str(row["id"]),
                "reflection_type": row["reflection_type"],
                "decision": row["decision"],
                "confidence": row["confidence"],
                "reasoning": row["reasoning"],
                "created_at": row["created_at"].isoformat(),
            }
            for row in rows
        ]


# Factory function
async def get_reflection_service(pool: asyncpg.Pool) -> ReflectionService:
    """Get a ReflectionService instance."""
    service = ReflectionService(pool)
    await service._ensure_tables()
    return service
