import pytest

from pulserisk.assistant.graph import (
    CitationAccuracyError,
    sanitize_empty_citation_placeholders,
    validate_citations,
)


def test_citation_validation_accepts_only_supplied_sources():
    known = [{"source_ref":"code:abc123","label":"monitoring.py"}]
    answer = "The controller is here [[code:abc123]]."
    assert validate_citations(answer, known) == ["code:abc123"]


def test_citation_validation_rejects_invented_sources():
    known = [{"source_ref":"market:incident:4","label":"Incident #4"}]
    with pytest.raises(CitationAccuracyError):
        validate_citations("This claim cites [[market:incident:999]].", known)


def test_grounded_response_requires_a_citation_when_sources_exist():
    with pytest.raises(CitationAccuracyError):
        validate_citations("The code does the thing.", [{"source_ref":"code:abc"}])



def test_empty_source_placeholder_is_removed_for_ungrounded_response():
    raw_answer = (
        "## Answer\\nNo source material was retrieved.\\n\\n"
        "## Observed facts\\n* [[source: none]]\\n\\n"
        "## Hypotheses\\n* None."
    )

    answer = sanitize_empty_citation_placeholders(raw_answer, [])

    assert "[[source: none]]" not in answer
    assert validate_citations(answer, [], require_citation=False) == []


def test_no_sources_does_not_allow_an_invented_citation():
    with pytest.raises(CitationAccuracyError):
        validate_citations(
            "Unsupported claim [[market:incident:999]].",
            [],
            require_citation=False,
        )


def test_empty_source_placeholder_is_not_allowed_when_sources_exist():
    sources = [{"source_ref": "code:real"}]
    raw_answer = "Claim [[source: none]]"

    answer = sanitize_empty_citation_placeholders(raw_answer, sources)

    with pytest.raises(CitationAccuracyError):
        validate_citations(answer, sources)
