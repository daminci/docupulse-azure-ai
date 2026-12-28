import os
from azure.cosmos import CosmosClient

client = CosmosClient(
    os.environ["COSMOS_ENDPOINT"],
    credential=os.environ["COSMOS_KEY"],
    connection_mode="Gateway",
    enable_endpoint_discovery=False,
)

container = (
    client.get_database_client("docupulse")
    .get_container_client("vectors")
)

query = """
SELECT c.id, c.doc_id
FROM c
WHERE STARTSWITH(c.doc_id, 'vector-test-')
"""

items = list(container.query_items(
    query=query,
    enable_cross_partition_query=True
))

print(f"Found {len(items)} synthetic test records.")

for item in items:
    container.delete_item(
        item=item["id"],
        partition_key=item["doc_id"]
    )

print(f"Deleted {len(items)} synthetic test records.")