"""LangGraph workflow for read-only, evidence-grounded incident investigations."""

import re
from datetime import UTC, datetime
from typing import Any, Protocol, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.investigation.evidence import (
    CurrentIncidentEvidence,
    load_incident_evidence,
)
from pulserisk.investigation.llm import (
    GroqChatClient,
    GroqProviderError,
)
from pulserisk.investigation.schemas import (
    CitedStatement,
    InvestigationDraft,
    InvestigationRequest,
    InvestigationResponse,
    SourceReference,
)
from pulserisk.retrieval.embeddings import EmbeddingProvider
from pulserisk.retrieval.hybrid import hybrid_historical_search


class InvestigationLLM(Protocol):
    async def generate_report(
        self,
        *,
        question: str,
        evidence_package: dict[str, Any],
    ) -> InvestigationDraft: ...


class InvalidEvidenceReferenceError(ValueError):
    """Raised when an LLM statement cites evidence not in the assembled package."""


class InvestigationState(TypedDict, total=False):
    symbol: str
    incident_id: int
    question: str
    session: AsyncSession
    embedding_provider: EmbeddingProvider
    llm_client: InvestigationLLM
    incidents_only: bool
    current_evidence: CurrentIncidentEvidence
    historical_context: Any
    evidence_package: dict[str, Any]
    source_references: list[SourceReference]
    missing_evidence: list[str]
    draft: InvestigationDraft
    response: InvestigationResponse


_SYMBOL_PATTERN = re.compile(r"^[A-Z0-9]{3,20}$")


def validate_report_sources(
    draft: InvestigationDraft,
    sources: list[SourceReference],
    *,
    current_incident_id: int,
) -> None:
    """Reject invented references and invalid current-incident comparisons."""
    source_by_id = {source.source_ref: source for source in sources}
    if len(source_by_id) != len(sources):
        raise InvalidEvidenceReferenceError(
            "Evidence source references are not unique."
        )

    statements: list[CitedStatement] = [
        draft.summary,
        *draft.historical_comparisons,
        *draft.hypotheses,
        *draft.limitations,
    ]
    for statement in statements:
        unknown = set(statement.source_refs) - source_by_id.keys()
        if unknown:
            raise InvalidEvidenceReferenceError(
                "The investigation report contains an unknown source reference."
            )

    for statement in draft.historical_comparisons:
        references = [source_by_id[item] for item in statement.source_refs]
        if not any(
            source.source_type == "historical_incident"
            and source.record_id != current_incident_id
            for source in references
        ):
            raise InvalidEvidenceReferenceError(
                "Historical comparisons must cite a prior incident."
            )


def _historical_sources(
    history: Any,
    *,
    symbol: str,
    current_incident_id: int,
) -> tuple[list[SourceReference], list[dict[str, Any]], int]:
    references = []
    records = []
    historical_incident_count = 0

    for result in history.results:
        if result.incident_id == current_incident_id:
            raise InvalidEvidenceReferenceError(
                "The selected incident appeared in its own historical comparison set."
            )

        if result.source_type == "incident":
            if result.incident_id is None:
                continue
            source_ref = f"incident:{result.incident_id}"
            source_type = "historical_incident"
            label = f"Historical incident #{result.incident_id}"
            historical_incident_count += 1
        elif result.source_type == "document":
            if not result.document_path:
                continue
            source_ref = (
                f"document:{result.document_path}#chunk:{result.source_record_id}"
            )
            source_type = "research_document"
            label = f"Approved research: {result.document_path}"
        else:
            continue

        source = SourceReference(
            source_ref=source_ref,
            source_type=source_type,
            record_id=result.incident_id
            if result.source_type == "incident"
            else result.source_record_id,
            document_path=result.document_path,
            symbol=(
                result.symbol
                or (symbol if result.source_type == "incident" else None)
            ),
            timestamp=result.source_timestamp,
            label=label,
            excerpt=result.content,
            similarity_score=result.similarity_score,
        )
        references.append(source)
        records.append(
            {
                "source_ref": source_ref,
                "source_type": source_type,
                "incident_id": result.incident_id,
                "document_path": result.document_path,
                "symbol": result.symbol,
                "source_timestamp": result.source_timestamp.isoformat(),
                "incident_start_time": (
                    result.incident_start_time.isoformat()
                    if result.incident_start_time
                    else None
                ),
                "incident_end_time": (
                    result.incident_end_time.isoformat()
                    if result.incident_end_time
                    else None
                ),
                "severity": result.severity,
                "calibrated_score": result.calibrated_score,
                "similarity_score": result.similarity_score,
                "content": result.content,
            }
        )

    return references, records, historical_incident_count


async def validate_request_node(state: InvestigationState) -> dict[str, Any]:
    symbol = state["symbol"].upper().strip()
    incident_id = state["incident_id"]
    request = InvestigationRequest(question=state["question"])
    if not _SYMBOL_PATTERN.fullmatch(symbol):
        raise ValueError("symbol must contain only letters and numbers.")
    if incident_id <= 0:
        raise ValueError("incident_id must be a positive integer.")
    return {
        "symbol": symbol,
        "incident_id": incident_id,
        "question": request.question,
        "validated_at": datetime.now(UTC),
    }


async def load_current_evidence_node(
    state: InvestigationState,
) -> dict[str, Any]:
    evidence = await load_incident_evidence(
        state["session"],
        symbol=state["symbol"],
        incident_id=state["incident_id"],
    )
    return {"current_evidence": evidence}


async def retrieve_historical_context_node(
    state: InvestigationState,
) -> dict[str, Any]:
    current = state["current_evidence"]
    history = await hybrid_historical_search(
        state["session"],
        state["embedding_provider"],
        symbol=state["symbol"],
        query=state["question"],
        **({"source_types": ("incident",)} if state.get("incidents_only") else {}),
        end_before=current.incident_start_time,
        exclude_incident_ids=[state["incident_id"]],
        limit=8,
    )
    return {"historical_context": history}


async def assemble_evidence_package_node(
    state: InvestigationState,
) -> dict[str, Any]:
    current = state["current_evidence"]
    history_references, history_records, historical_incident_count = (
        _historical_sources(
            state["historical_context"],
            symbol=state["symbol"],
            current_incident_id=state["incident_id"],
        )
    )
    source_references = current.source_references + history_references
    source_ids = [source.source_ref for source in source_references]
    if len(source_ids) != len(set(source_ids)):
        raise InvalidEvidenceReferenceError(
            "The evidence package contains duplicate source references."
        )

    package = {
        **current.package,
        "historical_context": history_records,
        "historical_retrieval": {
            "structured_match_count": state[
                "historical_context"
            ].structured_match_count,
            "semantic_candidate_count": state[
                "historical_context"
            ].semantic_candidate_count,
            "historical_incident_count": historical_incident_count,
            "research_document_count": sum(
                item["source_type"] == "research_document"
                for item in history_records
            ),
            "current_incident_excluded": state["incident_id"],
        },
        "source_registry": [
            source.model_dump(mode="json") for source in source_references
        ],
    }

    missing_evidence = list(current.missing_evidence)
    if historical_incident_count == 0:
        missing_evidence.append(
            "No prior matching historical incident was retrieved for comparison."
        )
    if not any(item["source_type"] == "research_document" for item in history_records):
        missing_evidence.append(
            "No approved research document was retrieved for additional context."
        )

    return {
        "evidence_package": package,
        "source_references": source_references,
        "missing_evidence": missing_evidence,
    }


async def generate_investigation_report_node(
    state: InvestigationState,
) -> dict[str, Any]:
    draft = await state["llm_client"].generate_report(
        question=state["question"],
        evidence_package=state["evidence_package"],
    )
    if not isinstance(draft, InvestigationDraft):
        draft = InvestigationDraft.model_validate(draft)
    return {"draft": draft}


async def validate_investigation_report_node(
    state: InvestigationState,
) -> dict[str, Any]:
    draft = state["draft"]
    sources = state["source_references"]
    validate_report_sources(
        draft,
        sources,
        current_incident_id=state["incident_id"],
    )

    current = state["current_evidence"]
    current_package = current.package
    source_ids = {item.source_ref for item in sources}
    for fact in current.observed_facts:
        if set(fact.source_refs) - source_ids:
            raise InvalidEvidenceReferenceError(
                "An observed fact references an unknown database source."
            )
    current_market_evidence = current_package["evidence_availability"]
    insufficient_evidence = (
        draft.insufficient_evidence
        or (
            current_market_evidence["candles"] == 0
            and current_market_evidence["features"] == 0
            and current_market_evidence["model_scores"] == 0
        )
        or not any(
            source.source_type == "historical_incident" for source in sources
        )
    )
    response = InvestigationResponse(
        symbol=state["symbol"],
        incident_id=state["incident_id"],
        question=state["question"],
        summary=draft.summary,
        observed_facts=current.observed_facts,
        historical_comparisons=draft.historical_comparisons,
        hypotheses=draft.hypotheses,
        limitations=draft.limitations,
        missing_evidence=state["missing_evidence"],
        insufficient_evidence=insufficient_evidence,
        source_references=sources,
        generated_at=datetime.now(UTC),
    )
    return {"response": response}


def build_investigation_graph():
    """Build a single-pass graph with no checkpointer and no tool execution."""
    graph = StateGraph(InvestigationState)
    graph.add_node("validate_request", validate_request_node)
    graph.add_node("load_current_evidence", load_current_evidence_node)
    graph.add_node("retrieve_historical_context", retrieve_historical_context_node)
    graph.add_node("assemble_evidence_package", assemble_evidence_package_node)
    graph.add_node("generate_report", generate_investigation_report_node)
    graph.add_node("validate_report", validate_investigation_report_node)

    graph.add_edge(START, "validate_request")
    graph.add_edge("validate_request", "load_current_evidence")
    graph.add_edge("load_current_evidence", "retrieve_historical_context")
    graph.add_edge("retrieve_historical_context", "assemble_evidence_package")
    graph.add_edge("assemble_evidence_package", "generate_report")
    graph.add_edge("generate_report", "validate_report")
    graph.add_edge("validate_report", END)
    return graph.compile()


async def run_investigation(
    session: AsyncSession,
    *,
    symbol: str,
    incident_id: int,
    question: str,
    embedding_provider: EmbeddingProvider,
    llm_client: InvestigationLLM | GroqChatClient,
    incidents_only: bool = False,
) -> InvestigationResponse:
    """Execute a read-only evidence workflow and return its validated report."""
    graph = build_investigation_graph()
    result = await graph.ainvoke(
        {
            "symbol": symbol,
            "incident_id": incident_id,
            "question": question,
            "incidents_only": incidents_only,
            "session": session,
            "embedding_provider": embedding_provider,
            "llm_client": llm_client,
        }
    )
    response = result.get("response")
    if response is None:
        raise GroqProviderError("Investigation workflow did not produce a report.")
    return response
