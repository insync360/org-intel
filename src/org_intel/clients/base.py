"""Small interfaces for model clients.

Code elsewhere depends only on these, so NVIDIA's hosted API can later be swapped
for self-hosted NIMs (or anything else) by writing one new class.
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Message:
    role: str  # "system" | "user" | "assistant"
    content: str


@dataclass(frozen=True)
class RerankResult:
    index: int  # position in the passages list that was sent
    score: float  # higher = more relevant (raw logit)


class ChatClient(Protocol):
    def chat(self, messages: list[Message], **options: object) -> str: ...


class Embedder(Protocol):
    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class Reranker(Protocol):
    def rerank(self, query: str, passages: list[str]) -> list[RerankResult]: ...
