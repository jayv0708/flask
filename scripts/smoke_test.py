"""Exercise the actual HTTP service, without third-party dependencies."""

import argparse
import json
import uuid
from urllib.request import Request, urlopen


def fetch(base_url, path, document=None):
    payload = None if document is None else json.dumps(document).encode()
    request = Request(base_url.rstrip("/") + path, data=payload, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=15) as response:
        return response.status, response.read().decode()


def smoke(base_url):
    status, body = fetch(base_url, "/")
    assert status == 200 and body.startswith("Welcome to the Flask app! The current time is: ")
    for path in ("/health/live", "/health/ready"):
        assert fetch(base_url, path)[0] == 200
    document = {"test_run": str(uuid.uuid4()), "sampleKey": "sampleValue"}
    status, body = fetch(base_url, "/data", document)
    assert status == 201 and json.loads(body) == {"status": "Data inserted"}
    status, body = fetch(base_url, "/data")
    records = json.loads(body)
    assert status == 200 and document in records
    assert all("_id" not in record for record in records)
    return document


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:5000")
    args = parser.parse_args()
    print(json.dumps({"result": "PASS", "document": smoke(args.url)}, indent=2))
