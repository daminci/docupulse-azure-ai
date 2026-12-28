from azure.servicebus import ServiceBusClient, ServiceBusMessage

CONNECTION_STRING = (
    "Endpoint=sb://localhost;"
    "SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;"
    "UseDevelopmentEmulator=true;"
)

QUEUE_NAME = "doc-processing-queue"

# Connect to local emulator
with ServiceBusClient.from_connection_string(CONNECTION_STRING) as client:

    # Send message
    with client.get_queue_sender(queue_name=QUEUE_NAME) as sender:
        sender.send_messages(
            ServiceBusMessage("Hello from DocuPulse!")
        )

    print("Message sent successfully.")

    # Receive message
    with client.get_queue_receiver(
        queue_name=QUEUE_NAME,
        max_wait_time=10
    ) as receiver:

        messages = receiver.receive_messages(
            max_message_count=1,
            max_wait_time=10
        )

        for message in messages:
            print("Received:", str(message))
            receiver.complete_message(message)

print("Service Bus test completed.")
