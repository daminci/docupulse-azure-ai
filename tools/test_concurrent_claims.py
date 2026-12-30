import os
import sys
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKER = ROOT / "src" / "worker_function"

sys.path.insert(0, str(WORKER))

from function_app import try_claim_document


DOC_ID = "idempotency-concurrent-001"


def claim(worker_name):
    result = try_claim_document(DOC_ID, worker_name)
    return worker_name, result


def main():
    worker_a = f"worker-A-{uuid.uuid4()}"
    worker_b = f"worker-B-{uuid.uuid4()}"

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(
            executor.map(claim, [worker_a, worker_b])
        )

    for worker, result in results:
        print(worker, result)

    claimed = sum(
        1 for _, result in results
        if result == "claimed"
    )

    print("Successful claims:", claimed)


if __name__ == "__main__":
    main()