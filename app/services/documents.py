from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from io import BytesIO
from xml.etree import ElementTree

from pypdf import PdfReader


SENSITIVE_PATTERNS = [
    (re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE), "[MASKED_EMAIL]"),
    # IBANs are 15–34 alphanumeric characters, commonly separated by spaces.
    (re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]){11,30}\b", re.IGNORECASE), "[MASKED_IBAN]"),
    (re.compile(r"\b\d{12,19}\b"), "[MASKED_ACCOUNT_OR_CARD]"),
    (re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b"), "[MASKED_TAX_ID]"),
    (re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "[MASKED_ID]"),
    # Preserve common international E.164 numbers and Indian mobile numbers.
    (re.compile(r"(?<!\w)\+[1-9]\d{7,14}(?!\w)"), "[MASKED_PHONE]"),
    (re.compile(r"(?<!\d)(?:\+91[ -]?)?[6-9]\d{9}(?!\d)"), "[MASKED_PHONE]"),
]


@dataclass
class Chunk:
    id: str
    text: str


def mask_sensitive(text: str) -> str:
    for pattern, replacement in SENSITIVE_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def extract_text(filename: str, content: bytes, max_chars: int = 350_000) -> str:
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else "txt"
    if suffix in {"txt", "md", "csv"}:
        text = content.decode("utf-8", errors="replace")
        if len(text) > max_chars:
            raise ValueError(f"Extracted source text exceeds the {max_chars:,}-character limit.")
        return text
    if suffix == "pdf":
        parts = []
        total = 0
        for page in PdfReader(BytesIO(content)).pages:
            part = page.extract_text() or ""
            total += len(part) + 1
            if total > max_chars:
                raise ValueError(f"Extracted source text exceeds the {max_chars:,}-character limit.")
            parts.append(part)
        return "\n".join(parts)
    if suffix == "docx":
        with zipfile.ZipFile(BytesIO(content)) as archive:
            with archive.open("word/document.xml") as xml_part:
                xml = xml_part.read(max_chars * 8 + 1)
            if len(xml) > max_chars * 8:
                raise ValueError(f"The DOCX document part exceeds the {max_chars * 8:,}-byte parsing limit.")
        root = ElementTree.fromstring(xml)
        parts = []
        total = 0
        for node in root.iter("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t"):
            part = node.text or ""
            total += len(part)
            if total > max_chars:
                raise ValueError(f"Extracted source text exceeds the {max_chars:,}-character limit.")
            parts.append(part)
        return "\n".join(parts)
    raise ValueError("Supported formats are .txt, .md, .csv, .pdf, and .docx")


def chunk_text(text: str, size: int = 700) -> list[Chunk]:
    if size < 1:
        raise ValueError("Chunk size must be positive.")
    normalized = re.sub(r"\s+", " ", text).strip()
    sentences = re.split(r"(?<=[.!?])\s+", normalized)
    chunks: list[Chunk] = []
    current = ""

    def append_chunk(value: str) -> None:
        if value:
            chunks.append(Chunk(id=f"chunk-{len(chunks) + 1:03d}", text=value))

    for sentence in sentences:
        # A single sentence may exceed the target (or contain one giant token).
        # Split it into bounded pieces so upload and embedding limits still hold.
        while len(sentence) > size:
            if current:
                append_chunk(current)
                current = ""
            boundary = sentence.rfind(" ", 0, size + 1)
            if boundary <= 0:
                boundary = size
            append_chunk(sentence[:boundary].strip())
            sentence = sentence[boundary:].strip()
        candidate = f"{current} {sentence}".strip()
        if current and len(candidate) > size:
            append_chunk(current)
            current = sentence
        else:
            current = candidate
    append_chunk(current)
    return chunks


def retrieve(query: str, documents: list[dict], limit: int = 6) -> list[dict]:
    terms = {term.lower() for term in re.findall(r"[a-zA-Z]{3,}", query)}
    ranked: list[tuple[float, dict]] = []
    for document in documents:
        for chunk in document.get("chunks", []):
            words = set(re.findall(r"[a-zA-Z]{3,}", chunk["text"].lower()))
            overlap = len(terms & words)
            score = overlap / max(1, len(terms))
            ranked.append((score, {**chunk, "document_id": document["id"], "document_name": document["name"], "relevance": round(score, 2)}))
    return [item for _, item in sorted(ranked, key=lambda pair: pair[0], reverse=True)[:limit]]
