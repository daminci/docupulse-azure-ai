$ErrorActionPreference = "Stop"

# 1. Create Directory Structure
$dirs = @(
    "docupulse-azure-ai\.github\workflows",
    "docupulse-azure-ai\infra",
    "docupulse-azure-ai\src\api-gateway",
    "docupulse-azure-ai\src\worker-function",
    "docupulse-azure-ai\tests"
)

foreach ($dir in $dirs) {
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
}

function Write-ProjectFile {
    param([string]$Path, [string]$Content)
    Set-Content -Path $Path -Value $Content.TrimStart() -Encoding UTF8
    Write-Host "Created: $Path" -ForegroundColor Green
}

# 2. GitHub Actions Workflow
Write-ProjectFile "docupulse-azure-ai\.github\workflows\deploy.yml" @'
name: Build and Deploy DocuPulse

on:
  push:
    branches: [ main ]

env:
  ACR_NAME: docupulseacr
  RESOURCE_GROUP: docupulse-rg
  CONTAINER_APP_NAME: docupulse-api
  FUNCTION_APP_NAME: docupulse-worker

jobs:
  build-and-deploy:
    runs-on: ubuntu-latest
    steps:
      - name: Checkout code
        uses: actions/checkout@v4

      - name: Azure Login
        uses: azure/login@v2
        with:
          creds: ${{ secrets.AZURE_CREDENTIALS }}

      - name: Build & Push API Gateway Docker Image
        run: |
          az acr login --name ${{ env.ACR_NAME }}
          docker build -t ${{ env.ACR_NAME }}.azurecr.io/api-gateway:${{ github.sha }} ./src/api-gateway
          docker push ${{ env.ACR_NAME }}.azurecr.io/api-gateway:${{ github.sha }}

      - name: Deploy to Azure Container Apps
        run: |
          az containerapp update \
            --name ${{ env.CONTAINER_APP_NAME }} \
            --resource-group ${{ env.RESOURCE_GROUP }} \
            --image ${{ env.ACR_NAME }}.azurecr.io/api-gateway:${{ github.sha }}

      - name: Set up Python for Worker Function
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install Function Dependencies
        run: |
          pip install --target="./src/worker-function/.python_packages/lib/site-packages" -r ./src/worker-function/requirements.txt

      - name: Deploy Azure Function
        uses: Azure/functions-action@v1
        with:
          app-name: ${{ env.FUNCTION_APP_NAME }}
          package: ./src/worker-function
'@

# 3. Infrastructure (Bicep)
Write-ProjectFile "docupulse-azure-ai\infra\main.bicep" @'
@description('Azure region for all resources')
param location string = resourceGroup().location

@description('Base name prefix for resources')
param projectName string = 'docupulse'

var suffix = uniqueString(resourceGroup().id)

resource storageAccount 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: '${projectName}sa${suffix}'
  location: location
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storageAccount
  name: 'default'
}

resource documentsContainer 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: 'documents'
}

resource serviceBus 'Microsoft.ServiceBus/namespaces@2022-10-01-preview' = {
  name: '${projectName}-sb-${suffix}'
  location: location
  sku: { name: 'Standard' }
}

resource serviceBusQueue 'Microsoft.ServiceBus/namespaces/queues@2022-10-01-preview' = {
  parent: serviceBus
  name: 'doc-processing-queue'
}

resource cosmosAccount 'Microsoft.DocumentDB/databaseAccounts@2024-05-15' = {
  name: '${projectName}-cosmos-${suffix}'
  location: location
  kind: 'GlobalDocumentDB'
  properties: {
    databaseAccountOfferType: 'Standard'
    locations: [
      {
        locationName: location
        failoverPriority: 0
      }
    ]
    capabilities: [
      { name: 'EnableServerless' }
      { name: 'EnableNoSQLVectorSearch' }
    ]
  }
}

resource cosmosDb 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases@2024-05-15' = {
  parent: cosmosAccount
  name: 'docupulse'
  properties: {
    resource: { id: 'docupulse' }
  }
}

resource cosmosContainer 'Microsoft.DocumentDB/databaseAccounts/sqlDatabases/containers@2024-05-15' = {
  parent: cosmosDb
  name: 'vectors'
  properties: {
    resource: {
      id: 'vectors'
      partitionKey: {
        paths: [ '/doc_id' ]
        kind: 'Hash'
      }
      vectorEmbeddingPolicy: {
        vectorEmbeddings: [
          {
            path: '/embedding'
            dataType: 'float32'
            distanceFunction: 'cosine'
            dimensions: 1536
          }
        ]
      }
      indexingPolicy: {
        indexingMode: 'consistent'
        includedPaths: [ { path: '/*' } ]
        excludedPaths: [ { path: '/embedding/*' } ]
        vectorIndexes: [
          {
            path: '/embedding'
            type: 'quantizedFlat'
          }
        ]
      }
    }
  }
}
'@

Write-ProjectFile "docupulse-azure-ai\infra\parameters.json" @'
{
  "$schema": "https://azure.com",
  "contentVersion": "1.0.0.0",
  "parameters": {
    "projectName": {
      "value": "docupulse"
    }
  }
}
'@

# 4. API Gateway
Write-ProjectFile "docupulse-azure-ai\src\api-gateway\requirements.txt" @'
fastapi>=0.115.0
uvicorn[standard]>=0.32.0
python-multipart>=0.0.17
azure-storage-blob>=12.24.0
azure-servicebus>=7.13.0
azure-cosmos>=4.9.0
openai>=1.55.0
pytest>=8.3.0
httpx>=0.28.0
'@

Write-ProjectFile "docupulse-azure-ai\src\api-gateway\Dockerfile" @'
FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8000

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
'@

Write-ProjectFile "docupulse-azure-ai\src\api-gateway\main.py" @'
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

BLOB_CONN_STR = os.getenv("AZURE_STORAGE_CONNECTION_STRING", "UseDevelopmentStorage=true")
SB_CONN_STR = os.getenv("SERVICE_BUS_CONNECTION_STRING", "Endpoint=sb://localhost/;SharedAccessKeyName=Root;SharedAccessKey=key")
COSMOS_ENDPOINT = os.getenv("COSMOS_ENDPOINT", "https://localhost:8081")
COSMOS_KEY = os.getenv("COSMOS_KEY", "dummy-key")

aoai_client = AzureOpenAI(
    api_key=os.getenv("AZURE_OPENAI_KEY", "dummy-key"),
    api_version="2024-06-01",
    azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "https://azure.com")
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
    
    blob_client = blob_service.get_blob_client(container="documents", blob=blob_name)
    file_bytes = await file.read()
    blob_client.upload_blob(file_bytes, overwrite=True)

    payload = json.dumps({"doc_id": doc_id, "blob_name": blob_name, "filename": file.filename})
    with sb_client.get_queue_sender(queue_name="doc-processing-queue") as sender:
        sender.send_messages(ServiceBusMessage(payload))

    return {"doc_id": doc_id, "blob_name": blob_name, "status": "queued"}

@app.post("/ask")
async def ask_question(payload: AskRequest):
    emb_resp = aoai_client.embeddings.create(
        input=payload.question,
        model=os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
    )
    query_vector = emb_resp.data[0].embedding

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
'@

# 5. Worker Function
Write-ProjectFile "docupulse-azure-ai\src\worker-function\requirements.txt" @'
azure-functions>=1.21.0
azure-storage-blob>=12.24.0
azure-cosmos>=4.9.0
openai>=1.55.0
pypdf>=5.1.0
'@

Write-ProjectFile "docupulse-azure-ai\src\worker-function\host.json" @'
{
  "version": "2.0",
  "logging": {
    "applicationInsights": {
      "samplingSettings": {
        "isEnabled": true,
        "excludedTypes": "Request"
      }
    }
  },
  "extensionBundle": {
    "id": "Microsoft.Azure.Functions.ExtensionBundle",
    "version": "[4.*, 5.0.0)"
  }
}
'@

Write-ProjectFile "docupulse-azure-ai\src\worker-function\local.settings.json" @'
{
  "IsEncrypted": false,
  "Values": {
    "AzureWebJobsStorage": "UseDevelopmentStorage=true",
    "FUNCTIONS_WORKER_RUNTIME": "python",
    "AZURE_STORAGE_CONNECTION_STRING": "UseDevelopmentStorage=true",
    "ServiceBusConnection": "Endpoint=sb://<your-namespace>.servicebus.windows.net/;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey=<your-key>",
"COSMOS_ENDPOINT": "https://localhost:8081",
"COSMOS_KEY": "C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw==",
"AZURE_OPENAI_ENDPOINT": "",
"AZURE_OPENAI_KEY": "",
"AZURE_OPENAI_EMBEDDING_DEPLOYMENT": "text-embedding-3-small"
}
}
'@
Write-ProjectFile "docupulse-azure-ai\src\worker-function\function_app.py" @'
import os
import io
import json
import logging
import azure.functions as func
from azure.storage.blob import BlobServiceClient
from azure.cosmos import CosmosClient
from openai import AzureOpenAI
from pypdf import PdfReader
app = func.FunctionApp()
blob_service = BlobServiceClient.from_connection_string(os.getenv("AZURE_STORAGE_CONNECTION_STRING", "UseDevelopmentStorage=true"))
cosmos_client = CosmosClient(os.getenv("COSMOS_ENDPOINT", "https://localhost:8081"), credential=os.getenv("COSMOS_KEY", "dummy-key"))
container = cosmos_client.get_database_client("docupulse").get_container_client("vectors")
aoai_client = AzureOpenAI(
api_key=os.getenv("AZURE_OPENAI_KEY", "dummy-key"),
api_version="2024-06-01",
azure_endpoint=os.getenv("AZURE_OPENAI_ENDPOINT", "azure.com")
)
def chunk_text(text: str, chunk_size: int = 1000, overlap: int = 150) -> list[str]:
chunks = []
start = 0
while start < len(text):
chunks.append(text[start:start + chunk_size])
start += chunk_size - overlap
return chunks
@app.service_bus_queue_trigger(
arg_name="azservicebus",
queue_name="doc-processing-queue",
connection="ServiceBusConnection"
)
def vectorize_document(azservicebus: func.ServiceBusMessage):
msg = json.loads(azservicebus.get_body().decode("utf-8"))
blob_name = msg["blob_name"]
filename = msg["filename"]
doc_id = msg["doc_id"]
logging.info(f"Processing document: {blob_name}")
blob_client = blob_service.get_blob_client(container="documents", blob=blob_name)
raw_bytes = blob_client.download_blob().readall()
if filename.lower().endswith(".pdf"):
reader = PdfReader(io.BytesIO(raw_bytes))
full_text = "\n".join(page.extract_text() or "" for page in reader.pages)
else:
full_text = raw_bytes.decode("utf-8", errors="ignore")
chunks = chunk_text(full_text)
for idx, chunk in enumerate(chunks):
emb_resp = aoai_client.embeddings.create(
input=chunk,
model=os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small")
)
vector = emb_resp.data[0].embedding
container.upsert_item({
"id": f"{doc_id}_{idx}",
"doc_id": doc_id,
"filename": filename,
"chunk_index": idx,
"text": chunk,
"embedding": vector
})
logging.info(f"Successfully vectorized {len(chunks)} chunks for {filename}")
'@

6. Unit Tests (using importlib to support hyphenated directory names)

Write-ProjectFile "docupulse-azure-ai\tests\test_pipeline.py" @'
import importlib.util
import json
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient
ROOT = Path(file).resolve().parents[1]
def load_module(name: str, rel_path: str):
spec = importlib.util.spec_from_file_location(name, ROOT / rel_path)
mod = importlib.util.module_from_spec(spec)
sys.modules[name] = mod
spec.loader.exec_module(mod)
return mod
with patch("azure.storage.blob.BlobServiceClient.from_connection_string"), 
patch("azure.servicebus.ServiceBusClient.from_connection_string"), 
patch("azure.cosmos.CosmosClient"), 
patch("openai.AzureOpenAI"):
api_mod = load_module("api_main", "src/api-gateway/main.py")
worker_mod = load_module("worker_app", "src/worker-function/function_app.py")
client = TestClient(api_mod.app)
def test_upload_endpoint():
with patch.object(api_mod, "blob_service") as mock_blob, 
patch.object(api_mod, "sb_client") as mock_sb:
mock_sender = MagicMock()
mock_sb.get_queue_sender.return_value.enter.return_value = mock_sender
res = client.post("/upload", files={"file": ("doc.txt", b"Hello RAG", "text/plain")})
assert res.status_code == 200
assert res.json()["status"] == "queued"
def test_chunk_text_overlap():
chunks = worker_mod.chunk_text("X" * 2500, chunk_size=1000, overlap=200)
assert len(chunks) == 4
assert len(chunks[0]) == 1000
'@

7. Root Config & Docs

Write-ProjectFile "docupulse-azure-ai\docker-compose.yml" @'
services:
azurite:
image: microsoft.com
container_name: docupulse-azurite
ports:
- "10000:10000"
- "10001:10001"
- "10002:10002"
volumes:
- azurite_data:/data
cosmosdb:
image: microsoft.com
container_name: docupulse-cosmos
tty: true
mem_limit: 3g
ports:
- "8081:8081"
- "10250-10255:10250-10255"
environment:
- AZURE_COSMOS_EMULATOR_PARTITION_COUNT=5
- AZURE_COSMOS_EMULATOR_ENABLE_DATA_PERSISTENCE=true
api-gateway:
build: ./src/api-gateway
container_name: docupulse-api
ports:
- "8000:8000"
environment:
- AZURE_STORAGE_CONNECTION_STRING=UseDevelopmentStorage=true
- COSMOS_ENDPOINT=https://cosmosdb:8081
depends_on:
- azurite
- cosmosdb
volumes:
azurite_data:
'@
Write-ProjectFile "docupulse-azure-ai.env.example" @'
AZURE_STORAGE_CONNECTION_STRING="UseDevelopmentStorage=true"
SERVICE_BUS_CONNECTION_STRING="Endpoint=sb://.servicebus.windows.net/;SharedAccessKeyName=RootManageSharedAccessKey;SharedAccessKey="
COSMOS_ENDPOINT="https://localhost:8081"
COSMOS_KEY="C2y6yDjf5/R+ob0N8A7Cgv30VRDJIWEHLM+4QDU5DE2nQ9nDuVTqobD4b8mGGyPMbIZnqyMsEcaGQy67XIw/Jw=="
AZURE_OPENAI_ENDPOINT=""
AZURE_OPENAI_KEY=""
AZURE_OPENAI_EMBEDDING_DEPLOYMENT="text-embedding-3-small"
AZURE_OPENAI_CHAT_DEPLOYMENT="gpt-4o-mini"
'@
Write-ProjectFile "docupulse-azure-ai.gitignore" @'
.env
.env.*
!.env.example
local.settings.json
pycache/
*.py[cod]
.venv/
venv/
.pytest_cache/
.python_packages/
blobstorage/
queuestorage/
azurite/
.vscode/
.idea/
'@
Write-ProjectFile "docupulse-azure-ai\README.md" @'

DocuPulse Azure AI

Event-driven Retrieval-Augmented Generation (RAG) pipeline built on Azure using FastAPI, Azure Functions, Service Bus, and Cosmos DB NoSQL Vector Search.

Local Quickstart

1. Run local stack: docker compose up --build
2. Run unit tests: pytest
'@
Write-Host "`nAll files and directories created successfully!" -ForegroundColor Cyan