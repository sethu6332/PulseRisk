"""Run the golden project-code RAG question set against the indexed corpus."""

import asyncio
import json
from pathlib import Path

from pulserisk.config import PROJECT_ROOT
from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.retrieval.project_code import search_project_code
from pulserisk.storage.database import SessionFactory


async def main() -> None:
    cases_path = PROJECT_ROOT / "evals" / "project_rag_golden.json"
    cases = json.loads(cases_path.read_text(encoding="utf-8"))
    embedder = OllamaEmbeddingProvider()
    outcomes = []

    async with SessionFactory() as session:
        for case in cases:
            results = await search_project_code(
                session, embedder, query=case["question"], limit=10
            )
            actual_files = {item["file_path"] for item in results}
            actual_symbols = {item["symbol"].split(".")[-1] for item in results}
            expected_files = set(case["files"])
            expected_symbols = set(case["symbols"])
            file_hit = bool(actual_files & expected_files)
            symbol_hit = any(
                symbol in actual_symbols or any(
                    item["symbol"] == symbol for item in results
                )
                for symbol in expected_symbols
            )
            outcomes.append({
                "question": case["question"],
                "passed": file_hit and symbol_hit,
                "expected_files": sorted(expected_files),
                "retrieved_files": sorted(actual_files),
                "expected_symbols": sorted(expected_symbols),
                "retrieved_symbols": sorted(item["symbol"] for item in results),
            })

    passed = sum(item["passed"] for item in outcomes)
    print(json.dumps({
        "total": len(outcomes),
        "passed": passed,
        "pass_rate": round(passed / max(len(outcomes), 1), 3),
        "results": outcomes,
    }, indent=2))
    if passed != len(outcomes):
        raise SystemExit(1)


if __name__ == "__main__":
    asyncio.run(main())
