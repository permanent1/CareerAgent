import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.research_contracts import ResearchMatch, ResearchRequest, SnapshotRef
from app.core.config import Settings
from app.domain.research import ResearchFailure
from app.services import research
from app.services import research_materials as materials


class SearchArguments(BaseModel):
    scope: materials.SearchScope
    index: int = Field(ge=0, le=2)


class PinnedJobs(BaseModel):
    refs: list[SnapshotRef] = Field(max_length=50)


class MatchOutput(BaseModel):
    profile_version: int | None
    matches: list[ResearchMatch]


@dataclass(frozen=True)
class ExecutionContext:
    owner: UUID
    claim: research.Claim
    request: ResearchRequest
    maximum: int


@dataclass(frozen=True)
class Tool:
    args: type[BaseModel]
    output: type[BaseModel]
    handle: Callable[[Session, ExecutionContext, Any], BaseModel]
    version: str = "1"
    timeout: int = 8


def search(db: Session, context: ExecutionContext, data: SearchArguments) -> PinnedJobs:
    return PinnedJobs(
        refs=materials.discover(
            db, context.owner, context.request, data.scope, data.index, context.maximum
        )
    )


def stats(db: Session, context: ExecutionContext, data: PinnedJobs) -> materials.EvidenceAnalysis:
    return materials.analyze(db, context.owner, context.request.scope, data.refs)


def match(db: Session, context: ExecutionContext, data: PinnedJobs) -> MatchOutput:
    if not context.request.include_profile:
        raise ResearchFailure("RESEARCH_PROFILE_SCOPE_DENIED")
    version, matches = materials.compare_profile(
        db, context.owner, context.request.scope, data.refs
    )
    return MatchOutput(profile_version=version, matches=matches)


REGISTRY = {
    "job_search": Tool(SearchArguments, PinnedJobs, search),
    "job_evidence_stats": Tool(PinnedJobs, materials.EvidenceAnalysis, stats),
    "match_jobs": Tool(PinnedJobs, MatchOutput, match),
}


async def invoke(
    name: str,
    allowed: list[str],
    data: BaseModel,
    context: ExecutionContext,
    settings: Settings,
    database: Callable[..., Awaitable[Any]],
) -> BaseModel:
    if name not in allowed or name not in REGISTRY:
        raise ResearchFailure("RESEARCH_TOOL_DENIED")
    tool = REGISTRY[name]
    spec = tool.args.model_validate(data.model_dump())
    if (
        isinstance(spec, PinnedJobs)
        and context.request.job_ids
        and any(row.job_id not in context.request.job_ids for row in spec.refs)
    ):
        raise ResearchFailure("RESEARCH_TOOL_SCOPE_DENIED")
    await database(research.reserve_tool, context.claim, settings.research_max_tool_calls)

    def execute(db: Session) -> BaseModel:
        with db.begin():
            return tool.handle(db, context, spec)

    try:
        async with asyncio.timeout(tool.timeout):
            result = await database(execute)
    except TimeoutError as exc:
        raise ResearchFailure("RESEARCH_TOOL_TIMEOUT") from exc
    return tool.output.model_validate(result.model_dump())
