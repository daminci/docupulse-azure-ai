import os
import uuid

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

test_id = "vector-test-" + str(uuid.uuid4())

# Synthetic vectors for testing only
vector_a = [1.0] + [0.0] * 1535
vector_b = [0.0, 1.0] + [0.0] * 1534

for index, vector in enumerate([vector_a, vector_b]):
    container.upsert_item({
        "id": f"{test_id}-{index}",
        "doc_id": test_id,
        "filename": "synthetic-test",
        "chunk_index": index,
        "chunk_text": f"Test vector {index}",
        "embedding": vector,
    })

query_old = """
SELECT TOP 2
    c.id,
    c.chunk_text,
    VectorDistance(c.embedding, @vector) AS distance
FROM c
WHERE c.doc_id = @doc_id
ORDER BY VectorDistance(c.embedding, @vector)
"""

query = """
SELECT
    c.id,
    c.chunk_text,
    VectorDistance(
        c.embedding,
        @vector,
        false,
        {'distanceFunction': 'cosine'}
    ) AS distance
FROM c
WHERE c.doc_id = @doc_id
"""

results = list(
    container.query_items(
        query=query,
        parameters=[
            {"name": "@vector", "value": vector_a},
            {"name": "@doc_id", "value": test_id},
        ],
        enable_cross_partition_query=True,
    )
)

for item in results:
    print(item["chunk_text"], item["distance"])

print("Vector search test completed.")