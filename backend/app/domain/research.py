from enum import StrEnum
from typing import Literal

type RunStatus = Literal[
    "queued",
    "running",
    "awaiting_input",
    "recovery_pending",
    "succeeded",
    "failed",
    "cancelled",
    "budget_exceeded",
]
type TerminalStatus = Literal["succeeded", "failed", "cancelled", "budget_exceeded"]

TERMINAL_STATES = frozenset({"succeeded", "failed", "cancelled", "budget_exceeded"})
CHECK_WORKFLOW = "runtime_check"
CHECK_GRAPH_VERSION = "runtime-check-v1"
RESEARCH_WORKFLOW = "research"
RESEARCH_GRAPH_VERSION = "career-research-v2"
RESEARCH_PROMPT_VERSION = "career-report-v2"
RESUME_WORKFLOW = "resume_parse"
RESUME_GRAPH_VERSION = "resume-parse-v1"

type ResearchStage = Literal[
    "queue", "context", "plan", "discovery", "analysis", "observer", "report"
]


class RunQueue(StrEnum):
    RESEARCH = "careeragent:research"
    LEARNING = "careeragent:learning"
    INGESTION = "careeragent:ingestion"
    NOTIFICATIONS = "careeragent:notifications"


RESEARCH_QUEUE = RunQueue.RESEARCH.value


class RunInterrupted(Exception):
    """The worker lost its claim or may no longer produce effects for the run."""


class ModelFailure(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class ResearchFailure(ModelFailure):
    pass
