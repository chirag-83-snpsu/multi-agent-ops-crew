from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from app.core.config import get_settings
from app.core.redaction import redact_payload

_tracer_initialized = False
_langfuse_client: Any = None


def init_telemetry() -> None:
    global _tracer_initialized, _langfuse_client
    if _tracer_initialized:
        return
    resource = Resource.create({"service.name": "maoc-control-plane"})
    provider = TracerProvider(resource=resource)
    settings = get_settings()
    if settings.otel_exporter_otlp_endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            from opentelemetry.sdk.trace.export import BatchSpanProcessor

            provider.add_span_processor(
                BatchSpanProcessor(OTLPSpanExporter(endpoint=settings.otel_exporter_otlp_endpoint))
            )
        except Exception:
            pass
    trace.set_tracer_provider(provider)
    if settings.langfuse_enabled and settings.langfuse_public_key and settings.langfuse_secret_key:
        try:
            from langfuse import Langfuse

            _langfuse_client = Langfuse(
                public_key=settings.langfuse_public_key,
                secret_key=settings.langfuse_secret_key,
                host=settings.langfuse_host,
            )
        except Exception:
            _langfuse_client = None

    _tracer_initialized = True


def get_tracer() -> trace.Tracer:
    init_telemetry()
    return trace.get_tracer("maoc.orchestrator")


def get_langfuse() -> Any:
    init_telemetry()
    return _langfuse_client


@contextmanager
def trace_node_span(
    *,
    run_id: str,
    workflow_id: str,
    prompt_version_tag: str,
    dry_run: bool,
    node_name: str,
    input_data: dict[str, Any],
) -> Iterator[Any]:
    """Create an OTel span (and optional redacted Langfuse trace/span) for a LangGraph node."""
    tracer = get_tracer()
    redacted_input = redact_payload(input_data)
    with tracer.start_as_current_span(f"maoc.node.{node_name}") as span:
        span.set_attribute("maoc.run_id", run_id)
        span.set_attribute("maoc.workflow_id", workflow_id)
        span.set_attribute("maoc.prompt_version_tag", prompt_version_tag)
        span.set_attribute("maoc.dry_run", dry_run)
        span.set_attribute("maoc.node", node_name)

        lf = get_langfuse()
        lf_span = None
        if lf is not None:
            try:
                lf_trace = lf.trace(
                    id=run_id,
                    name=f"workflow:{workflow_id}",
                    metadata={
                        "run_id": run_id,
                        "workflow_id": workflow_id,
                        "prompt_version_tag": prompt_version_tag,
                        "dry_run": dry_run,
                    },
                )
                lf_span = lf_trace.span(name=node_name, input=redacted_input)
            except Exception:
                lf_span = None
        try:
            yield lf_span
        finally:
            if lf_span is not None:
                try:
                    lf_span.end()
                except Exception:
                    pass
