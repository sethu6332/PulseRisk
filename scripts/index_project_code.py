"""Index approved PulseRisk source files for project-code RAG."""

import asyncio

from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.retrieval.project_code import index_project_code
from pulserisk.storage.database import SessionFactory


async def main() -> None:
    async with SessionFactory() as session:
        async with session.begin():
            result = await index_project_code(session, OllamaEmbeddingProvider())
        print(result)


if __name__ == "__main__":
    asyncio.run(main())
