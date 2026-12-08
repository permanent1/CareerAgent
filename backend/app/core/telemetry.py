from opentelemetry import trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

from app.core.config import Settings

tracer = trace.get_tracer("careeragent.runtime")
propagator = TraceContextTextMapPropagator()


def configure(settings: Settings, service: str) -> None:
    provider = TracerProvider(resource=Resource.create({"service.name": service}))
    if endpoint := settings.otel_exporter_otlp_traces_endpoint:
        provider.add_span_processor(
            BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint, timeout=3))
        )
    trace.set_tracer_provider(provider)


def current_traceparent() -> str | None:
    carrier: dict[str, str] = {}
    propagator.inject(carrier)
    return carrier.get("traceparent")


def trace_context(parent: str | None) -> Context:
    return propagator.extract({"traceparent": parent}) if parent else Context()
