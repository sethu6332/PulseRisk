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
    (tmp_path / "settings.toml").write_text("[app]\nname='test'", encoding="utf-8")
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


def test_large_javascript_function_is_split_with_source_metadata():
    from pulserisk.retrieval.project_code import split_oversized_chunks

    source_lines = ["export async function handleInvestigate() {"]
    source_lines.extend(
        f"  const evidence_{index} = '{'x' * 120}';"
        for index in range(90)
    )
    source_lines.extend(["  return evidence_0;", "}"])
    source = "\n".join(source_lines)

    original = chunk_javascript(source, "frontend/src/pages/DashboardPages.jsx")
    parts = split_oversized_chunks(original, max_chars=1_000, overlap_chars=100)

    assert len(parts) > 1
    assert all(len(part.content) <= 1_000 for part in parts)
    assert [part.symbol for part in parts] == [
        f"handleInvestigate#part_{index}"
        for index in range(1, len(parts) + 1)
    ]
    assert all(
        part.file_path == "frontend/src/pages/DashboardPages.jsx"
        and part.language == "javascript"
        for part in parts
    )
    assert parts[0].start_line == 1
    assert parts[-1].end_line == len(source_lines)
    assert all(part.start_line <= part.end_line for part in parts)


def test_very_long_single_line_is_split_with_character_overlap():
    from pulserisk.retrieval.project_code import split_oversized_chunks

    source = "const payload = '" + ("x" * 9_000) + "';"
    original = chunk_javascript(source, "frontend/src/large.js")
    parts = split_oversized_chunks(original, max_chars=1_024, overlap_chars=128)

    assert len(parts) > 1
    assert all(len(part.content) <= 1_024 for part in parts)
    assert all(part.start_line == part.end_line == 1 for part in parts)
    assert parts[0].content[-128:] == parts[1].content[:128]


def test_short_code_chunk_is_returned_unchanged():
    from pulserisk.retrieval.project_code import CodeChunk, split_oversized_chunk

    chunk = CodeChunk(
        file_path="src/example.py",
        symbol="small_function",
        language="python",
        start_line=4,
        end_line=6,
        content="def small_function():\n    return True",
    )

    result = split_oversized_chunk(chunk)

    assert result == [chunk]
    assert result[0] is chunk


def test_chunk_parts_have_deterministic_unique_identities():
    from pulserisk.retrieval.project_code import (
        CodeChunk,
        _source_key,
        split_oversized_chunk,
    )

    chunk = CodeChunk(
        file_path="src/example.py",
        symbol="investigate",
        language="python",
        start_line=10,
        end_line=209,
        content="\n".join(f"line_{index} = {index}" for index in range(200)),
    )

    first = split_oversized_chunk(chunk, max_chars=300, overlap_chars=40)
    second = split_oversized_chunk(chunk, max_chars=300, overlap_chars=40)

    assert [part.symbol for part in first] == [part.symbol for part in second]
    assert [_source_key(part) for part in first] == [
        _source_key(part) for part in second
    ]
    assert len({_source_key(part) for part in first}) == len(first)


def test_oversized_python_function_is_split():
    from pulserisk.retrieval.project_code import split_oversized_chunks

    source = "def investigate_market():\n" + "\n".join(
        f"    observation_{index} = '{'y' * 100}'"
        for index in range(100)
    ) + "\n    return observation_0"
    original = chunk_python(source, "src/investigation.py")
    parts = split_oversized_chunks(original, max_chars=1_200, overlap_chars=100)

    assert len(parts) > 1
    assert all(len(part.content) <= 1_200 for part in parts)
    assert all(
        part.symbol.startswith("investigate_market#part_") for part in parts
    )
    assert all(part.language == "python" for part in parts)
    assert parts[0].start_line == 1
    assert parts[-1].end_line == len(source.splitlines())


def test_all_discovered_text_formats_use_the_shared_size_guard(tmp_path):
    from pulserisk.retrieval.project_code import (
        chunk_project_file,
        split_oversized_chunks,
    )

    cases = {
        "notes.md": "# Notes\n" + ("research context " * 500),
        "settings.json": '{"payload":"' + ("x" * 5_000) + '"}',
        "config.yaml": "payload: " + ("x" * 5_000),
        "settings.toml": 'payload = "' + ("x" * 5_000) + '"',
    }
    discovered = []
    for filename, content in cases.items():
        path = tmp_path / filename
        path.write_text(content, encoding="utf-8")
        discovered.extend(chunk_project_file(path, tmp_path))

    parts = split_oversized_chunks(discovered, max_chars=1_000, overlap_chars=100)

    assert len(parts) > len(discovered)
    assert all(len(part.content) <= 1_000 for part in parts)
    assert {part.file_path for part in parts} == set(cases)
    assert all(
        part.language in {"markdown", "json", "yaml", "toml"} for part in parts
    )


async def test_ollama_http_error_preserves_status_and_response_body(monkeypatch):
    import httpx
    import pytest

    from pulserisk.retrieval.embeddings import (
        EmbeddingProviderError,
        OllamaEmbeddingProvider,
    )

    class FakeAsyncClient:
        def __init__(self, timeout):
            self.timeout = timeout

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return None

        async def post(self, url, json):
            request = httpx.Request("POST", url)
            response = httpx.Response(
                400,
                text='{"error":"the input length exceeds the context length"}',
                request=request,
            )
            response.raise_for_status()
            return response

    monkeypatch.setattr(httpx, "AsyncClient", FakeAsyncClient)
    provider = OllamaEmbeddingProvider(model="nomic-embed-text")

    with pytest.raises(EmbeddingProviderError) as error:
        await provider.embed_texts(["oversized input"])

    assert "HTTP 400" in str(error.value)
    assert "input length exceeds the context length" in str(error.value)
    assert "unavailable" not in str(error.value).lower()

