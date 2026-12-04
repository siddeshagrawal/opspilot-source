import hashlib
import json
import re
from datetime import date
from pathlib import Path

REQUIRED = {"document_id", "title", "document_type", "version", "effective_date"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def bounded_paragraphs(text, limit=1600, overlap=160):
    """Keep whole paragraphs/clauses when possible; exceptionally long clauses split at words."""
    pieces = []
    current = ""
    for paragraph in re.split(r"\n\s*\n", text.strip()):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        if len(paragraph) > limit:
            if current:
                pieces.append(current)
                current = ""
            words = paragraph.split()
            piece = ""
            for word in words:
                if len(word) > limit:
                    raise ValueError("Unbounded token in document")
                if len(piece) + len(word) + 1 > limit:
                    pieces.append(piece)
                    piece = piece[-overlap:].split(" ", 1)[-1] if overlap else ""
                piece = (piece + " " + word).strip()
            current = piece
        elif len(current) + len(paragraph) + 2 <= limit:
            current = (current + "\n\n" + paragraph).strip()
        else:
            pieces.append(current)
            # Overlap whole last paragraph when it fits; never split a normal policy clause.
            tail = current.split("\n\n")[-1]
            current = tail + "\n\n" + paragraph if len(tail) <= overlap and len(tail)+len(paragraph)+2 <= limit else paragraph
    if current:
        pieces.append(current)
    return pieces


def parse_document(path: Path, root: Path):
    raw = path.read_text(encoding="utf-8-sig")
    match = re.match(r"\A---\s*\n(.*?)\n---\s*\n(.*)\Z", raw, re.S)
    if not match:
        raise ValueError(f"Metadata header required: {path.name}")
    metadata = {}
    for line in match[1].splitlines():
        key, separator, value = line.partition(":")
        if not separator or key.strip() in metadata:
            raise ValueError("Invalid or duplicate metadata field")
        metadata[key.strip()] = value.strip()
    if REQUIRED - metadata.keys() or any(not metadata[k] for k in REQUIRED):
        raise ValueError("Incomplete document metadata")
    if metadata["document_type"] not in {"policy", "runbook", "historical"}:
        raise ValueError("Invalid document type")
    if not re.fullmatch(r"[A-Z0-9-]+", metadata["document_id"]):
        raise ValueError("Invalid stable document ID")
    if date.fromisoformat(metadata["effective_date"]) > date.today():
        raise ValueError("Future-effective document cannot enter current index")
    metadata["source_path"] = path.relative_to(root).as_posix()
    body = match[2]
    sections = []
    heading, section_id, lines = metadata["title"], "overview", []
    for line in body.splitlines():
        heading_match = re.match(r"^#{1,6}\s+(.+?)\s+\{#([a-z0-9-]+)\}\s*$", line)
        if re.match(r"^#{1,6}\s", line) and not heading_match:
            raise ValueError("All headings require stable {#section-id} markers")
        if heading_match:
            if "\n".join(lines).strip():
                sections.append((heading, section_id, "\n".join(lines)))
            heading, section_id, lines = heading_match[1], heading_match[2], []
        else:
            lines.append(line)
    if "\n".join(lines).strip():
        sections.append((heading, section_id, "\n".join(lines)))
    if len({s[1] for s in sections}) != len(sections):
        raise ValueError("Duplicate section ID")
    chunks = []
    for heading, section_id, text in sections:
        for ordinal, piece in enumerate(bounded_paragraphs(text)):
            chunk = dict(metadata, section=heading, section_id=section_id, text=piece)
            chunk["content_hash"] = fingerprint(chunk)
            chunk["evidence_id"] = f"{metadata['document_id']}:{section_id}:{ordinal}:{chunk['content_hash'][:16]}"
            chunks.append(chunk)
    if not chunks:
        raise ValueError("Empty knowledge document")
    return chunks


def load_corpus(root):
    root = Path(root)
    paths = sorted(p for p in root.rglob("*") if p.suffix.lower() in {".md", ".txt"} and not p.is_symlink())
    if not paths:
        raise ValueError("No knowledge documents found; refusing accidental empty ingestion")
    chunks, seen = [], set()
    for path in paths:
        parsed = parse_document(path, root)
        doc_id = parsed[0]["document_id"]
        if doc_id in seen:
            raise ValueError("Duplicate document ID")
        seen.add(doc_id)
        chunks.extend(parsed)
    return chunks
