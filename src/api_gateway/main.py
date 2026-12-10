import os
import json
import uuid
from fastapi import FastAPI, UploadFile, File, HTTPException
from pydantic import BaseModel
from azure.storage.blob import BlobServiceClient
from azure.servicebus import ServiceBusClient, ServiceBusMessage
from azure.cosmos import CosmosClient
from openai import AzureOpenAI

app = FastAPI(title="DocuPulse API Gateway")

# Environment Configuration
BLOB_CONN_STR = os.getenv("AZURE_STORAGE_CONNECTION_STRING")
SB_CONN_STR = os.getenv("SERVICE_BUS_CONNECTION_STRING")
COSMOS_ENDPOINT = os.getenv("COSMOS_ENDPOINT")
COSMOS_KEY = os.getenv("COSMOS_KEY")

aoai_client = AzureOpenAI(
    api_key=os.getenv("AZURE_OPENAI_KEY"),
    api_version="2024-06-01",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT")
)

blob_service = BlobServiceClient.from_connection_string(BLOB_CONN_STR)
sb_client = ServiceBusClient.from_connection_string(SB_CONN_STR)
cosmos_client = CosmosClient(COSMOS_ENDPOINT, credential=COSMOS_KEY)
container = cosmos_client.get_database_client("docupulse").get_container_client("vectors")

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

    # 2. Publish message to Service Bus Queue
    payload = json.dumps({"doc_id": doc_id, "blob_name": blob_name, "filename": file.filename})
    with sb_client.get_queue_sender(queue_name="doc-processing-queue") as sender:
        sender.send_messages(ServiceBusMessage(payload))

    return {"doc_id": doc_id, "blob_name": blob_name, "status": "queued"}

@app.post("/ask")
async def ask_question(payload: AskRequest):
    # 1. Embed the user's question
    emb_resp = aoai_client.embeddings.create(
        input=payload.question,
        model=os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
    )
    query_vector = emb_resp.data[0].embedding

    # 2. Vector similarity search in Cosmos DB NoSQL
    query = """
    SELECT TOP @top_k c.text, c.filename, VectorDistance(c.embedding, @embedding) AS similarity
    FROM c
    ORDER BY VectorDistance(c.embedding, @embedding)
    """
    results = list(container.query_items(
        query=query,
        parameters=[
            {"name": "@top_k", "value": payload.top_k},
            {"name": "@embedding", "value": query_vector}
        ],
        enable_cross_partition_query=True
    ))

    context = "\n\n".join([f"[{r['filename']}]: {r['text']}" for r in results])

    # 3. Generate RAG answer using Chat Completion
    chat_resp = aoai_client.chat.completions.create(
        model=os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-4o-mini"),
        messages=[
            {"role": "system", "content": "Answer strictly using the provided context."},
            {"role": "user", "content": f"Context:\n{context}\n\nQuestion: {payload.question}"}
        ]
    )

    return {
        "answer": chat_resp.choices[0].message.content,
        "sources": [r["filename"] for r in results]
    }
