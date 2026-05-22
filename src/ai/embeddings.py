import numpy as np
from sentence_transformers import SentenceTransformer
import faiss

from src.config import settings


class SemanticSearchIndex:
    def __init__(self) -> None:
        self.model = SentenceTransformer(settings.embedding_model)
        self.index = None
        self.records: list[dict] = []

    def build_index(self, orders: list[dict]) -> None:
        self.records = orders
        if not orders:
            self.index = None
            return

        # FAISS expects float32; numpy defaults to float64 so cast explicitly
        embeddings = self.model.encode([self._record_text(r) for r in orders], convert_to_numpy=True).astype(np.float32)
        dim = embeddings.shape[1]
        self.index = faiss.IndexFlatIP(dim)
        faiss.normalize_L2(embeddings)
        self.index.add(embeddings)

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        if self.index is None or not self.records:
            return []
        query_emb = self.model.encode([query], convert_to_numpy=True).astype(np.float32)
        faiss.normalize_L2(query_emb)
        distances, indices = self.index.search(query_emb, top_k)
        results: list[dict] = []
        for score, idx in zip(distances[0], indices[0]):
            if idx < 0 or idx >= len(self.records):
                continue
            record = self.records[idx].copy()
            record["score"] = float(score)
            results.append(record)
        return results

    def _record_text(self, record: dict) -> str:
        return f"customer {record['customer_id']}, ${record['amount_usd']} {record['currency']}, {record['order_date']}"
