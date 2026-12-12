from pathlib import Path

from pulserisk.retrieval.project_code import (
    bm25_scores,
    chunk_javascript,
    chunk_python,
    discover_project_files,
)


def test_python_chunks_include_classes_functions_and_methods():
    source = "\n".join(
        [
            "def top_level(value):",
            "    return value",
            "",
            "class Engine:",
            "    def run(self):",
            "        return 1",
            "",
            "    async def stop(self):",
            "        return 2",
        ]
    )
    chunks = chunk_python(source, "engine.py")
    symbols = {item.symbol for item in chunks}
    assert {"top_level", "Engine", "Engine.run", "Engine.stop"} <= symbols
    assert all(item.start_line <= item.end_line for item in chunks)
    assert all(item.file_path == "engine.py" for item in chunks)


def test_jsx_chunks_logical_components_and_functions():
    source = "\n".join(
        [
            "export function Header() {",
            "  return <header />;",
            "}",
            "",
            "const AssistantPanel = () => {",
            "  return <section />;",
            "};",
            "",
            "class Store {",
            "  load() {}",
            "}",
        ]
    )
    chunks = chunk_javascript(source, "Assistant.jsx")
    assert {"Header", "AssistantPanel", "Store"} <= {item.symbol for item in chunks}


def test_project_file_discovery_excludes_secrets_and_generated_directories(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ok.py").write_text(
        "def ok():\n    return True\n",
        encoding="utf-8",
    )
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "bad.py").write_text("password = 1", encoding="utf-8")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "lib.js").write_text("const x = 1", encoding="utf-8")
    (tmp_path / "generated").mkdir()
    (tmp_path / "generated" / "api.py").write_text(
        "def generated(): pass",
        encoding="utf-8",
    )
    (tmp_path / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / ".github" / "workflows" / "ci.yml").write_text(
        "name: CI",
        encoding="utf-8",
    )
    (tmp_path / "settings.toml").write_text("[app]\\nname='test'", encoding="utf-8")
    (tmp_path / "notes.md").write_text("# Notes", encoding="utf-8")
    (tmp_path / "example.json").write_text('{"ok": true}', encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=never-index", encoding="utf-8")
    (tmp_path / "api_secrets.json").write_text('{"key":"never"}', encoding="utf-8")
    found = discover_project_files(tmp_path)
    relative = {item.relative_to(tmp_path).as_posix() for item in found}
    assert relative == {
        ".github/workflows/ci.yml",
        "example.json",
        "notes.md",
        "settings.toml",
        "src/ok.py",
    }


def test_golden_project_questions_cover_at_least_twenty_entries():
    import json

    golden = Path(__file__).parents[1] / "evals" / "project_rag_golden.json"
    cases = json.loads(golden.read_text(encoding="utf-8"))
    assert len(cases) >= 20
    assert all(case["question"] and case["files"] and case["symbols"] for case in cases)


def test_bm25_prefers_exact_symbol_and_identifier_matches():
    scores = bm25_scores(
        "MonitoringLifecycleController start",
        [
            "class MonitoringLifecycleController with start and stop methods",
            "market candles and historical feature aggregation",
        ],
    )
    assert scores[0] > scores[1]


async def test_project_search_queries_the_mapped_database_model():
    from pulserisk.retrieval.project_code import search_project_code
    from pulserisk.storage.models import ProjectCodeChunk

    class EmptyResult:
        def all(self):
            return []

    class FakeSession:
        statement = None

        async def scalars(self, statement):
            self.statement = statement
            return EmptyResult()

    class FakeEmbedder:
        model_name = "test-embedding"

    session = FakeSession()
    results = await search_project_code(
        session,
        FakeEmbedder(),
        query="monitoring lifecycle controller",
    )

    assert results == []
    assert session.statement is not None
    assert session.statement.column_descriptions[0]["entity"] is ProjectCodeChunk
