"""Chunk storage in Milvus: text + dense vector + BM25 keyword index + metadata, one row per chunk.

The pipeline depends only on the `ChunkStore` Protocol, so tests use an in-memory fake and a future
store (another vector DB, a managed Milvus) is one new class.
"""

from dataclasses import asdict
from typing import Any, Protocol

from org_intel.ingestion.models import Chunk

# Reads see every write that came before them, without a slow flush to disk after each document
_STRONG = {"consistency_level": "Strong"}

# Size limits for text fields (Milvus needs a max length per VARCHAR field)
_SHORT = 512
_TEXT = 65_535

_METADATA_FIELDS: dict[str, int] = {  # name -> max length; all VARCHAR
    "source": _SHORT,
    "file_hash": 64,
    "doc_no": 128,
    "title": _SHORT,
    "doc_type": 64,
    "department": 64,
    "date": 32,
    "version": 32,
    "access_level": 64,
}
_ROW_FIELDS = ["id", "text", "dense", *_METADATA_FIELDS, "is_latest", "page", "chunk_index"]
# What a search returns per chunk: everything except the vectors
CHUNK_FIELDS = ["id", "text", *_METADATA_FIELDS, "is_latest", "page", "chunk_index"]


class ChunkStore(Protocol):
    def file_hash_of(self, source: str) -> str | None: ...

    def replace_document(self, source: str, chunks: list[Chunk], vectors: list[list[float]]) -> None: ...

    def revisions(self, doc_no: str) -> list[dict[str, str]]: ...

    def delete_document(self, source: str) -> None: ...

    def set_latest(self, doc_no: str, latest_source: str) -> int: ...


def _like_escape(value: str) -> str:
    """In a `like` pattern, % and _ are wildcards: escape them so they match themselves."""
    return value.replace("%", r"\%").replace("_", r"\_")


def _quote(value: str) -> str:
    """Make a value safe inside a Milvus filter expression."""
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


class MilvusChunkStore:
    def __init__(self, uri: str, collection: str, timeout: float | None = None) -> None:
        from pymilvus import MilvusClient  # imported here so unit tests don't need Milvus

        self._client = MilvusClient(uri=uri, timeout=timeout)
        self.collection = collection

    # --- setup -----------------------------------------------------------------

    def exists(self) -> bool:
        return self._client.has_collection(self.collection)

    def ensure_collection(self, dim: int) -> None:
        """Create the collection with its schema and indexes if it doesn't exist yet."""
        if self.exists():
            return
        self._client.create_collection(
            self.collection, schema=self._schema(dim), index_params=self._indexes()
        )

    def _schema(self, dim: int) -> Any:
        from pymilvus import DataType, Function, FunctionType

        schema = self._client.create_schema(auto_id=False)
        schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=_SHORT)
        # enable_analyzer: Milvus splits the text into words, which BM25 needs
        schema.add_field("text", DataType.VARCHAR, max_length=_TEXT, enable_analyzer=True)
        schema.add_field("dense", DataType.FLOAT_VECTOR, dim=dim)
        schema.add_field("sparse", DataType.SPARSE_FLOAT_VECTOR)  # filled by Milvus from `text`
        for name, length in _METADATA_FIELDS.items():
            schema.add_field(name, DataType.VARCHAR, max_length=length)
        schema.add_field("is_latest", DataType.BOOL)
        schema.add_field("page", DataType.INT64)
        schema.add_field("chunk_index", DataType.INT64)
        schema.add_function(
            Function(
                name="text_bm25",
                function_type=FunctionType.BM25,
                input_field_names=["text"],
                output_field_names=["sparse"],
            )
        )
        return schema

    def _indexes(self) -> Any:
        params = self._client.prepare_index_params()
        params.add_index("dense", index_type="HNSW", metric_type="COSINE")
        params.add_index("sparse", index_type="SPARSE_INVERTED_INDEX", metric_type="BM25")
        return params

    def drop(self) -> None:
        if self.exists():
            self._client.drop_collection(self.collection)

    # --- ChunkStore ------------------------------------------------------------------

    def file_hash_of(self, source: str) -> str | None:
        """Hash of the stored version of this file, or None if it isn't stored."""
        if not self.exists():
            return None
        rows = self._client.query(
            self.collection, filter=f"source == {_quote(source)}", output_fields=["file_hash"], limit=1,
            **_STRONG,
        )
        return rows[0]["file_hash"] if rows else None

    def replace_document(self, source: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Delete the file's old chunks, insert the new ones."""
        if len(chunks) != len(vectors):
            raise ValueError(f"{len(chunks)} chunks but {len(vectors)} vectors")
        if not chunks:
            return
        self.ensure_collection(dim=len(vectors[0]))
        self._client.delete(self.collection, filter=f"source == {_quote(source)}")
        rows = [{**asdict(chunk), "dense": vector} for chunk, vector in zip(chunks, vectors)]
        self._client.insert(self.collection, rows)

    def doc_no_of(self, source: str) -> str | None:
        """The document number a stored file was read as (None if the file isn't stored)."""
        if not self.exists():
            return None
        rows = self._client.query(self.collection, filter=f"source == {_quote(source)}",  # any passage will do
                                  output_fields=["doc_no"], limit=1, **_STRONG)
        return rows[0]["doc_no"] if rows else None

    def delete_document(self, source: str) -> None:
        """Remove every chunk of one file (scripts/remove_document.py; tests clean up with this)."""
        if self.exists():
            self._client.delete(self.collection, filter=f"source == {_quote(source)}")

    def revisions(self, doc_no: str) -> list[dict[str, str]]:
        """One entry per stored file with this doc_no: source, date, version."""
        rows = self._client.query(
            self.collection,
            filter=f"doc_no == {_quote(doc_no)} and chunk_index == 0",
            output_fields=["source", "date", "version"],
            **_STRONG,
        )
        return [{"source": r["source"], "date": r["date"], "version": r["version"]} for r in rows]

    def set_latest(self, doc_no: str, latest_source: str) -> int:
        """Mark chunks of `latest_source` is_latest=True, other revisions False. Returns rows changed."""
        rows = self._client.query(
            self.collection, filter=f"doc_no == {_quote(doc_no)}", output_fields=_ROW_FIELDS, **_STRONG
        )
        changed = [
            {**{k: r[k] for k in _ROW_FIELDS}, "is_latest": r["source"] == latest_source}
            for r in rows
            if r["is_latest"] != (r["source"] == latest_source)
        ]
        if changed:
            # upsert = replace whole rows by id (Milvus can't update one field); BM25 is recomputed
            self._client.upsert(self.collection, changed)
        return len(changed)

    # --- inspection (scripts, tests, M4) -------------------------------------------

    def count(self, filter_expr: str = "") -> int:
        if not self.exists():
            return 0
        rows = self._client.query(self.collection, filter=filter_expr, output_fields=["count(*)"], **_STRONG)
        return int(rows[0]["count(*)"])

    def query(self, filter_expr: str, fields: list[str], limit: int | None = None) -> list[dict[str, Any]]:
        kwargs = {"limit": limit} if limit else {}
        return self._client.query(self.collection, filter=filter_expr, output_fields=fields, **kwargs, **_STRONG)

    def search_dense(self, vector: list[float], limit: int, filter_expr: str = "") -> list[dict[str, Any]]:
        return self._search([vector], "dense", limit, filter_expr)

    def search_keywords(self, text: str, limit: int, filter_expr: str = "") -> list[dict[str, Any]]:
        return self._search([text], "sparse", limit, filter_expr)

    def _search(self, data: list[Any], field: str, limit: int, filter_expr: str) -> list[dict[str, Any]]:
        hits = self._client.search(
            self.collection, data=data, anns_field=field, limit=limit, filter=filter_expr,
            output_fields=CHUNK_FIELDS, **_STRONG,
        )[0]
        return [{"score": h["distance"], **h["entity"]} for h in hits]

    # --- query time (M4) ------------------------------------------------------------

    def hybrid_search(
        self, vector: list[float], text: str, limit: int, filter_expr: str, rrf_k: int
    ) -> list[dict[str, Any]]:
        """Meaning search + BM25 keyword search in one call, merged by rank (RRF). Best first."""
        from pymilvus import AnnSearchRequest, RRFRanker

        requests = [
            AnnSearchRequest([vector], "dense", {"metric_type": "COSINE"}, limit, expr=filter_expr or None),
            AnnSearchRequest([text], "sparse", {"metric_type": "BM25"}, limit, expr=filter_expr or None),
        ]
        hits = self._client.hybrid_search(
            self.collection, requests, RRFRanker(rrf_k), limit=limit, output_fields=CHUNK_FIELDS, **_STRONG
        )[0]
        return [{"score": h["distance"], **h["entity"]} for h in hits]

    def chunks_containing(self, code: str, limit: int, filter_expr: str = "") -> list[dict[str, Any]]:
        """Chunks whose text contains `code` literally (e.g. "HX-4421", never "HX-4412")."""
        expr = f"text like {_quote('%' + _like_escape(code) + '%')}"
        if filter_expr:
            expr = f"({expr}) and ({filter_expr})"
        return self.query(expr, CHUNK_FIELDS, limit=limit)

    def chunks_of(self, source: str, indexes: list[int], access_level: str) -> list[dict[str, Any]]:
        """M12.1: passages of one file by position (the neighbours of a hit), at one access level only."""
        if not indexes:
            return []
        expr = (f"source == {_quote(source)} and access_level == {_quote(access_level)} "
                f"and chunk_index in {sorted(set(indexes))}")
        return self._client.query(self.collection, filter=expr, output_fields=["text", "chunk_index"], **_STRONG)

    def id_exists(self, code: str) -> bool:
        """Does `code` appear in any stored text chunk (any revision, any access level)?

        Summary chunks don't count: they are LLM-written, so a code there is not proof it is in a document."""
        return bool(self.chunks_containing(code, limit=1, filter_expr="chunk_index >= 0"))

    def close(self) -> None:
        self._client.close()
