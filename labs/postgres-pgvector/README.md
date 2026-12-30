# Lab: vector search with PostgreSQL and pgvector

DocuPulse searches by meaning in Cosmos DB. Here you build the same search in PostgreSQL, and **you write the SQL**. There are five short exercises. One or two a day is fine.

To keep the numbers readable, each embedding has 3 numbers instead of 1,536. They say how much a text is about **animals, money and computers**:

| Text | Animals | Money | Computers |
| :--- | :--- | :--- | :--- |
| How to feed a kitten | 0.9 | 0.1 | 0.0 |
| Paying the vet | 0.6 | 0.7 | 0.0 |
| Setting up a laptop | 0.0 | 0.1 | 0.9 |

The question "What do cats eat?" is `[1.0, 0.1, 0.0]`. Before you start, guess which text is nearest.

## Start

Docker Desktop must be running. In PowerShell:

```powershell
cd labs\postgres-pgvector
docker compose up -d --wait
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python check.py
```

The checker should say `1. Nothing written yet.` Open `exercises.py`, write exercise 1, and run the last line again. It stops at the first exercise that is not right and gives you a hint. It rebuilds the table every time, so you cannot break anything.

## The exercises

The examples use a table of songs, so you need to adapt them, not copy them.

### 1. Create the table

pgvector is an **extension**: it adds the `vector` type to PostgreSQL. You turn it on once in each database. The number in brackets is the number of dimensions.

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE songs (
    id     bigserial PRIMARY KEY,
    title  text,
    mood   vector(2)
);
```

### 2. Insert a row

`%(title)s` is a **placeholder**. Python sends the value separately from the SQL, so text from a user can never run as a command. This protects you from **SQL injection**.

```sql
INSERT INTO songs (title, mood) VALUES (%(title)s, %(mood)s);
```

### 3. Search by meaning

pgvector measures distance with operators:

| Operator | Distance |
| :--- | :--- |
| `<=>` | Cosine: do they point the same way? |
| `<->` | Euclidean (L2): how far apart are they? |
| `<#>` | Negative inner product |

A **smaller** distance means a closer meaning.

```sql
SELECT title, mood <=> %(wanted)s AS distance
FROM songs
ORDER BY mood <=> %(wanted)s
LIMIT 10;
```

### 4. Search in one category

This is a strong point of PostgreSQL: a vector search is normal SQL, so you can add `WHERE`, or join other tables. The exam calls this **metadata filtering**.

```sql
WHERE artist = %(artist)s
```

Where in the query does this line go?

### 5. Make it fast

Without an index, PostgreSQL compares the question with every row. That is exact, but slow on big tables. An index looks at only a small part of them. It is much faster, but may miss a result now and then. This is **approximate** nearest-neighbour search.

| Index | In short |
| :--- | :--- |
| **HNSW** | Faster searches and better results. Slower to build, uses more memory. |
| **IVFFlat** | Quicker to build, uses less memory. Create it after the table has data. |

The index must use the same distance as your search: `vector_cosine_ops` for `<=>`, `vector_l2_ops` for `<->`.

```sql
CREATE INDEX ON songs USING hnsw (mood vector_l2_ops);
```

The checker adds 20,000 rows and shows the search before and after your index. Look for `Seq Scan` (reads every row) changing to `Index Scan`.

## Questions

Answer in your own words, without looking. Then ask Claude to check your answers.

1. Why does "Paying the vet" come third for "What do cats eat?", ahead of the invoice?
2. What happens if you insert an embedding with 4 numbers into this table? Try it.
3. You create the index with `vector_l2_ops` but search with `<=>`. Will the search still work? Will it be fast?
4. With an HNSW index, a search filtered to a rare category can return fewer rows than you asked for. Why might that be?
5. When would you choose PostgreSQL for DocuPulse instead of Cosmos DB?

## Compared with DocuPulse

| | Cosmos DB | PostgreSQL |
| :--- | :--- | :--- |
| Vector size is set in | The container's vector policy | The column: `vector(1536)` |
| Search | `VectorDistance(c.embedding, @q)` | `embedding <=> %(q)s` |
| Result for cosine | Similarity: **higher** is closer | Distance: **lower** is closer |
| Index types | flat, quantizedFlat, diskANN | HNSW, IVFFlat (and DiskANN on Azure) |

## Stop

```powershell
docker compose down
```
