import os
import io
import json
import logging
import azure.functions as func
from azure.storage.blob import BlobServiceClient
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
from pypdf import PdfReader
from pathlib import Path
from azure.cosmos import CosmosClient
from azure.cosmos.documents import SSLConfiguration
from datetime import datetime, timezone
from opentelemetry import propagate, trace

from worker_telemetry import setup_telemetry

setup_telemetry()
tracer = trace.get_tracer("docupulse.worker")

app = func.FunctionApp()

blob_service = BlobServiceClient.from_connection_string(os.getenv("AZURE_STORAGE_CONNECTION_STRING"))
# cosmos_client = CosmosClient(os.getenv("COSMOS_ENDPOINT"), credential=os.getenv("COSMOS_KEY"))

COSMOS_IS_EMULATOR = os.getenv(
    "COSMOS_IS_EMULATOR", "false"
).lower() == "true"

cosmos_options = {
    "connection_mode": "Gateway",
    "enable_endpoint_discovery": not COSMOS_IS_EMULATOR,
}

if COSMOS_IS_EMULATOR:
    cert_path = (
        Path(__file__).resolve().parents[2]
        / "certs"
        / "cosmos-emulator.pem"
    )

    if not cert_path.is_file():
        raise FileNotFoundError(
            f"Cosmos emulator certificate missing: {cert_path}"
        )

    ssl_config = SSLConfiguration()
    ssl_config.SSLCaCerts = str(cert_path)

    cosmos_options["ssl_config"] = ssl_config

cosmos_client = CosmosClient(
    os.getenv("COSMOS_ENDPOINT"),
    credential=os.getenv("COSMOS_KEY"),
    **cosmos_options
)

container = cosmos_client.get_database_client("docupulse").get_container_client("vectors")
documents_container = (
    cosmos_client
    .get_database_client("docupulse")
    .get_container_client("documents")
)


import hashlib


def generate_embedding(text: str) -> list[float]:
    if AI_MODE == "mock":
        digest = hashlib.sha256(text.encode("utf-8")).digest()

        return [
            float(digest[i % len(digest)]) / 255.0
            for i in range(1536)
        ]

    response = aoai_client.embeddings.create(
        input=text,
        model=os.getenv(
            "AZURE_OPENAI_EMBED_DEPLOYMENT",
            "text-embedding-3-small"
        )
    )

    return response.data[0].embedding

AI_MODE = os.getenv("DOCUPULSE_AI_MODE", "azure").lower()

if AI_MODE == "azure":
    aoai_client = AzureOpenAI(
        api_key=os.getenv("AZURE_OPENAI_KEY"),
        api_version="2024-06-01",
        azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
    )
else:
    aoai_client = None

def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 150) -> list[str]:
    chunks = []
    start = 0
    while start < len(text):
        chunks.append(text[start:start + chunk_size])
        start += chunk_size - overlap
    return chunks

""" Add "ServiceBusConnection": "<your-connection-string>" 
to your Azure Function's local.settings.json (or App Settings)."""

def update_document_status(
    doc_id: str,
    status: str,
    chunk_count: int | None = None,
    error_message: str | None = None
):
    document = documents_container.read_item(
        item=doc_id,
        partition_key=doc_id
    )

    document["status"] = status
    document["updated_at"] = datetime.now(timezone.utc).isoformat()

    if chunk_count is not None:
        document["chunk_count"] = chunk_count

    if error_message is not None:
        document["error_message"] = error_message
    elif status == "completed":
        document.pop("error_message", None)

    documents_container.replace_item(
        item=doc_id,
        body=document
    )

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

    # Continue the trace that the API started when it queued the message
    trace_context = propagate.extract(azservicebus.application_properties or {})

    with tracer.start_as_current_span(
        "process document",
        context=trace_context,
        kind=trace.SpanKind.CONSUMER,
        attributes={"docupulse.doc_id": doc_id}
    ):
        process_document(doc_id, blob_name, filename)


def process_document(doc_id: str, blob_name: str, filename: str):
    try:
        update_document_status(doc_id, "processing")
        
        if (
            os.getenv("DOCUPULSE_AI_MODE") == "mock"
            and os.getenv("DOCUPULSE_TEST_FAILURE") == "true"
        ):
            raise RuntimeError("Intentional DocuPulse test failure")
        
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
        trace.get_current_span().set_attribute("docupulse.chunk_count", len(chunks))

        for idx, chunk in enumerate(chunks):
            with tracer.start_as_current_span("generate embedding"):
                vector = generate_embedding(chunk)

            container.upsert_item({
                "id": f"{doc_id}_{idx}",
                "doc_id": doc_id,
                "filename": filename,
                "chunk_index": idx,
                "chunk_text": chunk,
                "embedding": vector
            })

        update_document_status(
            doc_id,
            "completed",
            chunk_count=len(chunks)
        )
    except Exception:
        logging.exception(
            "Document processing failed: %s",
            doc_id
        )

        try:
            update_document_status(
                doc_id,
                "retrying",
                error_message="Document processing failed; retry pending"
            )
        except Exception:
            logging.exception(
                "Unable to update retry status for %s",
                doc_id
            )

        raise

    logging.info(f"Successfully vectorized {len(chunks)} chunks for {filename}")
