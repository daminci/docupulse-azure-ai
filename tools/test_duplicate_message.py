import json
import os
import uuid

from azure.servicebus import ServiceBusClient, ServiceBusMessage

DOC_ID = "8b521811-4456-4d5e-8686-a8bf78097258"

payload = {
    "doc_id": DOC_ID,
    "blob_name": f"{DOC_ID}_docupulse-test.txt",
    "filename": "docupulse-test.txt",
}

connection_string = os.environ["ServiceBusConnection"]

with ServiceBusClient.from_connection_string(connection_string) as client, client.get_queue_sender(
    queue_name="doc-processing-queue"
) as sender:
    sender.send_messages(
        ServiceBusMessage(
            json.dumps(payload),
            message_id=f"duplicate-test-{uuid.uuid4()}",
        )
    )

print("Duplicate processing message published.")
