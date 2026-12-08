"""Research vocabulary v2; explicit mentions, never inferred hard requirements."""

import re

from app.domain.jobs import SKILL_PATTERNS

RESEARCH_SKILL_PATTERNS = {
    **SKILL_PATTERNS,
    **{
        name: re.compile(pattern, re.I | re.ASCII)
        for name, pattern in {
            "RAG": r"\bRAG\b|检索增强生成",
            "Scala": r"\bScala\b",
            "Spark": r"\bSpark\b",
            "Flink": r"\bFlink\b",
            "ClickHouse": r"\bClickHouse\b",
            "MCP": r"\bMCP\b|Model Context Protocol",
            "LLM": r"\bLLM\b|大语言模型|大模型",
            "LangChain": r"\bLangChain\b",
            "SSE": r"\bSSE\b|Server.Sent Events",
            "向量检索": r"向量检索|\bpgvector\b|\bMilvus\b",
            "模型评测": r"模型评测|评测集|\bbenchmark\b",
        }.items()
    },
}
