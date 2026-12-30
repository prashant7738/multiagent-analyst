"""Indexing uses every embedding slot, and each row keeps its own vector."""
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from api.services import job_manager, rag_service


class TestIndexBatches(unittest.TestCase):
    def test_all_slots_are_used_and_vectors_stay_with_their_rows(self):
        slots = rag_service._EMBED_CONCURRENCY
        full = threading.Barrier(slots)  # opens only when every slot is in use at once
        numbers: dict[str, float] = {}
        saved = []

        def embed(batch, *args, **kwargs):
            full.wait(timeout=5)
            for text in batch:
                numbers[text] = float(len(numbers))
            return [[numbers[text]] for text in batch]

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sales.csv"
            path.write_text("Item,Amount\n" + "".join(f"Item {i},{i}\n" for i in range(slots * 100)))
            job = SimpleNamespace(job_id="job-1", result={}, state={}, csv_path=str(path))
            manager = SimpleNamespace(set_rag_progress=lambda *args, **kwargs: None)
            with patch.object(rag_service, "_ensure_schema"), \
                    patch.object(rag_service, "_delete_job_docs"), \
                    patch.object(rag_service, "_facts_to_documents", return_value=[]), \
                    patch.object(rag_service, "embed_batch", embed), \
                    patch.object(rag_service, "get_settings", lambda: SimpleNamespace(rag_max_rows=1000, rag_read_chunk_rows=1000, rag_embed_batch_size=100)), \
                    patch.object(rag_service, "_insert_documents", lambda job_id, docs, vectors: saved.extend(zip(docs, vectors))), \
                    patch.object(job_manager, "get_job_manager", lambda: manager):
                info = rag_service.build_rag_index(job)

        self.assertEqual(info["sampled_rows"], slots * 100)
        self.assertEqual([doc["row_index"] for doc, _ in saved], list(range(slots * 100)))
        self.assertTrue(all(vector == [numbers[doc["text"]]] for doc, vector in saved))


if __name__ == "__main__":
    unittest.main()
