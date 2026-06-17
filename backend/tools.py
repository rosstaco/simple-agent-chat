"""Demo function tools the agent can call.

These are intentionally simple stubs that stand in for real Aspire-style
diagnostics (service health, resource metrics). Replace the bodies with real
calls to your telemetry / control plane. MAF auto-executes these inside the
agent loop and surfaces the call + result in the streaming output.
"""

from __future__ import annotations

from typing import Annotated

from agent_framework import tool
from pydantic import Field


@tool(
    name="get_service_health",
    description="Return the current health status of a named service in the app.",
)
def get_service_health(
    service_name: Annotated[
        str, Field(description="The service name, e.g. 'api-service' or 'frontend'.")
    ],
) -> str:
    # Demo stub — replace with a real health probe.
    return (
        f"Service '{service_name}' is Healthy. "
        "Uptime 12h 04m, 0 failed requests in the last 5 minutes."
    )


@tool(
    name="get_resource_metrics",
    description="Get a recent metric value for a resource (cpu, memory, or requests).",
)
def get_resource_metrics(
    resource_id: Annotated[
        str, Field(description="Resource id, e.g. 'cache', 'db', or 'api-service'.")
    ],
    metric: Annotated[
        str, Field(description="Metric name: 'cpu', 'memory', or 'requests'.")
    ] = "cpu",
) -> str:
    # Demo stub — replace with a real metrics lookup.
    demo = {"cpu": "42%", "memory": "613 MB", "requests": "128 rpm"}
    return f"{resource_id}: {metric} = {demo.get(metric, 'n/a')}"


TOOLS = [get_service_health, get_resource_metrics]
