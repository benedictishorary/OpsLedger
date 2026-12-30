from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

import yaml
from pydantic import BaseModel
from rank_bm25 import BM25Okapi

KB_DIR = Path(__file__).resolve().parent.parent / "kb"
_TOKEN_RE = re.compile(r"[a-z0-9§]+")
_SECTION_SPLIT_RE = re.compile(r"(?=^##\s+§)", re.MULTILINE)


class PolicyChunk(BaseModel):
    doc_id: str
    title: str
    effective_date: str
    section: str
    text: str
    score: float = 0.0
    supersedes: Optional[str] = None


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _parse_markdown_doc(path: Path) -> list[PolicyChunk]:
    raw = path.read_text(encoding="utf-8")
    frontmatter: dict = {}
    body = raw

    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            frontmatter = yaml.safe_load(parts[1]) or {}
            body = parts[2].strip()

    doc_id = str(frontmatter.get("doc_id", path.stem))
    title = str(frontmatter.get("title", path.stem))
    effective_date = str(frontmatter.get("effective_date", "unknown"))
    supersedes = frontmatter.get("supersedes")

    sections = _SECTION_SPLIT_RE.split(body)
    chunks: list[PolicyChunk] = []

    for sec in sections:
        sec = sec.strip()
        if not sec:
            continue
        lines = sec.splitlines()
        heading = lines[0].lstrip("#").strip()
        # Extract section identifier like "§1.1"
        match = re.match(r"(§\d+(?:\.\d+)?)\s*(.*)", heading)
        if match:
            section_id = match.group(1)
            section_label = f"{section_id} {match.group(2)}".strip()
        else:
            section_id = heading
            section_label = heading

        content = "\n".join(lines[1:]).strip()
        chunks.append(
            PolicyChunk(
                doc_id=doc_id,
                title=title,
                effective_date=effective_date,
                section=section_id,
                text=f"{section_label}: {content}" if content else section_label,
                supersedes=str(supersedes) if supersedes else None,
            )
        )

    return chunks


class PolicyRetriever:
    """BM25 keyword retriever over section-chunked Markdown policy documents."""

    def __init__(self, kb_dir: Path = KB_DIR) -> None:
        self.kb_dir = kb_dir
        self.chunks: list[PolicyChunk] = []
        self._bm25: Optional[BM25Okapi] = None
        self._load_index()

    def _load_index(self) -> None:
        chunks: list[PolicyChunk] = []
        for md_path in sorted(self.kb_dir.glob("*.md")):
            chunks.extend(_parse_markdown_doc(md_path))
        self.chunks = chunks
        tokenized_corpus = [
            _tokenize(f"{c.title} {c.section} {c.effective_date} {c.text}")
            for c in self.chunks
        ]
        if tokenized_corpus:
            self._bm25 = BM25Okapi(tokenized_corpus)

    def search(self, query: str, top_k: int = 5) -> list[PolicyChunk]:
        if not self._bm25 or not query.strip():
            return []
        tokens = _tokenize(query)
        if not tokens:
            return []
        scores = self._bm25.get_scores(tokens)
        ranked = sorted(
            zip(self.chunks, scores),
            key=lambda item: float(item[1]),
            reverse=True,
        )
        results: list[PolicyChunk] = []
        for chunk, score in ranked[:top_k]:
            s = round(float(score), 4)
            if s > 0:
                results.append(chunk.model_copy(update={"score": s}))
        return results


_retriever: Optional[PolicyRetriever] = None


def get_retriever() -> PolicyRetriever:
    global _retriever
    if _retriever is None:
        _retriever = PolicyRetriever()
    return _retriever


def search_policy(query: str, top_k: int = 5) -> list[PolicyChunk]:
    return get_retriever().search(query, top_k=top_k)


def has_relevant_policy(chunks: list[PolicyChunk], min_score: float = 1.5) -> bool:
    if not chunks:
        return False
    return max(c.score for c in chunks) >= min_score
