import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

# Patch Azure SDK clients before importing main
with patch("azure.storage.blob.BlobServiceClient.from_connection_string"), \
     patch("azure.servicebus.ServiceBusClient.from_connection_string"), \
     patch("azure.cosmos.CosmosClient"), \
     patch("openai.AzureOpenAI"):
    from src.api_gateway.main import app

client = TestClient(app)

def test_upload_endpoint_success():
    with patch("src.api_gateway.main.blob_service") as mock_blob, \
         patch("src.api_gateway.main.sb_client") as mock_sb:
        
        mock_sender = MagicMock()
        mock_sb.get_queue_sender.return_value.__enter__.return_value = mock_sender

        response = client.post(
            "/upload",
            files={"file": ("sample.txt", b"Hello Azure RAG", "text/plain")}
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "queued"
        assert "sample.txt" in data["blob_name"]
        mock_blob.get_blob_client.return_value.upload_blob.assert_called_once()
        mock_sender.send_messages.assert_called_once()

def test_ask_endpoint_success():
    with patch("src.api_gateway.main.aoai_client") as mock_aoai, \
         patch("src.api_gateway.main.container") as mock_container:
        
        # Mock embedding response
        mock_emb = MagicMock()
        mock_emb.data = [MagicMock(embedding=[0.1, 0.2, 0.3])]
        mock_aoai.embeddings.create.return_value = mock_emb

        # Mock Cosmos DB vector query result
        mock_container.query_items.return_value = [
            {
                "doc_id": "123",
                "filename": "sample.txt",
                "chunk_text": "Azure Cosmos DB supports vector search.",
                "similarity_score": 0.95
            }
        ]

        # Mock Chat Completion response
        mock_chat = MagicMock()
        mock_chat.choices = [MagicMock(message=MagicMock(content="Yes, Cosmos DB supports vector search."))]
        mock_aoai.chat.completions.create.return_value = mock_chat

        response = client.post("/ask", json={"question": "Does Cosmos DB support vector search?", "top_k": 2})

        assert response.status_code == 200
        data = response.json()
        assert "Cosmos DB supports vector search" in data["answer"]
        assert data["sources"] == [
            {"doc_id": "123", "filename": "sample.txt", "score": 0.95}
        ]
