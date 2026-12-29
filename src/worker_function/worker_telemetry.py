"""OpenTelemetry setup. Without the settings below, tracing stays off."""
import os

from opentelemetry import trace

SERVICE_NAME = "docupulse-worker"


def setup_telemetry() -> None:
    if os.getenv("APPLICATIONINSIGHTS_CONNECTION_STRING"):
        # Azure: traces, logs and metrics go to Application Insights.
        from azure.monitor.opentelemetry import configure_azure_monitor

        # Shown as cloud_RoleName in KQL queries.
        os.environ.setdefault("OTEL_SERVICE_NAME", SERVICE_NAME)
        configure_azure_monitor()

    elif os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        # Local: traces go to any OTLP viewer, such as Jaeger.
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(
            resource=Resource.create({"service.name": SERVICE_NAME})
        )
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
