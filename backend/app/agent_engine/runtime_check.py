from collections.abc import Awaitable, Callable
from typing import TypedDict

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context


class RuntimeCheckState(TypedDict):
    stage: int


async def execute(
    checkpointer: AsyncPostgresSaver,
    thread_id: str,
    step: Callable[[str], Awaitable[None]],
) -> None:
    async def prepare(_state: RuntimeCheckState) -> RuntimeCheckState:
        await step("prepare")
        return {"stage": 1}

    async def verify(_state: RuntimeCheckState) -> RuntimeCheckState:
        await step("verify")
        return {"stage": 2}

    workflow = StateGraph(RuntimeCheckState)
    workflow.add_node("prepare", prepare)
    workflow.add_node("verify", verify)
    workflow.add_edge(START, "prepare")
    workflow.add_edge("prepare", "verify")
    workflow.add_edge("verify", END)
    graph = workflow.compile(checkpointer=checkpointer)
    config: RunnableConfig = {"configurable": {"thread_id": thread_id}}
    with tracing_context(enabled=False):
        saved = await graph.aget_state(config)
        if saved.values.get("stage") == 2 and not saved.next:
            return
        initial = None if saved.created_at is not None else RuntimeCheckState(stage=0)
        await graph.ainvoke(initial, config, durability="sync")
