import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from azure.servicebus import ServiceBusClient, ServiceBusSubQueue
from azure.cosmos import CosmosClient
from azure.cosmos.documents import SSLConfiguration
from azure.cosmos.exceptions import CosmosResourceNotFoundError
from azure.core import MatchConditions


QUEUE_NAME = "doc-processing-queue"
REPO_ROOT = Path(__file__).resolve().parents[1]


def create_cosmos_client():
    is_emulator = (
        os.getenv("COSMOS_IS_EMULATOR", "false").lower() == "true"
    )

    options = {
        "connection_mode": "Gateway",
        "enable_endpoint_discovery": not is_emulator,
    }

    if is_emulator:
        cert_path = REPO_ROOT / "certs" / "cosmos-emulator.pem"

        if not cert_path.is_file():
            raise FileNotFoundError(
                f"Cosmos certificate not found: {cert_path}"
            )

        ssl_config = SSLConfiguration()
        ssl_config.SSLCaCerts = str(cert_path)

        options["ssl_config"] = ssl_config

    return CosmosClient(
        os.environ["COSMOS_ENDPOINT"],
        credential=os.environ["COSMOS_KEY"],
        **options,
    )


def synchronise_deadletters(apply_changes=False):
    cosmos = create_cosmos_client()

    documents = (
        cosmos.get_database_client("docupulse")
        .get_container_client("documents")
    )

    connection_string = os.environ["ServiceBusConnection"]

    inspected = 0
    updated = 0

    with ServiceBusClient.from_connection_string(
        connection_string
    ) as servicebus:

        with servicebus.get_queue_receiver(
            queue_name=QUEUE_NAME,
            sub_queue=ServiceBusSubQueue.DEAD_LETTER,
        ) as receiver:

            messages = receiver.peek_messages(
                max_message_count=100
            )

            for message in messages:
                inspected += 1

                try:
                    payload = json.loads(str(message))
                    doc_id = payload["doc_id"]

                except (ValueError, KeyError, TypeError):
                    print("Skipping invalid message:", message.message_id)
                    continue

                reason = message.dead_letter_reason or "Unknown"

                print()
                print("Document:", doc_id)
                print("Message:", message.message_id)
                print("Reason:", reason)
                print("Delivery count:", message.delivery_count)

                try:
                    document = documents.read_item(
                        item=doc_id,
                        partition_key=doc_id,
                    )

                except CosmosResourceNotFoundError:
                    print("Metadata record not found. Skipping.")
                    continue

                current_status = document.get("status")

                print("Current status:", current_status)

                if current_status in ("completed", "failed"):
                    print("No update required.")
                    continue

                if current_status not in ("queued", "processing", "retrying"):
                    print("Unexpected status. Skipping.")
                    continue

                if not apply_changes:
                    print("DRY RUN: Would change status to failed.")
                    continue

                document["status"] = "failed"
                document["error_message"] = (
                    f"Service Bus dead-lettered message: {reason}"
                )
                document["updated_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )

                documents.replace_item(
                    item=doc_id,
                    body=document,
                    etag=document["_etag"],
                    match_condition=MatchConditions.IfNotModified,
        )

                updated += 1
                print("Status updated to failed.")

    print()
    print("Messages inspected:", inspected)
    print("Documents updated:", updated)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--apply",
        action="store_true",
        help="Apply Cosmos DB status updates",
    )

    args = parser.parse_args()

    synchronise_deadletters(apply_changes=args.apply)