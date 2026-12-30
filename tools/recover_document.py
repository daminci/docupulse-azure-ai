import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from azure.core import MatchConditions
from azure.cosmos import CosmosClient
from azure.cosmos.documents import SSLConfiguration
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from azure.storage.blob import BlobServiceClient


ROOT = Path(__file__).resolve().parents[1]
QUEUE_NAME = "doc-processing-queue"


def create_cosmos_client():
    is_emulator = (
        os.getenv("COSMOS_IS_EMULATOR", "false").lower() == "true"
    )

    options = {
        "connection_mode": "Gateway",
        "enable_endpoint_discovery": not is_emulator,
    }

    if is_emulator:
        cert_path = ROOT / "certs" / "cosmos-emulator.pem"

        ssl_config = SSLConfiguration()
        ssl_config.SSLCaCerts = str(cert_path)

        options["ssl_config"] = ssl_config

    return CosmosClient(
        os.environ["COSMOS_ENDPOINT"],
        credential=os.environ["COSMOS_KEY"],
        **options,
    )


def recover_document(doc_id, apply=False):
    cosmos = create_cosmos_client()

    documents = (
        cosmos.get_database_client("docupulse")
        .get_container_client("documents")
    )

    document = documents.read_item(
        item=doc_id,
        partition_key=doc_id,
    )

    print("Document:", doc_id)
    print("Status:", document["status"])
    print("Filename:", document["filename"])

    if document["status"] != "failed":
        raise RuntimeError(
            "Recovery is allowed only for failed documents."
        )

    blob_name = document["blob_name"]

    blob_service = BlobServiceClient.from_connection_string(
        os.environ["AZURE_STORAGE_CONNECTION_STRING"]
    )

    blob = blob_service.get_blob_client(
        container="documents",
        blob=blob_name,
    )

    if not blob.exists():
        raise RuntimeError(
            f"Original Blob not found: {blob_name}"
        )

    print("Original Blob exists.")

    payload = {
        "doc_id": doc_id,
        "blob_name": blob_name,
        "filename": document["filename"],
    }

    if not apply:
        print("DRY RUN: Document is eligible for recovery.")
        print("DRY RUN: No message published.")
        return

    # Mark the document queued before publishing.
    # Keep the worker stopped during this operation.
    document["status"] = "queued"
    document["updated_at"] = (
        datetime.now(timezone.utc).isoformat()
    )
    document.pop("error_message", None)

    documents.replace_item(
        item=doc_id,
        body=document,
        etag=document["_etag"],
        match_condition=MatchConditions.IfNotModified,
    )

    try:
        with ServiceBusClient.from_connection_string(
            os.environ["ServiceBusConnection"]
        ) as client:

            with client.get_queue_sender(
                queue_name=QUEUE_NAME
            ) as sender:

                sender.send_messages(
                    ServiceBusMessage(
                        json.dumps(payload),
                        message_id=f"recovery-{doc_id}",
                    )
                )

    except Exception:
        print(
            "WARNING: Message publishing failed or its "
            "outcome is uncertain."
        )
        print(
            "Inspect Service Bus before attempting recovery again."
        )
        raise

    print("Recovery message published successfully.")
    print("Document status: queued")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "doc_id",
        help="Document identifier to recover",
    )

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Publish a recovery message",
    )

    args = parser.parse_args()

    recover_document(args.doc_id, apply=args.apply)