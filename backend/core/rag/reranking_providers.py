"""SoAI - Remote reranking provider contracts [backend/core/rag/reranking_providers.py]"""
# SPDX-License-Identifier: LicenseRef-SoAI-Source-1.0

from __future__ import annotations

from dataclasses import dataclass

__all__ = (
    "DEFAULT_RERANK_PROVIDER",
    "RerankProvider",
    "normalize_rerank_model",
    "resolve_rerank_provider",
)

DEFAULT_RERANK_PROVIDER = "cohere"


def normalize_rerank_model(provider: str, model: str) -> str:
    if provider == "pinecone" and model.casefold() in ("pinecone-rerank-v0", "pinecone"):
        return "bge-reranker-v2-m3"
    return model


@dataclass(frozen=True, slots=True)
class RerankProvider:
    url: str
    default_model: str
    documents_field: str = "documents"
    limit_field: str = "top_n"
    results_field: str = "results"
    score_field: str = "relevance_score"
    return_documents_field: str | None = "return_documents"
    document_objects: bool = False
    api_version: str | None = None


def resolve_rerank_provider(provider: str) -> RerankProvider | None:
    match provider:
        case "cohere":
            return RerankProvider("https://api.cohere.ai/v1/rerank", "rerank-english-v3.0")
        case "jina":
            return RerankProvider("https://api.jina.ai/v1/rerank", "jina-reranker-v1-base-en")
        case "voyage":
            return RerankProvider(
                "https://api.voyageai.com/v1/rerank",
                "rerank-lite-1",
                limit_field="top_k",
                results_field="data",
            )
        case "mixedbread.ai":
            return RerankProvider(
                "https://api.mixedbread.ai/v1/reranking",
                "mixedbread-ai/mxbai-rerank-large-v1",
                documents_field="input",
                limit_field="top_k",
                results_field="data",
                score_field="score",
                return_documents_field="return_input",
            )
        case "pinecone":
            return RerankProvider(
                "https://api.pinecone.io/rerank",
                "bge-reranker-v2-m3",
                results_field="data",
                score_field="score",
                document_objects=True,
                api_version="2024-10",
            )
        case "isaacus":
            return RerankProvider(
                "https://api.isaacus.com/v1/rerankings",
                "kanon-universal-classifier",
                documents_field="texts",
                score_field="score",
                return_documents_field=None,
            )
        case _:
            return None
