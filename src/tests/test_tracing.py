"""One upload must produce one trace across the API, Service Bus and the worker."""
from unittest.mock import MagicMock, patch

import pytest
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from src.tests.test_api_gateway import client
from src.tests.test_worker_function import FakeDocuments, vectorize_document

exporter = InMemorySpanExporter()
provider = TracerProvider()
provider.add_span_processor(SimpleSpanProcessor(exporter))
trace.set_tracer_provider(provider)


def upload_and_get_message():
    with patch("src.api_gateway.main.blob_service"), \
         patch("src.api_gateway.main.documents_container"), \
         patch("src.api_gateway.main.sb_client") as sb:
        response = client.post("/upload", files={"file": ("a.txt", b"Hello", "text/plain")})
        assert response.status_code == 200
        sender = sb.get_queue_sender.return_value.__enter__.return_value
        sent = sender.send_messages.call_args[0][0]

    received = MagicMock(application_properties=sent.application_properties)
    received.get_body.return_value = b"".join(sent.body)
    return received


def process(message, **blob):
    with patch("src.worker_function.function_app.blob_service") as blobs, \
         patch("src.worker_function.function_app.documents_container", FakeDocuments()), \
         patch("src.worker_function.function_app.container"), \
         patch("src.worker_function.function_app.generate_embedding", return_value=[0.1]):
        blobs.get_blob_client.return_value.download_blob.return_value.readall.configure_mock(**blob)
        vectorize_document(message)


def spans_by_name():
    return {span.name: span for span in exporter.get_finished_spans()}


def test_worker_continues_the_api_trace():
    exporter.clear()
    process(upload_and_get_message(), return_value=b"Hello")

    spans = spans_by_name()
    api, worker = spans["POST /upload"], spans["process document"]
    assert worker.context.trace_id == api.context.trace_id
    assert worker.parent.span_id == api.context.span_id
    assert spans["generate embedding"].parent.span_id == worker.context.span_id
    assert worker.attributes["docupulse.doc_id"] == api.attributes["docupulse.doc_id"]


def test_worker_failure_is_recorded_on_the_trace():
    exporter.clear()
    with pytest.raises(RuntimeError):
        process(upload_and_get_message(), side_effect=RuntimeError("blob unavailable"))

    worker = spans_by_name()["process document"]
    assert worker.status.status_code is trace.StatusCode.ERROR
    assert worker.events[0].name == "exception"
