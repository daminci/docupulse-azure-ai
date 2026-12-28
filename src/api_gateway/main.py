import os
import json
import uuid
from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
from azure.storage.blob import BlobServiceClient
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
from datetime import datetime, timezone
from azure.cosmos.exceptions import CosmosResourceNotFoundError

app = FastAPI(title="DocuPulse API Gateway")

# Environment Configuration, sunt citite din .env.example
BLOB_CONN_STR = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
SB_CONN_STR = os.getenv("SERVICE_BUS_CONNECTION_STRING")
COSMOS_ENDPOINT = os.getenv("COSMOS_ENDPOINT")
COSMOS_KEY = os.getenv("COSMOS_KEY")
EMBED_DEPLOYMENT = os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT", "text-embedding-3-small")
CHAT_DEPLOYMENT = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4o")

aoai_client = AzureOpenAI(
    api_key=os.getenv("AZURE_OPENAI_KEY"),
    api_version="2024-06-01",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
)

blob_service = BlobServiceClient.from_connection_string(BLOB_CONN_STR)
sb_client = ServiceBusClient.from_connection_string(SB_CONN_STR)

COSMOS_IS_EMULATOR = os.getenv(
    "COSMOS_IS_EMULATOR", "false"
).lower() == "true"

cosmos_client = CosmosClient(
    COSMOS_ENDPOINT,
    credential=COSMOS_KEY,
    connection_mode="Gateway",
    enable_endpoint_discovery=not COSMOS_IS_EMULATOR
)

container = cosmos_client.get_database_client("docupulse").get_container_client("vectors")
documents_container = (
    cosmos_client
    .get_database_client("docupulse")
    .get_container_client("documents")
)

class AskRequest(BaseModel):
    question: str
    top_k: int = 3


@app.post("/upload")
async def upload_document(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(status_code=400, detail="No file provided")

    doc_id = str(uuid.uuid4())
    blob_name = f"{doc_id}_{file.filename}"

    # 1. Upload file to Blob Storage
    blob_client = blob_service.get_blob_client(container="documents", blob=blob_name)
    file_bytes = await file.read()
    blob_client.upload_blob(file_bytes, overwrite=True)

    documents_container.create_item({
    "id": doc_id,
    "doc_id": doc_id,
    "filename": file.filename,
    "blob_name": blob_name,
    "status": "queued",
    "chunk_count": 0,
    "created_at": datetime.now(timezone.utc).isoformat()
})

    # 2. Publish message to Service Bus Queue
    payload = json.dumps({"doc_id": doc_id, "blob_name": blob_name, "filename": file.filename})
    with sb_client.get_queue_sender(queue_name="doc-processing-queue") as sender:
        sender.send_messages(ServiceBusMessage(payload))

    return {"doc_id": doc_id, "blob_name": blob_name, "status": "queued"}


@app.post("/ask")
async def ask_question(payload: AskRequest):
    if not payload.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")

    # 1. Generate vector embedding for the user's question
    embed_resp = aoai_client.embeddings.create(
        input=payload.question,
        model=EMBED_DEPLOYMENT
    )
    query_vector = embed_resp.data[0].embedding

    # 2. Perform vector similarity search in Azure Cosmos DB
    query = (
        "SELECT TOP @top_k c.doc_id, c.filename, c.chunk_text, "
        "VectorDistance(c.embedding, @embedding) AS similarity_score "
        "FROM c ORDER BY VectorDistance(c.embedding, @embedding)"
    )
    parameters = [
        {"name": "@top_k", "value": payload.top_k},
        {"name": "@embedding", "value": query_vector}
    ]
    results = list(container.query_items(
        query=query,
        parameters=parameters,
        enable_cross_partition_query=True
    ))

    if not results:
        return {"answer": "No relevant documents found to answer your question.", "sources": []}

    # 3. Build context and generate grounded answer with Azure OpenAI
    context_blocks = [f"[{r['filename']}]: {r['chunk_text']}" for r in results]
    context_text = "\n\n".join(context_blocks)

    chat_resp = aoai_client.chat.completions.create(
        model=CHAT_DEPLOYMENT,
        temperature=0.2,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are a helpful assistant. Answer the user's question using ONLY "
                    "the provided document excerpts. If the answer is not in the context, "
                    "say you do not have enough information."
                )
            },
            {
                "role": "user",
                "content": f"Context:\n{context_text}\n\nQuestion: {payload.question}"
            }
        ]
    )

    return {
        "answer": chat_resp.choices[0].message.content,
        "sources": [
            {"doc_id": r["doc_id"], "filename": r["filename"], "score": r["similarity_score"]}
            for r in results
        ]
    }

@app.get("/documents/{doc_id}")
def get_document_status(doc_id: str):
    try:
        document = documents_container.read_item(
            item=doc_id,
            partition_key=doc_id
        )

        return {
            "doc_id": document["doc_id"],
            "filename": document["filename"],
            "status": document["status"],
            "chunk_count": document.get("chunk_count", 0),
            "created_at": document.get("created_at")
        }

    except CosmosResourceNotFoundError:
        raise HTTPException(
            status_code=404,
            detail="Document not found"
        )
