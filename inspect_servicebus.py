from azure.servicebus.management import ServiceBusAdministrationClient

CONNECTION_STRING = (
    "Endpoint=sb://localhost;"
    "SharedAccessKeyName=RootManageSharedAccessKey;"
    "SharedAccessKey=SAS_KEY_VALUE;"
    "UseDevelopmentEmulator=true;"
)

QUEUE_NAME = "doc-processing-queue"

client = ServiceBusAdministrationClient.from_connection_string(
    CONNECTION_STRING
)

properties = client.get_queue_runtime_properties(QUEUE_NAME)

print("Queue:", QUEUE_NAME)
print("Active messages:", properties.active_message_count)
print("Dead-letter messages:", properties.dead_letter_message_count)
print("Total messages:", properties.total_message_count)