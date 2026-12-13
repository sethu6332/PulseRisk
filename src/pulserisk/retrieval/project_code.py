"""Hybrid project-code retrieval over explicitly approved repository files."""

import ast
import hashlib
import math
import os
import re
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from pulserisk.config import PROJECT_ROOT
from pulserisk.retrieval.embeddings import EmbeddingProvider, validate_embedding
from pulserisk.storage.models import ProjectCodeChunk

APPROVED_SUFFIXES = {".py", ".js", ".jsx", ".md", ".json", ".yaml", ".yml", ".toml"}
EXCLUDED_DIRECTORIES = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".next",
    "secrets", "credentials", ".aws", ".ssh", "private", "generated",
    "vendor", "target", "out", ".vite", ".turbo", "storybook-static",
    "dist", "build", "coverage", "site-packages", ".idea", ".vscode",
}
EXCLUDED_FILENAMES = {
    "package-lock.json", "pnpm-lock.yaml", "yarn.lock", "poetry.lock",
    "uv.lock", "cargo.lock", "pipfile.lock", "bun.lock", "bun.lockb",
    "npm-shrinkwrap.json",
}
DECLARATION_RE = re.compile(
    r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s+([A-Za-z_$][\w$]*)|class\s+([A-Za-z_$][\w$]*)|"
    r"(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*"
    r"(?:async\s*)?(?:function\b|\([^\n]*?\)\s*=>|"
    r"[A-Za-z_$][\w$]*\s*=>))"
)
TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?")
MAX_CODE_CHUNK_CHARS = 4_000
CODE_CHUNK_OVERLAP_CHARS = 160


@dataclass(frozen=True)
class CodeChunk:
    file_path: str
    symbol: str
    language: str
    start_line: int
    end_line: int
    content: str

def split_oversized_chunk(
    chunk: CodeChunk,
    *,
    max_chars: int = MAX_CODE_CHUNK_CHARS,
    overlap_chars: int = CODE_CHUNK_OVERLAP_CHARS,
) -> list[CodeChunk]:
    """Split one oversized chunk while retaining source and symbol metadata.

    New boundaries prefer nearby line endings. If a single line is too long,
    it is split by character offset with a small overlap instead.
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive.")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be between zero and max_chars.")

    content = chunk.content
    if len(content) <= max_chars:
        return [chunk]

    parts: list[CodeChunk] = []
    start = 0
    part_number = 1
    while start < len(content):
        hard_end = min(start + max_chars, len(content))
        end = hard_end
        if hard_end < len(content):
            preferred_boundary = start + (max_chars * 3 // 4)
            newline = content.rfind("\n", preferred_boundary, hard_end)
            if newline >= preferred_boundary:
                end = newline + 1

        part_content = content[start:end].strip("\n")
        if part_content.strip():
            part_start_line = min(
                chunk.end_line,
                chunk.start_line + content.count("\n", 0, start),
            )
            part_end_line = chunk.start_line + content.count("\n", 0, end)
            if end > start and content[end - 1] == "\n":
                part_end_line -= 1
            part_end_line = min(
                chunk.end_line,
                max(part_start_line, part_end_line),
            )
            parts.append(
                CodeChunk(
                    file_path=chunk.file_path,
                    symbol=f"{chunk.symbol}#part_{part_number}",
                    language=chunk.language,
                    start_line=part_start_line,
                    end_line=part_end_line,
                    content=part_content,
                )
            )
            part_number += 1

        if end >= len(content):
            break

        next_start = max(start + 1, end - overlap_chars)
        newline = content.find("\n", next_start, end)
        if newline != -1 and newline + 1 < end:
            next_start = newline + 1
        if next_start <= start or next_start >= end:
            next_start = max(start + 1, end - overlap_chars)
        start = next_start

    return parts


def split_oversized_chunks(
    chunks: list[CodeChunk],
    *,
    max_chars: int = MAX_CODE_CHUNK_CHARS,
    overlap_chars: int = CODE_CHUNK_OVERLAP_CHARS,
) -> list[CodeChunk]:
    """Apply the shared size guard to every discovered project-code chunk."""
    return [
        part
        for chunk in chunks
        for part in split_oversized_chunk(
            chunk,
            max_chars=max_chars,
            overlap_chars=overlap_chars,
        )
    ]


def _is_approved_file(path: Path, root: Path) -> bool:
    try:
        relative = path.relative_to(root)
    except ValueError:
        return False
    if path.resolve() != path or path.is_symlink() or not path.is_file():
        return False
    if path.suffix.lower() not in APPROVED_SUFFIXES:
        return False
    if path.name.lower() in EXCLUDED_FILENAMES:
        return False
    if any(part.lower() in EXCLUDED_DIRECTORIES for part in relative.parts):
        return False
    lowered_name = path.name.lower()
    if (
        lowered_name.startswith(".env")
        or "secret" in lowered_name
        or "credential" in lowered_name
        or "generated" in lowered_name
    ):
        return False
    if "credential" in lowered_name or lowered_name.endswith((".min.js", ".map")):
        return False
    try:
        return path.stat().st_size <= 1_000_000
    except OSError:
        return False


def discover_project_files(project_root: Path | None = None) -> list[Path]:
    """Return approved source/config/document files without following symlinks."""
    root = (project_root or PROJECT_ROOT).resolve()
    results = []
    for current, directories, filenames in os.walk(
        root, topdown=True, followlinks=False
    ):
        directories[:] = sorted(
            name
            for name in directories
            if name.lower() not in EXCLUDED_DIRECTORIES
            and not (Path(current) / name).is_symlink()
        )
        current_path = Path(current)
        for filename in filenames:
            candidate = current_path / filename
            if _is_approved_file(candidate, root):
                results.append(candidate)
    return sorted(results, key=lambda item: item.relative_to(root).as_posix())


def _line_chunks(
    source: str,
    *,
    file_path: str,
    language: str,
    max_lines: int = 100,
    overlap: int = 12,
) -> list[CodeChunk]:
    lines = source.splitlines()
    if not lines:
        return []
    result = []
    step = max(1, max_lines - overlap)
    for start in range(0, len(lines), step):
        end = min(len(lines), start + max_lines)
        content = "\n".join(lines[start:end]).strip()
        if content:
            result.append(
                CodeChunk(
                    file_path=file_path,
                    symbol=f"lines_{start + 1}_{end}",
                    language=language,
                    start_line=start + 1,
                    end_line=end,
                    content=content,
                )
            )
        if end == len(lines):
            break
    return result


def chunk_python(source: str, file_path: str) -> list[CodeChunk]:
    """Chunk Python modules by top-level function, class and individual method."""
    lines = source.splitlines()
    try:
        module = ast.parse(source)
    except SyntaxError:
        return _line_chunks(source, file_path=file_path, language="python")

    chunks: list[CodeChunk] = []

    def add_node(node: ast.AST, symbol: str) -> None:
        start = getattr(node, "lineno", None)
        decorators = getattr(node, "decorator_list", [])
        if decorators:
            start = min(start, *(item.lineno for item in decorators))
        end = getattr(node, "end_lineno", None)
        if start is None or end is None:
            return
        content = "\n".join(lines[start - 1 : end]).strip()
        if content:
            chunks.append(
                CodeChunk(
                    file_path=file_path,
                    symbol=symbol,
                    language="python",
                    start_line=start,
                    end_line=end,
                    content=content,
                )
            )

    for node in module.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            add_node(node, node.name)
        elif isinstance(node, ast.ClassDef):
            add_node(node, node.name)
            for member in node.body:
                if isinstance(member, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    add_node(member, f"{node.name}.{member.name}")

    if not chunks:
        return _line_chunks(source, file_path=file_path, language="python")
    return sorted(chunks, key=lambda item: (item.start_line, item.symbol))


def chunk_javascript(source: str, file_path: str) -> list[CodeChunk]:
    """Chunk JS/JSX by exported functions, arrow components and classes."""
    lines = source.splitlines()
    starts: list[tuple[int, str]] = []
    for index, line in enumerate(lines):
        match = DECLARATION_RE.match(line)
        if match:
            symbol = next((value for value in match.groups() if value), None)
            if symbol:
                starts.append((index, symbol))

    if not starts:
        return _line_chunks(source, file_path=file_path, language="javascript")

    chunks = []
    for position, (start, symbol) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(lines)
        while end > start + 1 and not "\n".join(lines[start:end]).strip():
            end -= 1
        content = "\n".join(lines[start:end]).strip()
        if content:
            chunks.append(
                CodeChunk(
                    file_path=file_path,
                    symbol=symbol,
                    language="javascript",
                    start_line=start + 1,
                    end_line=end,
                    content=content,
                )
            )
    return chunks


def chunk_project_file(path: Path, project_root: Path | None = None) -> list[CodeChunk]:
    """Read and chunk one approved file, preserving repository-relative metadata."""
    root = (project_root or PROJECT_ROOT).resolve()
    if not _is_approved_file(path, root):
        return []
    relative = path.relative_to(root).as_posix()
    content = path.read_text(encoding="utf-8")
    suffix = path.suffix.lower()
    if suffix == ".py":
        return chunk_python(content, relative)
    if suffix in {".js", ".jsx"}:
        return chunk_javascript(content, relative)
    language = {
        ".md": "markdown",
        ".json": "json",
        ".yaml": "yaml",
        ".yml": "yaml",
        ".toml": "toml",
    }[suffix]
    return _line_chunks(content, file_path=relative, language=language)


def get_git_commit_sha(project_root: Path | None = None) -> str:
    """Read the current repository commit with one fixed, non-shell git command."""
    root = (project_root or PROJECT_ROOT).resolve()
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    value = result.stdout.strip()
    return value if re.fullmatch(r"[0-9a-f]{40}", value) else "unknown"


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _source_key(chunk: CodeChunk) -> str:
    identity = (
        f"{chunk.file_path}|{chunk.symbol}|{chunk.start_line}|{chunk.end_line}"
    )
    return _digest(identity)


async def index_project_code(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    project_root: Path | None = None,
    commit_sha: str | None = None,
    batch_size: int = 32,
) -> dict[str, int | str]:
    """Idempotently upsert approved code chunks and remove obsolete chunks."""
    root = (project_root or PROJECT_ROOT).resolve()
    sha = commit_sha or get_git_commit_sha(root)
    if not re.fullmatch(r"(?:[0-9a-f]{40}|unknown)", sha):
        raise ValueError("commit_sha must be a full lowercase Git SHA or 'unknown'.")
    if not 1 <= batch_size <= 128:
        raise ValueError("batch_size must be between 1 and 128.")

    discovered_files = discover_project_files(root)
    chunks = []
    for path in discovered_files:
        chunks.extend(chunk_project_file(path, root))
    # Apply one size guard to every language before computing chunk identities.
    chunks = split_oversized_chunks(chunks)
    existing_rows = list((await session.scalars(select(ProjectCodeChunk))).all())
    existing = {row.source_key: row for row in existing_rows}
    expected = {_source_key(chunk) for chunk in chunks}
    changed_chunks = []
    for chunk in chunks:
        key = _source_key(chunk)
        row = existing.get(key)
        digest = _digest(chunk.content)
        if (
            row is None
            or row.content_hash != digest
            or row.embedding_model != embedder.model_name
        ):
            changed_chunks.append((key, chunk, digest))
        elif row is not None:
            row.commit_sha = sha
            row.file_path = chunk.file_path
            row.symbol = chunk.symbol
            row.language = chunk.language
            row.start_line = chunk.start_line
            row.end_line = chunk.end_line

    for key, row in existing.items():
        if key not in expected:
            await session.delete(row)

    indexed = 0
    for offset in range(0, len(changed_chunks), batch_size):
        batch = changed_chunks[offset : offset + batch_size]
        vectors = await embedder.embed_texts([item[1].content for item in batch])
        if len(vectors) != len(batch):
            raise ValueError("Embedding provider returned an unexpected vector count.")
        for (key, chunk, digest), vector in zip(batch, vectors, strict=True):
            values = {
                "source_key": key,
                "file_path": chunk.file_path,
                "symbol": chunk.symbol,
                "language": chunk.language,
                "start_line": chunk.start_line,
                "end_line": chunk.end_line,
                "commit_sha": sha,
                "content": chunk.content,
                "content_hash": digest,
                "embedding": validate_embedding(vector),
                "embedding_model": embedder.model_name,
                "indexed_at": datetime.now(UTC),
            }
            row = existing.get(key)
            if row is None:
                session.add(ProjectCodeChunk(**values))
            else:
                for field, value in values.items():
                    setattr(row, field, value)
            indexed += 1

    await session.flush()
    return {
        "commit_sha": sha,
        "discovered_files": len(discovered_files),
        "chunk_count": len(chunks),
        "updated_chunks": indexed,
        "removed_chunks": sum(key not in expected for key in existing),
    }


def _tokens(text: str) -> list[str]:
    return [item.casefold() for item in TOKEN_RE.findall(text)]


def bm25_scores(query: str, documents: list[str]) -> list[float]:
    """Small dependency-free BM25 implementation for project-code keyword rank."""
    if not documents:
        return []
    tokenized = [_tokens(document) for document in documents]
    query_terms = _tokens(query)
    if not query_terms:
        return [0.0] * len(documents)
    lengths = [len(tokens) for tokens in tokenized]
    average_length = sum(lengths) / max(len(lengths), 1)
    frequencies = [Counter(tokens) for tokens in tokenized]
    document_frequency = Counter()
    for tokens in tokenized:
        document_frequency.update(set(tokens))
    total = len(documents)
    scores = []
    for _document_tokens, counts, length in zip(
        tokenized, frequencies, lengths, strict=True
    ):
        score = 0.0
        for term in query_terms:
            frequency = counts.get(term, 0)
            if not frequency:
                continue
            inverse_frequency = math.log(
                1 + (total - document_frequency[term] + 0.5)
                / (document_frequency[term] + 0.5)
            )
            denominator = frequency + 1.5 * (
                1 - 0.75 + 0.75 * length / max(average_length, 1)
            )
            score += inverse_frequency * frequency * 2.5 / denominator
        scores.append(score)
    return scores


def _cosine_similarity(left: list[float], right: list[float]) -> float:
    if len(left) != len(right):
        return -1.0
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    if not left_norm or not right_norm:
        return -1.0
    dot_product = sum(
        a * b for a, b in zip(left, right, strict=True)
    )
    return dot_product / (left_norm * right_norm)


async def search_project_code(
    session: AsyncSession,
    embedder: EmbeddingProvider,
    *,
    query: str,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Retrieve code with reciprocal-rank fusion of BM25 and Ollama similarity."""
    if not query.strip():
        raise ValueError("query must not be empty.")
    if not 1 <= limit <= 30:
        raise ValueError("limit must be between 1 and 30.")
    rows = list(
        (
            await session.scalars(
                select(ProjectCodeChunk).where(
                    ProjectCodeChunk.embedding_model == embedder.model_name
                ).order_by(ProjectCodeChunk.id.desc()).limit(3000)
            )
        ).all()
    )
    if not rows:
        return []
    query_vectors = await embedder.embed_texts([query.strip()])
    if len(query_vectors) != 1:
        raise ValueError("Embedding provider returned an unexpected vector count.")
    query_vector = validate_embedding(query_vectors[0])

    keyword_values = bm25_scores(
        query,
        [f"{row.file_path}\n{row.symbol}\n{row.content}" for row in rows],
    )
    semantic_values = []
    for row in rows:
        try:
            semantic_values.append(
                _cosine_similarity(query_vector, validate_embedding(row.embedding))
            )
        except (TypeError, ValueError):
            semantic_values.append(-1.0)

    keyword_order = sorted(
        range(len(rows)),
        key=lambda index: (
            -keyword_values[index],
            rows[index].source_key,
        ),
    )
    semantic_order = sorted(
        range(len(rows)),
        key=lambda index: (
            -semantic_values[index],
            rows[index].source_key,
        ),
    )
    keyword_rank = {index: rank for rank, index in enumerate(keyword_order, 1)}
    semantic_rank = {index: rank for rank, index in enumerate(semantic_order, 1)}
    candidates = sorted(
        range(len(rows)),
        key=lambda index: (
            -(1 / (60 + keyword_rank[index]) + 1 / (60 + semantic_rank[index])),
            rows[index].source_key,
        ),
    )
    results = []
    for index in candidates[:limit]:
        row = rows[index]
        results.append(
            {
                "source_ref": f"code:{row.source_key}",
                "source_type": "project_code",
                "file_path": row.file_path,
                "symbol": row.symbol,
                "language": row.language,
                "start_line": row.start_line,
                "end_line": row.end_line,
                "commit_sha": row.commit_sha,
                "excerpt": row.content,
                "keyword_score": keyword_values[index],
                "semantic_score": semantic_values[index],
                "keyword_rank": keyword_rank[index],
                "semantic_rank": semantic_rank[index],
            }
        )
    return results
