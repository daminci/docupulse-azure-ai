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
# DocuPulse Azure AI

Event-driven Retrieval-Augmented Generation (RAG) pipeline built on Azure using FastAPI, Azure Functions, Service Bus, and Cosmos DB NoSQL Vector Search.

---

## Architecture Diagram

```text
[Client] 
   │
   ├── POST /upload ──► [API Gateway (Container Apps)] ──► [Azure Blob Storage]
   │                             │
   │                             └──► [Service Bus Queue] ──► [Worker Function (Python v2)]
   │                                                                  │
   │                                                       (Chunk & Embed via Azure OpenAI)
   │                                                                  ▼
   └── POST /ask ─────► [API Gateway (Container Apps)] ◄────► [Cosmos DB (Vector Search)]
```

---

## Design Trade-Offs

| Decision | Chosen Approach | Trade-Off & Rationale |
| :--- | :--- | :--- |
| **Async Ingestion** | Service Bus + Azure Functions | **Pro:** Decouples slow PDF parsing/embedding from HTTP timeouts; handles traffic spikes with built-in retries and dead-letter queues.<br>**Con:** Eventual consistency—documents take a few seconds after `/upload` before appearing in `/ask` results. |
| **Vector Store** | Cosmos DB NoSQL (`quantizedFlat`) | **Pro:** Operational metadata and `float32` vectors live in one serverless database without managing a separate vector cluster.<br>**Con:** `quantizedFlat` trades a tiny fraction of recall accuracy for significantly lower RU consumption and faster query latency at scale. |
| **Compute Split** | Container Apps + Consumption Function | **Pro:** API Gateway stays warm for low-latency `/ask` requests, while the worker scales to zero when no documents are uploaded.<br>**Con:** Cold starts on the Consumption plan can add 2–5 seconds to the first document processed after idle periods. |

---

## KQL Monitoring Examples (Log Analytics / Application Insights)

### 1. Track Document Vectorization Throughput & Failures
Monitor how many documents the worker function processes and catch exceptions during PDF parsing or OpenAI embedding calls:

```kusto
traces
| where cloud_RoleName contains "worker"
| where message has_any ("Processing document", "Successfully vectorized") or severityLevel >= 3
| project timestamp, severityLevel, message, operation_Id
| order by timestamp desc
```

### 2. API Gateway Latency (`/upload` vs `/ask` P95)
Measure 95th-percentile response times for RAG queries versus file uploads:

```kusto
requests
| where cloud_RoleName contains "api"
| where name has_any ("/upload", "/ask")
| summarize 
    RequestCount = count(),
    AvgDurationMs = round(avg(duration), 2),
    P95DurationMs = round(percentile(duration, 95), 2),
    FailureRate = round(100.0 * countif(success == false) / count(), 2)
  by name
```

### 3. End-to-End Distributed Trace by Operation ID
Follow a single document or query across Container Apps, Service Bus, and Azure Functions:

```kusto
union requests, dependencies, traces, exceptions
| where operation_Id == "<paste-operation-id-here>"
| project timestamp, itemType, cloud_RoleName, name, message, duration, success
| order by timestamp asc
```
