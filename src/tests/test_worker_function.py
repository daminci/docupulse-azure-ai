import json
from unittest.mock import patch, MagicMock

with patch("azure.storage.blob.BlobServiceClient.from_connection_string"), \
     patch("azure.cosmos.CosmosClient"), \
     patch("openai.AzureOpenAI"):
    from src.worker_function.function_app import chunk_text, vectorize_document

def test_chunk_text_overlap():
    sample_text = "A" * 2500
    chunks = chunk_text(sample_text, chunk_size=1000, overlap=200)
    assert len(chunks) == 4
    assert len(chunks[0]) == 1000

def test_vectorize_document_txt():
    mock_msg = MagicMock(application_properties={})
    mock_msg.get_body.return_value = json.dumps({
        "doc_id": "123",
        "blob_name": "123_notes.txt",
        "filename": "notes.txt"
    }).encode("utf-8")

    with patch("src.worker_function.function_app.blob_service") as mock_blob, \
         patch("src.worker_function.function_app.aoai_client") as mock_aoai, \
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
