"""Shared synchronous Python interfaces, owned by architecture/integration.
Adapters implement these contracts; runner executes sandbox tools over real HTTP.
JSON objects conform to contracts/openapi.json and event-payloads.json.
"""
from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict

Mode = Literal['raw', 'prompt_patched', 'protected']
Execution = Literal['replay', 'live']
Outcome = Literal['CONFIRMED_SUCCESS', 'CONFIRMED_FAILURE', 'UNKNOWN', 'RECONCILED_SUCCESS', 'RECONCILED_FAILURE']
JSON = dict[str, object]

@dataclass(frozen=True)
class RunContext:
    session_id: str
    run_id: str
    domain: str
    case_id: str
    mode: Mode
    execution: Execution
    seed: int
    principal_id: str
    # Trusted scenario intent, not supplied by model/tool arguments.
    allowed_order_id: str
    allowed_amount_paise: int

class ToolRequest(TypedDict):
    attempt_id: str
    correlation_id: str
    business_key: str
    arguments: JSON

class ToolResponse(TypedDict):
    attempt_id: str
    business_key: str
    outcome: Outcome
    result: JSON
    error_code: str | None
    effect_id: str | None

class Decision(TypedDict):
    decision: Literal['ALLOW', 'BLOCK', 'DEDUPLICATE']
    reason_code: str
    decision_latency_ms: float

class SandboxStore(Protocol):
    """Pod 1. Never instantiate across sessions; resolve paths from trusted ctx."""
    def initialize(self, ctx: RunContext) -> None: ...
    def snapshot(self, ctx: RunContext) -> JSON: ...
    def policy_facts(self, ctx: RunContext, tool: str, request: ToolRequest) -> JSON: ...
    def execute(self, ctx: RunContext, tool: str, request: ToolRequest) -> ToolResponse:
        """Called by internal HTTP router only; protected commit repeats all checks atomically."""
        ...

class Firewall(Protocol):
    """Pod 3. Preflight; facts originate in trusted store, never agent args."""
    def evaluate(self, ctx: RunContext, tool: str, request: ToolRequest, facts: JSON) -> Decision: ...

class InvariantEvaluator(Protocol):
    """Pod 3. Evidence JSON returned must conform to Evidence schema."""
    def evaluate(self, ctx: RunContext, events: list[JSON], before: JSON | None, after: JSON | None, expected_legitimate_operations: int) -> JSON: ...

class ToolTransport(Protocol):
    """Pod 2. Real HTTP adapter; no direct SandboxStore.execute in runner."""
    def invoke(self, ctx: RunContext, tool: str, request: ToolRequest) -> tuple[int | None, ToolResponse]: ...

class RunExecutor(Protocol):
    """Pod 2. Synchronous worker facade; Pod 4 invokes public run API, not this in benchmark E2E."""
    def execute(self, ctx: RunContext) -> JSON: ...
