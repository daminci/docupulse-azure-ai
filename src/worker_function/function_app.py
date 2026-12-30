import os
import io
import json
import logging
import uuid
import azure.functions as func
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from azure.storage.blob import BlobServiceClient
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
from pypdf import PdfReader
from pathlib import Path
from azure.cosmos import CosmosClient
from azure.cosmos.documents import SSLConfiguration
from opentelemetry import propagate, trace
from azure.cosmos.exceptions import CosmosHttpResponseError

from worker_telemetry import setup_telemetry

setup_telemetry()
tracer = trace.get_tracer("docupulse.worker")

from datetime import datetime, timedelta, timezone
from azure.core import MatchConditions
from azure.cosmos.exceptions import (
    CosmosHttpResponseError,
    CosmosResourceNotFoundError,
)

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

    if document.get("status") == "completed":
        logging.info(
            "Document %s already completed; skipping duplicate.",
            doc_id
        )
        return
    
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

PROCESSING_LEASE_SECONDS = 300

QUEUE_NAME = "doc-processing-queue"
MAX_BUSY_DEFERRALS = 10


def try_claim_document(doc_id: str, owner: str) -> str:
    """
    Atomically claim a document for processing.

    Returns "claimed" if this worker acquired the claim,
    "completed" if the document is already done, or
    "busy" if another worker currently owns it.
    """

    document = documents_container.read_item(
        item=doc_id,
        partition_key=doc_id,
    )

    status = document.get("status")

    if status == "completed":
        logging.info(
            "Document %s already completed. Skipping.",
            doc_id,
        )
        return "completed"

    now = datetime.now(timezone.utc)

    if status == "processing":
        lease_value = document.get("processing_lease_until")

        if lease_value:
            lease_until = datetime.fromisoformat(lease_value)

            if lease_until > now:
                logging.info(
                    "Document %s is already being processed.",
                    doc_id,
                )
                return "busy"

    document["status"] = "processing"
    document["processing_owner"] = owner
    document["processing_started_at"] = now.isoformat()
    document["processing_lease_until"] = (
        now + timedelta(seconds=PROCESSING_LEASE_SECONDS)
    ).isoformat()

    document["processing_attempt"] = (
        document.get("processing_attempt", 0) + 1
    )

    document["updated_at"] = now.isoformat()

    try:
        documents_container.replace_item(
            item=doc_id,
            body=document,
            etag=document["_etag"],
            match_condition=MatchConditions.IfNotModified,
        )

        logging.info(
            "Document %s claimed by %s",
            doc_id,
            owner,
        )

        return "claimed"

    except CosmosHttpResponseError as exc:
        if exc.status_code == 412:
            logging.info(
                "Document %s was claimed concurrently.",
                doc_id,
            )
            return "busy"

        raise


def renew_processing_lease(doc_id: str, owner: str) -> bool:
    """
    Extend the processing lease only if the caller
    still owns the document.
    """

    document = documents_container.read_item(
        item=doc_id,
        partition_key=doc_id,
    )

    if document.get("status") != "processing":
        logging.warning(
            "Cannot renew lease for %s: not processing.",
            doc_id,
        )
        return False

    if document.get("processing_owner") != owner:
        logging.warning(
            "Cannot renew lease for %s: ownership changed.",
            doc_id,
        )
        return False

    now = datetime.now(timezone.utc)

    lease_value = document.get("processing_lease_until")

    if not lease_value:
        logging.warning(
            "Cannot renew lease for %s: no lease found.",
            doc_id,
        )
        return False

    lease_until = datetime.fromisoformat(lease_value)

    if lease_until <= now:
        logging.warning(
            "Cannot renew lease for %s: lease expired.",
            doc_id,
        )
        return False

    document["processing_lease_until"] = (
        now + timedelta(seconds=PROCESSING_LEASE_SECONDS)
    ).isoformat()

    document["updated_at"] = now.isoformat()

    try:
        documents_container.replace_item(
            item=doc_id,
            body=document,
            etag=document["_etag"],
            match_condition=MatchConditions.IfNotModified,
        )

        logging.info(
            "Processing lease renewed for %s by %s.",
            doc_id,
            owner,
        )

        return True

    except CosmosHttpResponseError as exc:
        if exc.status_code == 412:
            logging.warning(
                "Lease renewal conflict for document %s.",
                doc_id,
            )
            return False

        raise

def update_owned_document_status(
    doc_id: str,
    owner: str,
    status: str,
    chunk_count: int | None = None,
    error_message: str | None = None,
) -> bool:
    """
    Update document status only if this worker
    still owns the processing claim.
    """

    document = documents_container.read_item(
        item=doc_id,
        partition_key=doc_id,
    )

    if document.get("processing_owner") != owner:
        logging.warning(
            "Worker %s no longer owns document %s.",
            owner,
            doc_id,
        )
        return False

    if document.get("status") != "processing":
        logging.warning(
            "Document %s is no longer processing.",
            doc_id,
        )
        return False

    document["status"] = status
    document["updated_at"] = datetime.now(timezone.utc).isoformat()

    lease_value = document.get("processing_lease_until")

    if not lease_value:
     return False

    lease_until = datetime.fromisoformat(lease_value)

    if lease_until <= datetime.now(timezone.utc):
        logging.warning(
            "Processing lease expired for %s",
            doc_id
        )
        return False

    if chunk_count is not None:
        document["chunk_count"] = chunk_count

    if error_message is not None:
        document["error_message"] = error_message
    elif status == "completed":
        document.pop("error_message", None)

    if status in ("completed", "retrying", "failed"):
        document.pop("processing_owner", None)
        document.pop("processing_lease_until", None)

    try:
        documents_container.replace_item(
            item=doc_id,
            body=document,
            etag=document["_etag"],
            match_condition=MatchConditions.IfNotModified,
        )

        return True

    except CosmosHttpResponseError as exc:
        if exc.status_code == 412:
            logging.warning(
                "Concurrent status update detected for %s.",
                doc_id,
            )
            return False

        raise


def defer_busy_message(azservicebus: func.ServiceBusMessage, doc_id: str):
    """
    Queue a delayed copy of a message whose document is busy.

    The current owner may have crashed, so the message must not be lost.
    The copy arrives after the current lease would have expired.
    A copy starts with a new delivery count, so the number of copies is
    limited. After that, the error lets Service Bus dead-letter the message.
    """

    properties = dict(azservicebus.application_properties or {})
    deferrals = int(properties.get("busy_deferrals", 0)) + 1

    if deferrals > MAX_BUSY_DEFERRALS:
        raise RuntimeError(
            f"Document {doc_id} is still busy after "
            f"{MAX_BUSY_DEFERRALS} deferrals"
        )

    properties["busy_deferrals"] = deferrals

    with ServiceBusClient.from_connection_string(
        os.environ["ServiceBusConnection"]
    ) as client:
        with client.get_queue_sender(queue_name=QUEUE_NAME) as sender:
            sender.schedule_messages(
                ServiceBusMessage(
                    azservicebus.get_body(),
                    application_properties=properties,
                ),
                datetime.now(timezone.utc)
                + timedelta(seconds=PROCESSING_LEASE_SECONDS),
            )

    logging.info(
        "Document %s is busy; retry %s scheduled.",
        doc_id,
        deferrals,
    )


@app.service_bus_queue_trigger(
    arg_name="azservicebus",
    queue_name=QUEUE_NAME,
    connection="ServiceBusConnection"
)
def vectorize_document(azservicebus: func.ServiceBusMessage):

    msg = json.loads(
        azservicebus.get_body().decode("utf-8")
    )

    doc_id = msg["doc_id"]
    blob_name = msg["blob_name"]
    filename = msg["filename"]

    owner = str(uuid.uuid4())

    claim_result = try_claim_document(doc_id, owner)

    if claim_result == "completed":
        logging.info(
            "Document %s already completed. Skipping.",
            doc_id
        )
        return

    if claim_result == "busy":
        defer_busy_message(azservicebus, doc_id)
        return

    if claim_result != "claimed":
        raise RuntimeError(
            f"Unexpected claim result: {claim_result}"
        )

    try:
        trace_context = propagate.extract(
            azservicebus.application_properties or {}
        )

        with tracer.start_as_current_span(
            "process document",
            context=trace_context,
            kind=trace.SpanKind.CONSUMER,
            attributes={"docupulse.doc_id": doc_id}
        ):
            process_document(
                doc_id,
                blob_name,
                filename,
                owner
            )

    except Exception:
        logging.exception(
            "Document processing failed: %s",
            doc_id
        )
        raise

def process_document(
    doc_id: str,
    blob_name: str,
    filename: str,
    owner: str
):
    try:
        if (
            os.getenv("DOCUPULSE_AI_MODE") == "mock"
            and os.getenv("DOCUPULSE_TEST_FAILURE") == "true"
        ):
            raise RuntimeError(
                "Intentional DocuPulse test failure"
            )

        logging.info(
            "Processing document %s, owner %s",
            doc_id,
            owner
        )

        # 1. Download document
        blob_client = blob_service.get_blob_client(
            container="documents",
            blob=blob_name
        )

        raw_bytes = blob_client.download_blob().readall()

        # 2. Extract text
        if filename.lower().endswith(".pdf"):
            reader = PdfReader(io.BytesIO(raw_bytes))

            full_text = "\n".join(
                page.extract_text() or ""
                for page in reader.pages
            )
        else:
            full_text = raw_bytes.decode(
                "utf-8",
                errors="ignore"
            )

        # 3. Split into chunks
        chunks = chunk_text(full_text)

        trace.get_current_span().set_attribute(
            "docupulse.chunk_count",
            len(chunks)
        )

        # 4. Generate embeddings and save vectors
        for idx, chunk in enumerate(chunks):

            # Renew the claim before each chunk.
            if not renew_processing_lease(doc_id, owner):
                raise RuntimeError(
                    f"Processing lease lost for {doc_id}"
                )

            with tracer.start_as_current_span(
                "generate embedding"
            ):
                vector = generate_embedding(chunk)

            # Recheck ownership after embedding generation.
            if not renew_processing_lease(doc_id, owner):
                raise RuntimeError(
                    f"Processing lease lost before vector write: {doc_id}"
                )

            container.upsert_item({
                "id": f"{doc_id}_{idx}",
                "doc_id": doc_id,
                "filename": filename,
                "chunk_index": idx,
                "chunk_text": chunk,
                "embedding": vector
            })

        # 5. Mark completed only if ownership is retained
        if not update_owned_document_status(
            doc_id,
            owner,
            "completed",
            chunk_count=len(chunks)
        ):
            raise RuntimeError(
                f"Unable to complete document {doc_id}: ownership lost"
            )

        logging.info(
            "Successfully vectorized %s chunks for %s",
            len(chunks),
            filename
        )

    except Exception:
        logging.exception(
            "Document processing failed: %s",
            doc_id
        )

        try:
            updated = update_owned_document_status(
                doc_id,
                owner,
                "retrying",
                error_message=(
                    "Document processing failed; retry pending"
                )
            )

            if not updated:
                logging.warning(
                    "Retry status not updated: ownership lost for %s",
                    doc_id
                )

        except Exception:
            logging.exception(
                "Unable to update retry status for %s",
                doc_id
            )

        raise