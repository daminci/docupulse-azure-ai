"""Write the SQL for each exercise, then run:  python check.py

The README explains each one. Replace only the text between the triple quotes.
"""

# 1. Turn on the pgvector extension. Then create a table "chunks" with:
#      id         bigserial, primary key
#      filename   text
#      category   text
#      chunk_text text
#      embedding  a vector of 3 numbers
CREATE_TABLE = """
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks (
   id         bigserial PRIMARY KEY,
   filename   text,
   category   text,
   chunk_text text,
   embedding  vector(3)
);
"""

# 2. Insert one row. Use these placeholders for the values:
#      %(filename)s  %(category)s  %(chunk_text)s  %(embedding)s
INSERT_CHUNK = """
INSERT INTO chunks(filename, category, chunk_text, embedding)
VALUES (%(filename)s, %(category)s, %(chunk_text)s, %(embedding)s);
"""

# 3. Return the filename and the cosine distance of the nearest chunks,
#    nearest first. Placeholders: %(question)s  %(top_k)s
SEARCH = """
Select filename, embedding <=> %(question)s AS distance
FROM chunks
ORDER BY distance
LIMIT %(top_k)s;
"""

# 4. The same search, but only in one category. Extra placeholder: %(category)s
FILTERED_SEARCH = """
Select filename, embedding <=> %(question)s AS distance
FROM chunks
WHERE category = %(category)s
ORDER BY distance
LIMIT %(top_k)s;
"""

# 5. Create an HNSW index on the embedding column, for cosine distance.
CREATE_INDEX = """
CREATE INDEX ON chunks USING hnsw (embedding vector_cosine_ops);
"""
