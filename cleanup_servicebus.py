from azure.servicebus import ServiceBusClient, ServiceBusReceiveMode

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
        receive_mode=ServiceBusReceiveMode.PEEK_LOCK,
        max_wait_time=5
    ) as receiver:

        messages = receiver.receive_messages(
            max_message_count=10,
            max_wait_time=5
        )

        for message in messages:
            body = str(message)

            if body == "Hello from DocuPulse Docker!":
                receiver.complete_message(message)
                print("Removed test message:", body)
            else:
                receiver.abandon_message(message)
                print("Preserved document message:", message.message_id)

print("Service Bus cleanup completed.")