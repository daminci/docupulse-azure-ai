from azure.servicebus import ServiceBusClient

CONNECTION_STRING = (
    "Endpoint=sb://localhost;"
    "SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;"
    "UseDevelopmentEmulator=true;"
)

QUEUE_NAME = "doc-processing-queue"

with ServiceBusClient.from_connection_string(CONNECTION_STRING) as client:
    with client.get_queue_receiver(queue_name=QUEUE_NAME) as receiver:
        messages = receiver.peek_messages(max_message_count=10)

        for message in messages:
            print("Message ID:", message.message_id)
            print("Body:", str(message))
            print("---")

        print(f"Messages inspected: {len(messages)}")