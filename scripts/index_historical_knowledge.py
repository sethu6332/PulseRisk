"""CLI entry point for indexing approved historical knowledge."""

import asyncio
import logging

from pulserisk.retrieval.embeddings import OllamaEmbeddingProvider
from pulserisk.retrieval.indexing import index_historical_knowledge
from pulserisk.storage.database import SessionFactory, close_database


async def main() -> None:
    logging.basicConfig(level=logging.INFO)
    embedder = OllamaEmbeddingProvider()
    try:
        async with SessionFactory() as session:
            async with session.begin():
                counts = await index_historical_knowledge(session, embedder)
        logging.info(
            "Indexed %s incident summaries and %s approved research chunks.",
            counts["incident_summaries"],
            counts["research_chunks"],
        )
    finally:
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
