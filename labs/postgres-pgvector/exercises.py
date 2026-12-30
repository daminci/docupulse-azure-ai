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

"""

# 2. Insert one row. Use these placeholders for the values:
#      %(filename)s  %(category)s  %(chunk_text)s  %(embedding)s
INSERT_CHUNK = """

"""

# 3. Return the filename and the cosine distance of the nearest chunks,
#    nearest first. Placeholders: %(question)s  %(top_k)s
SEARCH = """

"""

# 4. The same search, but only in one category. Extra placeholder: %(category)s
FILTERED_SEARCH = """

"""

# 5. Create an HNSW index on the embedding column, for cosine distance.
CREATE_INDEX = """

"""
