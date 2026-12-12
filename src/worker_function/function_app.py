import os
import io
import json
import uuid
import logging
import azure.functions as func
from azure.storage.blob import BlobServiceClient
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
from pypdf import PdfReader

app = func.FunctionApp()

blob_service = BlobServiceClient.from_connection_string(os.getenv("AZURE_STORAGE_CONNECTION_STRING"))
cosmos_client = CosmosClient(os.getenv("COSMOS_ENDPOINT"), credential=os.getenv("COSMOS_KEY"))
container = cosmos_client.get_database_client("docupulse").get_container_client("vectors")

aoai_client = AzureOpenAI(
    api_key=os.getenv("AZURE_OPENAI_KEY"),
    api_version="2024-06-01",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
)

def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 150) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + chunk_size])
        start += chunk_size - overlap
    return chunks

@app.service_bus_queue_trigger(
    arg_name="azservicebus",
    queue_name="doc-processing-queue",
    connection="ServiceBusConnection"
)
def vectorize_document(azservicebus: func.ServiceBusMessage):
    msg = json.loads(azservicebus.get_body().decode("utf-8"))
    blob_name = msg["blob_name"]
    filename = msg["filename"]
    doc_id = msg["doc_id"]

    logging.info(f"Processing document: {blob_name}")

    # 1. Download file from Blob Storage
    blob_client = blob_service.get_blob_client(container="documents", blob=blob_name)
    raw_bytes = blob_client.download_blob().readall()

    # 2. Extract text (supports PDF and plain text)
    if filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(raw_bytes))
        full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
    else:
        full_text = raw_bytes.decode("utf-8", errors="ignore")

    chunks = chunk_text(full_text)

    # 3. Generate embeddings and upsert into Cosmos DB
    for idx, chunk in enumerate(chunks):
        emb_resp = aoai_client.embeddings.create(
            input=chunk,
            model=os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT", "text-embedding-3-small")
        )
        vector = emb_resp.data[0].embedding

        container.upsert_item({
            "id": f"{doc_id}_{idx}",
            "doc_id": doc_id,
            "filename": filename,
            "chunk_index": idx,
            "chunk_text": chunk,
            "embedding": vector
        })

    logging.info(f"Successfully vectorized {len(chunks)} chunks for {filename}")
