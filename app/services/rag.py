from __future__ import annotations

import json
import os
import hashlib
import logging
import re

from cryptography.fernet import Fernet, InvalidToken
from urllib.parse import urlparse
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import chromadb
from chromadb.errors import NotFoundError


logger = logging.getLogger(__name__)


class RagConfigurationError(RuntimeError):
    """Raised when semantic retrieval cannot be configured or completed."""


def _api_key() -> str:
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise RagConfigurationError("Set LLM_API_KEY or OPENAI_API_KEY in .env before using the remote provider.")
    return key


def provider_configured() -> bool:
    return bool(os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))


def local_llm_configured() -> bool:
    """Treat a loopback Ollama endpoint as a usable local LLM without an API key."""
    host = urlparse(os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).hostname
    return host in {"localhost", "127.0.0.1", "::1"}


def _ollama_base_url() -> str:
    return os.getenv("LLM_BASE_URL", "http://127.0.0.1:11434").rstrip("/").removesuffix("/v1")


def _embed_ollama(texts: list[str]) -> list[list[float]]:
    payload = {"model": os.getenv("EMBEDDING_MODEL", "embeddinggemma"), "input": texts}
    request = Request(
        f"{_ollama_base_url()}/api/embed",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=120) as response:
        vectors = json.loads(response.read().decode("utf-8"))["embeddings"]
    if len(vectors) != len(texts) or not all(isinstance(vector, list) and vector for vector in vectors):
        raise ValueError("Ollama returned incomplete embedding data")
    return vectors


def _embed(texts: list[str]) -> list[list[float]]:
    """Embed with the configured provider, retaining local retrieval on provider failures."""
    if not texts:
        return []
    embedding_provider = os.getenv("EMBEDDING_PROVIDER", "auto").casefold()
    if embedding_provider == "local":
        return [_local_embed(text) for text in texts]
    embedding_base = os.getenv("EMBEDDING_BASE_URL", "").rstrip("/")
    if local_llm_configured() and not embedding_base and embedding_provider != "remote":
        try:
            return _embed_ollama(texts)
        except (HTTPError, URLError, KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            logger.warning("Local Ollama embedding unavailable; using local hashed vectors: %s", exc)
            return [_local_embed(text) for text in texts]
    base_url = embedding_base or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    llm_base = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    separate_provider = bool(embedding_base and embedding_base != llm_base)
    api_key = os.getenv("EMBEDDING_API_KEY") if separate_provider else (os.getenv("EMBEDDING_API_KEY") or os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY"))
    # Never send the Groq chat credential to the separately configured Gemini endpoint.
    if not api_key:
        return [_local_embed(text) for text in texts]
    payload = {"model": os.getenv("EMBEDDING_MODEL", "text-embedding-3-small"), "input": texts}
    request = Request(
        f"{base_url}/embeddings",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=35) as response:  # noqa: S310 - operator-configured API URL
            result = json.loads(response.read().decode("utf-8"))
        items = result["data"]
        if not isinstance(items, list):
            raise ValueError("response contained invalid embedding data")
        # Most OpenAI-compatible providers include indices and may return them
        # out of order. Gemini's compatibility endpoint can omit `index`; in
        # that case preserve the response order, which matches the input order.
        if all(isinstance(item, dict) and "index" in item for item in items):
            items = sorted(items, key=lambda item: item["index"])
        vectors = [item["embedding"] for item in items]
        if len(vectors) != len(texts) or not all(isinstance(vector, list) and vector for vector in vectors):
            raise ValueError("response contained incomplete embedding data")
        return vectors
    except (HTTPError, URLError, KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as exc:
        # Project creation and evidence retrieval stay usable when a configured
        # provider rejects a model, credential, or request.
        logger.warning("Embedding provider unavailable; using local embeddings instead: %s", exc)
        return [_local_embed(text) for text in texts]


def _local_embed(text: str, dimensions: int = 384) -> list[float]:
    """Create stable local vectors so the prototype remains usable without a provider key."""
    vector = [0.0] * dimensions
    for token in re.findall(r"[a-z0-9]{2,}", text.lower()):
        bucket = int.from_bytes(hashlib.sha256(token.encode("utf-8")).digest()[:4], "big") % dimensions
        vector[bucket] += 1.0
    magnitude = sum(value * value for value in vector) ** 0.5
    return [value / magnitude for value in vector] if magnitude else vector


class VectorStore:
    """Persistent ChromaDB store using vectors from an OpenAI-compatible embedding endpoint."""

    def __init__(self) -> None:
        root = Path(os.getenv("VECTOR_DB_PATH", Path(os.getenv("APP_DATA_DIR", "data")) / "chroma"))
        root.mkdir(parents=True, exist_ok=True)
        self.client = chromadb.PersistentClient(path=str(root))
        key = os.getenv("APP_DATA_ENCRYPTION_KEY")
        try:
            self._cipher = Fernet(key.encode("ascii")) if key else None
        except (ValueError, UnicodeEncodeError) as exc:
            raise RuntimeError("APP_DATA_ENCRYPTION_KEY must be a valid Fernet key.") from exc

    def _protect(self, value: str) -> str:
        if self._cipher is None or not value:
            return value
        return "enc1:" + self._cipher.encrypt(value.encode("utf-8")).decode("ascii")

    def _restore(self, value: str) -> str:
        if not value.startswith("enc1:"):
            return value
        if self._cipher is None:
            raise RagConfigurationError("This vector collection is encrypted; configure APP_DATA_ENCRYPTION_KEY.")
        try:
            return self._cipher.decrypt(value[5:].encode("ascii")).decode("utf-8")
        except (InvalidToken, UnicodeEncodeError, UnicodeDecodeError) as exc:
            raise RagConfigurationError("Vector data could not be decrypted with the configured key.") from exc

    @staticmethod
    def _collection_name(project_id: str) -> str:
        return f"finreq_{project_id}"

    @staticmethod
    def configuration() -> dict[str, str]:
        """Return safe-to-display settings without exposing provider credentials."""
        remote_provider = provider_configured()
        local_provider = local_llm_configured()
        llm_available = remote_provider or local_provider
        embedding_model = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")
        embedding_provider = os.getenv("EMBEDDING_PROVIDER", "auto").casefold()
        embedding_base = os.getenv("EMBEDDING_BASE_URL", "").rstrip("/")
        llm_base = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        separate_provider = bool(embedding_base and embedding_base != llm_base)
        embedding_key_configured = bool(os.getenv("EMBEDDING_API_KEY")) if separate_provider else (remote_provider or bool(os.getenv("EMBEDDING_API_KEY")))
        if local_provider and not embedding_base and embedding_provider != "remote":
            embedding_model = f"{embedding_model} (local Ollama; ChromaDB falls back to hashed vectors if unavailable)"
        elif embedding_provider == "local" or not embedding_key_configured:
            embedding_model = "Local hashed embeddings (384 dimensions)"
        else:
            embedding_model = f"{embedding_model} via {urlparse(embedding_base or llm_base).hostname}"
        return {
            "vector_database": "ChromaDB",
            "embedding_model": embedding_model,
            "llm_model": os.getenv("LLM_MODEL", "gpt-4o-mini") if llm_available else "Evidence-only fallback",
            "collection_scope": "One persistent collection per project",
        }

    def index(self, project_id: str, documents: list[dict]) -> int:
        ids: list[str] = []
        texts: list[str] = []
        metadata: list[dict[str, str]] = []
        for document in documents:
            for chunk in document.get("chunks", []):
                ids.append(f"{document['id']}:{chunk['id']}")
                texts.append(chunk["text"])
                metadata.append({
                    "document_id": document["id"], "document_name": document["name"], "chunk_id": chunk["id"],
                    "source_url": document.get("source_url", ""), "source_version": document.get("version", ""),
                    "effective_date": document.get("effective_date", ""),
                })
        if not texts:
            raise RagConfigurationError("No text chunks were available for semantic indexing.")
        try:
            collection = self.client.get_or_create_collection(
                self._collection_name(project_id), metadata={"hnsw:space": "cosine"}
            )
            # Keep provider requests bounded and avoid loading all embeddings
            # for a project into one request or ChromaDB upsert.
            batch_size = 64
            for start in range(0, len(texts), batch_size):
                end = start + batch_size
                protected_texts = [self._protect(text) for text in texts[start:end]]
                protected_metadata = [
                    {key: self._protect(value) if isinstance(value, str) else value for key, value in item.items()}
                    for item in metadata[start:end]
                ]
                collection.upsert(ids=ids[start:end], documents=protected_texts, metadatas=protected_metadata,
                                  embeddings=_embed(texts[start:end]))
        except RagConfigurationError:
            try:
                self.client.delete_collection(self._collection_name(project_id))
            except Exception:
                pass
            raise
        except Exception as exc:
            try:
                self.client.delete_collection(self._collection_name(project_id))
            except Exception:
                pass
            raise RagConfigurationError("The vector database could not index the project sources.") from exc
        return len(texts)

    def delete_project(self, project_id: str) -> None:
        """Remove a project's persisted source vectors and metadata."""
        try:
            self.client.delete_collection(self._collection_name(project_id))
        except NotFoundError:
            # Makes a retry safe if storage removal failed after vector cleanup.
            return
        except Exception as exc:
            raise RagConfigurationError("The project's vector data could not be removed.") from exc

    def retrieve(self, project_id: str, query: str, limit: int = 6) -> list[dict]:
        try:
            collection = self.client.get_collection(self._collection_name(project_id))
        except NotFoundError as exc:
            raise RagConfigurationError("The project's vector collection is unavailable. Recreate the project to index its sources.") from exc
        try:
            result = collection.query(
                query_embeddings=_embed([query]),
                n_results=min(limit, collection.count()),
                include=["documents", "metadatas", "distances"],
            )
        except Exception as exc:
            raise RagConfigurationError("The vector database could not retrieve project evidence.") from exc
        documents = result.get("documents", [[]])[0]
        metadata = result.get("metadatas", [[]])[0]
        distances = result.get("distances", [[]])[0]
        return [
            {
                "id": self._restore(item["chunk_id"]),
                "text": self._restore(text),
                "document_id": self._restore(item["document_id"]),
                "document_name": self._restore(item["document_name"]),
                "relevance": round(max(0.0, 1 - (distance / 2)), 2),
                "source_url": self._restore(item.get("source_url", "")) or None,
                "source_version": self._restore(item.get("source_version", "")) or None,
                "effective_date": self._restore(item.get("effective_date", "")) or None,
            }
            for text, item, distance in zip(documents, metadata, distances, strict=True)
        ]
