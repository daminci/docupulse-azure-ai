import json
from datetime import datetime, timedelta, timezone
from unittest.mock import patch, MagicMock

import pytest
from azure.cosmos.exceptions import CosmosHttpResponseError

with patch("azure.storage.blob.BlobServiceClient.from_connection_string"), \
     patch("azure.cosmos.CosmosClient"), \
     patch("openai.AzureOpenAI"):
    from src.worker_function.function_app import (
        MAX_BUSY_DEFERRALS,
        chunk_text,
        vectorize_document,
    )


class FakeDocuments:
    """Remembers one document and checks its ETag, like Cosmos DB."""

    def __init__(self, **fields):
        self.document = {"status": "queued", "_etag": "0", **fields}

    def read_item(self, item, partition_key):
        return dict(self.document)

    def replace_item(self, item, body, etag=None, match_condition=None):
        if etag is not None and etag != self.document["_etag"]:
            raise CosmosHttpResponseError(status_code=412)
        self.document = {**body, "_etag": str(int(self.document["_etag"]) + 1)}


def test_chunk_text_overlap():
    sample_text = "A" * 2500
    chunks = chunk_text(sample_text, chunk_size=1000, overlap=200)
    assert len(chunks) == 4
    assert len(chunks[0]) == 1000

def test_vectorize_document_txt():
    documents = FakeDocuments()
    mock_msg = MagicMock(application_properties={})
    mock_msg.get_body.return_value = json.dumps({
        "doc_id": "123",
        "blob_name": "123_notes.txt",
        "filename": "notes.txt"
    }).encode("utf-8")

    with patch("src.worker_function.function_app.blob_service") as mock_blob, \
         patch("src.worker_function.function_app.aoai_client") as mock_aoai, \
         patch("src.worker_function.function_app.documents_container", documents), \
         patch("src.worker_function.function_app.container") as mock_container:
        
        mock_blob.get_blob_client.return_value.download_blob.return_value.readall.return_value = b"Sample document text."
        mock_emb = MagicMock()
        mock_emb.data = [MagicMock(embedding=[0.5, 0.6])]
        mock_aoai.embeddings.create.return_value = mock_emb

        vectorize_document(mock_msg)

        mock_container.upsert_item.assert_called_once()
        upserted_doc = mock_container.upsert_item.call_args[0][0]
        assert upserted_doc["doc_id"] == "123"
        assert upserted_doc["chunk_text"] == "Sample document text."
        assert documents.document["status"] == "completed"
        assert "processing_owner" not in documents.document


def receive_busy_message(lease_seconds, **properties):
    """Deliver a message for a document that another worker has claimed."""
    lease_until = datetime.now(timezone.utc) + timedelta(seconds=lease_seconds)
    documents = FakeDocuments(
        status="processing",
        processing_owner="other-worker",
        processing_lease_until=lease_until.isoformat(),
    )
    body = json.dumps(
        {"doc_id": "123", "blob_name": "123_a.txt", "filename": "a.txt"}
    ).encode("utf-8")
    message = MagicMock(application_properties=properties)
    message.get_body.return_value = body

    with patch("src.worker_function.function_app.documents_container", documents), \
         patch("src.worker_function.function_app.blob_service") as blobs, \
         patch("src.worker_function.function_app.container"), \
         patch("src.worker_function.function_app.generate_embedding", return_value=[0.1]), \
         patch.dict("os.environ", {"ServiceBusConnection": "test"}), \
         patch("src.worker_function.function_app.ServiceBusClient") as client_class:
        blobs.get_blob_client.return_value.download_blob.return_value.readall.return_value = b"Hi"
        client = client_class.from_connection_string.return_value.__enter__.return_value
        sender = client.get_queue_sender.return_value.__enter__.return_value
        vectorize_document(message)
    return documents, sender, body


def test_busy_document_is_retried_after_the_lease():
    documents, sender, body = receive_busy_message(200, traceparent="trace-1")

    sender.schedule_messages.assert_called_once()
    copy, when = sender.schedule_messages.call_args[0]
    assert b"".join(copy.body) == body
    assert copy.application_properties == {"traceparent": "trace-1", "busy_deferrals": 1}
    lease_until = datetime.fromisoformat(documents.document["processing_lease_until"])
    assert when > lease_until
    assert documents.document["processing_owner"] == "other-worker"


def test_busy_document_is_not_deferred_forever():
    with pytest.raises(RuntimeError, match="still busy"):
        receive_busy_message(200, busy_deferrals=MAX_BUSY_DEFERRALS)


def test_expired_lease_is_taken_over():
    documents, sender, _ = receive_busy_message(-1)

    sender.schedule_messages.assert_not_called()
    assert documents.document["status"] == "completed"
