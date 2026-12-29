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

---

## Secrets: Azure Key Vault

Locally, nothing changes: secrets come from `.env` and `local.settings.json`. In Azure, both apps share one managed identity with the **Key Vault Secrets User** role, and use the vault in two different ways:

| | API Gateway | Worker Function |
| :--- | :--- | :--- |
| **How** | Key Vault SDK (`src/api_gateway/secret_settings.py`) | Key Vault references in the app settings (`infra/main.bicep`) |
| **Turned on by** | `KEY_VAULT_URL` | `@Microsoft.KeyVault(SecretUri=...)` as the setting's value |
| **New secret version is used** | When the app restarts | Within 24 hours, or after any app settings change |

`COSMOS_KEY` is stored in the vault as `cosmos-key`, because secret names cannot contain underscores.

### Rotating the Cosmos DB key without downtime

1. Store the **secondary** key as a new version of `cosmos-key`.
2. Restart both apps, so that they use it.
3. Regenerate the **primary** key. Nothing is using it any more.

```bash
az keyvault secret set --vault-name <vault> --name cosmos-key --value <secondary-key>
az containerapp revision restart -g docupulse-rg -n docupulse-api --revision <revision>
az functionapp config appsettings set -g docupulse-rg -n <worker> --settings SECRETS_REFRESHED=$(date +%s)
az cosmosdb keys regenerate -g docupulse-rg -n <cosmos-account> --key-kind primary
```

---

## Tracing: OpenTelemetry

One upload produces one trace across both services. The API adds the W3C `traceparent` to the Service Bus message, and the worker continues from it:

```text
POST /upload                  docupulse-api
  └── process document        docupulse-worker
        └── generate embedding
```

| Setting | Traces go to |
| :--- | :--- |
| `APPLICATIONINSIGHTS_CONNECTION_STRING` | Application Insights, where the KQL queries above work |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | A local viewer such as Jaeger |
| neither | Nowhere, tracing is off |

### Viewing traces locally

```bash
docker run --rm -d --name docupulse-jaeger -p 127.0.0.1:16686:16686 -p 127.0.0.1:4318:4318 jaegertracing/jaeger:latest
```

Set `OTEL_EXPORTER_OTLP_ENDPOINT` to `http://localhost:4318` in `local.settings.json`, and to `http://host.docker.internal:4318` in `.env.docker`. Upload a document, then open http://localhost:16686.

---

## Deploying to Azure

> **This costs money.** The container registry is billed while it exists, and the other services as you use them. Delete everything when you finish practising: `az group delete -n docupulse-rg`

You need an Azure OpenAI resource with `text-embedding-3-small` and `gpt-4o` deployments. It is not created here.

### 1. Create the resources

Replace the location and endpoint. The CLI asks for the Azure OpenAI key, so it stays out of your command history.

```bash
az group create -n docupulse-rg -l westeurope
az deployment group create -g docupulse-rg --template-file infra/main.bicep --parameters infra/parameters.json --parameters openAiEndpoint=https://<resource>.openai.azure.com/
```

### 2. Let GitHub deploy

GitHub signs in with OpenID Connect, so no Azure password is stored. `infra/github-credential.json` allows only the `main` branch of this repository.

```bash
az ad app create --display-name docupulse-github --query appId -o tsv
az ad sp create --id <app-id>
az ad app federated-credential create --id <app-id> --parameters infra/github-credential.json
az role assignment create --assignee <app-id> --role Contributor --scope /subscriptions/<subscription-id>/resourceGroups/docupulse-rg

gh variable set AZURE_TENANT_ID --body <tenant-id>
gh variable set AZURE_SUBSCRIPTION_ID --body <subscription-id>
gh variable set AZURE_CLIENT_ID --body <app-id>
```

`az account show` prints the subscription and tenant IDs. Until `AZURE_CLIENT_ID` is set, the pipeline only runs the tests.

### 3. Deploy the code

```bash
gh workflow run deploy.yml
```

If you deploy `main.bicep` again later, run the pipeline afterwards. The template resets the API to the sample page and the worker's settings to its own list.
