from pulserisk.assistant.router import (
    deterministic_route,
    prefer_explicit_route,
)
from pulserisk.assistant.schemas import AssistantIntent


def test_routes_project_questions_to_project_retrieval():
    intent = deterministic_route(
        "Where is the PulseRisk MonitoringLifecycleController class defined?"
    )
    assert intent.route == "project"


def test_routes_incident_investigation_without_creating_new_workflow():
    intent = deterministic_route("Investigate incident #42 for BTCUSDT")
    assert intent.route == "incident"
    assert intent.incident_id == 42


def test_routes_research_questions_to_approved_documents():
    intent = deterministic_route(
        "Find approved research documents about market microstructure"
    )
    assert intent.route == "research"


def test_routes_alert_questions_to_fixed_market_tool():
    intent = deterministic_route("Show me open BTCUSDT alerts")
    assert intent.route == "market"
    assert intent.market_tool == "get_alerts"
    assert intent.status == "open"


def test_routes_general_questions_to_llm():
    intent = deterministic_route("Explain what a transformer attention head is.")
    assert intent.route == "general"


def test_intent_rejects_unapproved_tool_and_extra_fields():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        AssistantIntent.model_validate({"route":"market","market_tool":"execute_sql"})
    with pytest.raises(ValidationError):
        AssistantIntent.model_validate({"route":"market","sql":"DROP TABLE alerts"})


def test_market_tool_schema_requires_parameters_and_refuses_non_market_tools():
    import pytest
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        AssistantIntent.model_validate({"route": "market"})
    with pytest.raises(ValidationError):
        AssistantIntent.model_validate({
            "route": "market",
            "market_tool": "get_incident_detail",
        })
    with pytest.raises(ValidationError):
        AssistantIntent.model_validate({
            "route": "general",
            "market_tool": "get_alerts",
        })




def test_explicit_project_signal_overrides_generic_model_route():
    model_intent = AssistantIntent(route="general")

    intent = prefer_explicit_route(
        "Explain PulseRisk in one sentence.",
        model_intent,
    )

    assert intent.route == "project"


def test_generic_questions_keep_the_model_general_route():
    model_intent = AssistantIntent(route="general")

    intent = prefer_explicit_route(
        "Explain what a transformer attention head is.",
        model_intent,
    )

    assert intent.route == "general"
