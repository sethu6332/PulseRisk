import pytest

from pulserisk.assistant.graph import CitationAccuracyError, validate_citations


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
