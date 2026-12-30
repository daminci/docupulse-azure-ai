"""Checks exercises.py one step at a time and stops at the first problem."""
import sys

import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector

import exercises

DATABASE = "postgresql://postgres:local-lab-only@127.0.0.1:5433/lab"

# Each number says how much the text is about: [animals, money, computers]
CHUNKS = [
    ("kitten.txt", "home", "How to feed a kitten", [0.9, 0.1, 0.0]),
    ("puppy.txt", "home", "Caring for a puppy", [0.8, 0.2, 0.1]),
    ("vet-bill.txt", "finance", "Paying the vet", [0.6, 0.7, 0.0]),
    ("invoice.txt", "finance", "Paying an invoice", [0.0, 0.9, 0.2]),
    ("laptop.txt", "work", "Setting up a laptop", [0.0, 0.1, 0.9]),
]
QUESTION = "What do cats eat?"
QUESTION_VECTOR = Vector([1.0, 0.1, 0.0])


class NotYet(Exception):
    """The exercise is empty or its result is not right yet."""


def expect(condition, hint):
    if not condition:
        raise NotYet(hint)


def written(sql):
    expect(sql.strip(), "Nothing written yet.")
    return sql


def run_search(db, sql, **values):
    rows = db.execute(written(sql), {"question": QUESTION_VECTOR, **values}).fetchall()
    expect(rows, "The search returned no rows.")
    expect(len(rows[0]) == 2, "Return exactly two columns: filename and distance.")
    return rows


def check_1_table(db):
    db.execute("DROP TABLE IF EXISTS chunks")
    db.execute("DROP EXTENSION IF EXISTS vector")
    db.execute(written(exercises.CREATE_TABLE))
    columns = dict(db.execute(
        "SELECT attname, format_type(atttypid, atttypmod) FROM pg_attribute "
        "WHERE attrelid = to_regclass('chunks') AND attnum > 0"
    ).fetchall())
    expect(columns, "There is no table called chunks.")
    for name in ("id", "filename", "category", "chunk_text", "embedding"):
        expect(name in columns, f"The column {name} is missing.")
    expect(columns["embedding"] == "vector(3)",
           f"embedding is {columns['embedding']}, but it should be vector(3).")
    register_vector(db)
    return "The table is ready."


def check_2_insert(db):
    for filename, category, text, numbers in CHUNKS:
        db.execute(written(exercises.INSERT_CHUNK), {
            "filename": filename, "category": category,
            "chunk_text": text, "embedding": Vector(numbers),
        })
    rows = db.execute("SELECT filename, category, chunk_text FROM chunks ORDER BY id").fetchall()
    expect(len(rows) == 5, f"The table has {len(rows)} rows instead of 5.")
    expect(rows == [c[:3] for c in CHUNKS], "Some values are in the wrong column.")
    return "5 chunks saved."


def check_3_search(db):
    rows = run_search(db, exercises.SEARCH, top_k=3)
    names = [name for name, _ in rows]
    expect(len(rows) == 3, f"Got {len(rows)} rows. Limit them with %(top_k)s.")
    expect(names[0] != "laptop.txt", "That is the farthest first. Check the sort order.")
    expect(names == ["kitten.txt", "puppy.txt", "vet-bill.txt"],
           f"Got {names}. Sort by cosine distance, nearest first.")
    expect(rows[0][1] < 0.01,
           f"The distance of kitten.txt is {rows[0][1]:.3f}. Is <=> your operator?")
    lines = [f"{distance:.3f}  {name}" for name, distance in rows]
    return "\n      ".join([f'"{QUESTION}"', *lines])


def check_4_filter(db):
    rows = run_search(db, exercises.FILTERED_SEARCH, top_k=2, category="finance")
    names = [name for name, _ in rows]
    expect(names == ["vet-bill.txt", "invoice.txt"],
           f"Got {names}. Only the finance chunks should be searched.")
    return "Only finance: " + ", ".join(names)


def check_5_index(db):
    # An index only helps with many rows, so add 20,000 random ones.
    db.execute(
        "INSERT INTO chunks (filename, category, chunk_text, embedding) "
        "SELECT 'random-' || n, 'random', '', "
        "ARRAY[random(), random(), random()]::vector FROM generate_series(1, 20000) n"
    )
    before = explain(db)
    db.execute(written(exercises.CREATE_INDEX))
    found = db.execute(
        "SELECT indexdef FROM pg_indexes WHERE tablename = 'chunks' AND indexdef ILIKE '%hnsw%'"
    ).fetchone()
    expect(found, "There is no HNSW index on chunks.")
    expect("vector_cosine_ops" in found[0],
           "The index must be for cosine distance: use vector_cosine_ops.")
    db.execute("ANALYZE chunks")
    after = explain(db)
    expect("Index Scan" in after, "The search does not use your index.")
    return f"Before: {before}\n      After:  {after}"


def explain(db):
    """Return how PostgreSQL reads the table, and how long the search took."""
    lines = [row[0].strip() for row in db.execute(
        "EXPLAIN (ANALYZE, COSTS OFF, TIMING OFF) " + exercises.SEARCH,
        {"question": QUESTION_VECTOR, "top_k": 3},
    )]
    scan = next(line for line in lines if " Scan" in line)
    return f"{scan.removeprefix('->').split(' (')[0].strip()}, {lines[-1]}"


CHECKS = [check_1_table, check_2_insert, check_3_search, check_4_filter, check_5_index]


def main():
    try:
        db = psycopg.connect(DATABASE, autocommit=True, connect_timeout=5)
    except psycopg.OperationalError:
        sys.exit("Cannot reach the database. Start it with: docker compose up -d --wait")

    with db:
        for number, check in enumerate(CHECKS, start=1):
            try:
                print(f"[ok] {number}. {check(db)}")
            except NotYet as hint:
                sys.exit(f"[  ] {number}. {hint}")
            except psycopg.Error as error:
                sys.exit(f"[  ] {number}. PostgreSQL says: {error}")
    print("\nAll five are correct. Now answer the questions at the end of the README.")


if __name__ == "__main__":
    main()
