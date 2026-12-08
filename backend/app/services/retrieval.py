"""Lightweight retrieval over uploaded documents.

Large documents are never sent to the LLM whole. They are split into paragraph-aligned
chunks, and only the chunks most relevant to a query (a topic, a role's requirements)
are passed on. Ranking is BM25 over word tokens: no extra dependency and deterministic,
which keeps tests reproducible.
"""
import math
import re
from collections import Counter

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "your", "you", "are", "was", "were", "have",
    "what", "how", "when", "into", "their", "they", "them", "its", "not", "but", "can", "will", "all",
    "any", "has", "had", "of", "to", "in", "on", "a", "an", "is", "it", "as", "by", "or", "be", "at",
}


def tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9+#]{2,}", text.lower()) if w not in STOPWORDS]


def chunk_text(text: str, max_chars: int = 900) -> list[str]:
    """Split on blank lines/lines and pack paragraphs into chunks of at most ``max_chars``."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    chunks: list[str] = []
    current = ""
    for para in paragraphs:
        while len(para) > max_chars:  # a single huge paragraph: hard-wrap at a word boundary
            cut = para.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            if current:
                chunks.append(current)
                current = ""
            chunks.append(para[:cut].strip())
            para = para[cut:].strip()
        if current and len(current) + len(para) + 1 > max_chars:
            chunks.append(current)
            current = para
        else:
            current = f"{current}\n{para}" if current else para
    if current:
        chunks.append(current)
    return chunks


def rank_chunks(query: str, chunks: list[str], k: int = 3, k1: float = 1.5, b: float = 0.75) -> list[str]:
    """Return up to ``k`` chunks ordered by BM25 relevance to ``query``; chunks with no overlap are dropped."""
    query_terms = set(tokens(query))
    if not query_terms or not chunks:
        return []
    docs = [Counter(tokens(chunk)) for chunk in chunks]
    avg_len = sum(sum(doc.values()) for doc in docs) / len(docs) or 1
    df = Counter(term for doc in docs for term in set(doc) if term in query_terms)
    n = len(docs)
    scored = []
    for index, doc in enumerate(docs):
        length = sum(doc.values())
        score = 0.0
        for term in query_terms:
            tf = doc.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            score += idf * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / avg_len))
        if score > 0:
            scored.append((score, index))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [chunks[index] for _, index in scored[:k]]


def select_context(text: str, query: str, budget: int = 2500, k: int = 4) -> str:
    """The most relevant parts of ``text`` for ``query``, within ``budget`` characters.

    Short documents are returned whole; for long ones the beginning is used only when
    nothing matches the query.
    """
    text = text or ""
    if len(text) <= budget:
        return text
    # Chunks are sized against the budget so the best match always fits.
    chunks = chunk_text(text, max_chars=max(200, min(900, budget // 2)))
    picked = rank_chunks(query, chunks, k=k) or chunks[:k]
    out = []
    used = 0
    for chunk in picked:
        if used + len(chunk) > budget:
            continue
        out.append(chunk)
        used += len(chunk) + 2
    return "\n\n".join(out) or picked[0][:budget]


def normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def quote_in_text(quote: str, text: str, min_len: int = 6) -> bool:
    """True when ``quote`` appears in ``text`` (ignoring case and whitespace): used to reject invented evidence."""
    q = normalise(quote).strip(" \"'“”.…")
    return len(q) >= min_len and q in normalise(text)
