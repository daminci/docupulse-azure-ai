# DocuPulse Azure AI

Event-driven Retrieval-Augmented Generation (RAG) pipeline built on Azure.

## Architecture
1. **API Gateway (`src/api-gateway`)**: FastAPI service hosted on Azure Container Apps handling `/upload` and `/ask`.
2. **Worker Function (`src/worker-function`)**: Azure Function triggered via Service Bus to chunk and vectorize uploaded documents.
3. **Storage & Vector DB**: Azure Blob Storage + Azure Cosmos DB (NoSQL Vector Search).

## Local Development
```bash
docker compose up --build
```
