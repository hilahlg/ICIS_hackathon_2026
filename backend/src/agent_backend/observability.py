"""Logging + tracing setup.

Tracing uses Logfire, which is a thin wrapper over OpenTelemetry:
  * With LOGFIRE_TOKEN set  -> spans/logs are sent to Logfire (logfire.pydantic.dev).
  * Without it              -> spans are printed to the console only, nothing leaves the machine.
  * To send to any other OTel backend (Jaeger, Langfuse, Phoenix, ...), set the standard
    OTEL_EXPORTER_OTLP_ENDPOINT env var - Logfire honours it.

Agent spans carry both conventions:
  * OpenTelemetry GenAI semantic conventions (emitted by PydanticAI; what Logfire renders).
  * OpenInference attributes (added by OpenInferenceSpanProcessor), so agent-aware viewers like
    Arize Phoenix show AGENT / LLM / TOOL spans with messages, tool args and token usage.

Stdlib `logging` is routed into Logfire as well, so `logging.getLogger(__name__).info(...)`
shows up nested under the active trace.
"""

import logging

import logfire
from openinference.instrumentation.pydantic_ai import OpenInferenceSpanProcessor
from openinference.instrumentation.pydantic_ai.utils import is_openinference_span

from agent_backend.config import Settings

_configured = False


def setup_observability(settings: Settings) -> None:
    global _configured
    if _configured:
        return

    logfire.configure(
        service_name=settings.service_name,
        environment=settings.environment,
        send_to_logfire="if-token-present",
        console=logfire.ConsoleOptions(min_log_level="info", verbose=False),
        # Never leak OAuth tokens into traces.
        scrubbing=logfire.ScrubbingOptions(
            extra_patterns=["access_token", "refresh_token", "id_token", "code_verifier"]
        ),
        # Enrich PydanticAI spans in place with OpenInference attributes (agent observability).
        additional_span_processors=[OpenInferenceSpanProcessor(span_filter=is_openinference_span)],
    )

    # Traces every agent run, model request and tool call (prompts, tokens, latency).
    logfire.instrument_pydantic_ai()
    # Traces raw HTTP calls to the model provider.
    logfire.instrument_httpx()

    logging.basicConfig(
        level=settings.log_level.upper(),
        handlers=[logfire.LogfireLoggingHandler()],
        force=True,
    )
    # uvicorn installs its own handlers; let its logs flow into ours instead.
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True
    # Drop uvicorn's access log: requests are already traced by instrument_fastapi, and the access
    # log prints raw query strings (e.g. the OAuth code on /auth/callback). uvicorn only writes
    # access lines when this logger has handlers, so no handlers + no propagation turns it off.
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False

    _configured = True
