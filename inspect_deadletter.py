from azure.servicebus import (
    ServiceBusClient,
    ServiceBusSubQueue,
)

CONNECTION_STRING = (
    "Endpoint=sb://localhost;"
    "SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;"
    "UseDevelopmentEmulator=true;"
)

QUEUE_NAME = "doc-processing-queue"

with ServiceBusClient.from_connection_string(CONNECTION_STRING) as client:
    with client.get_queue_receiver(
        queue_name=QUEUE_NAME,
        sub_queue=ServiceBusSubQueue.DEAD_LETTER
    ) as receiver:

        messages = receiver.peek_messages(max_message_count=20)

        print(f"Dead-letter messages found: {len(messages)}")

        for message in messages:
            print("Message ID:", message.message_id)
            print("Delivery count:", message.delivery_count)
            print("Reason:", message.dead_letter_reason)
            print("Body:", str(message))
            print("---")