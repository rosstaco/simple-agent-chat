#!/usr/bin/env python3
"""Discover Azure AI Foundry accounts and model deployments.

Uses Azure Resource Graph to find every Foundry-compatible Cognitive Services
account across all subscriptions in a single query, then lists the model
deployments for the account you pick. Authentication reuses your existing
`az login` session via AzureCliCredential.
"""

from __future__ import annotations

import concurrent.futures
import os
import subprocess
from pathlib import Path
from typing import Any, Callable

from azure.core.exceptions import ClientAuthenticationError, HttpResponseError
from azure.identity import AzureCliCredential
from azure.mgmt.cognitiveservices import CognitiveServicesManagementClient
from azure.mgmt.resourcegraph import ResourceGraphClient
from azure.mgmt.resourcegraph.models import QueryRequest, QueryRequestOptions
from rich.console import Console
from rich.prompt import IntPrompt
from rich.table import Table

console = Console()

# One Resource Graph query finds every Foundry-compatible Cognitive Services
# account in a tenant, joined to its subscription display name. Resource Graph
# is tenant-scoped, so this runs once per tenant the CLI is signed in to.
ACCOUNTS_QUERY = """
resources
| where type =~ 'microsoft.cognitiveservices/accounts'
| where kind in~ ('OpenAI', 'AIServices', 'CognitiveServices')
| project name, kind, location, resourceGroup, subscriptionId,
          endpoint = tostring(properties.endpoint)
| join kind=leftouter (
    resourcecontainers
    | where type =~ 'microsoft.resources/subscriptions'
    | project subscriptionId, subscriptionName = name
) on subscriptionId
| project name, kind, location, resourceGroup, subscriptionId, subscriptionName, endpoint
| order by ['name'] asc
"""


def normalize_account(row: dict[str, Any], tenant_id: str | None = None) -> dict[str, Any]:
    return {
        "name": row.get("name"),
        "resource_group": row.get("resourceGroup") or row.get("resource_group"),
        "location": row.get("location"),
        "kind": row.get("kind"),
        "subscription_id": row.get("subscriptionId") or row.get("subscription_id"),
        "subscription_name": row.get("subscriptionName") or row.get("subscription_name"),
        "tenant_id": tenant_id or row.get("tenantId") or row.get("tenant_id"),
        "endpoint": row.get("endpoint"),
    }


def normalize_deployments(deployments: Any) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for deployment in deployments:
        data = deployment.as_dict() if hasattr(deployment, "as_dict") else deployment
        properties = data.get("properties") or {}
        model = properties.get("model") or {}
        normalized.append(
            {
                "deployment_name": data.get("name"),
                "model_name": model.get("name") or data.get("modelName"),
                "version": model.get("version"),
                "sku": (data.get("sku") or {}).get("name"),
            }
        )
    return normalized


def _query_resource_graph(client: Any, query: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    skip_token: str | None = None
    while True:
        options = QueryRequestOptions(result_format="objectArray", skip_token=skip_token)
        response = client.resources(QueryRequest(query=query, options=options))
        rows.extend(response.data or [])
        skip_token = getattr(response, "skip_token", None)
        if not skip_token:
            break
    return rows


def _list_tenant_ids() -> list[str]:
    """Tenant IDs the Azure CLI is currently signed in to.

    Resource Graph is tenant-scoped, so we query each tenant separately. The
    CLI's account list is exactly the set of tenants for which
    AzureCliCredential can mint a token, which is what we need here.
    """
    result = subprocess.run(
        ["az", "account", "list", "--query", "[].tenantId", "--output", "tsv"],
        check=False,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        return []
    tenants = {line.strip() for line in result.stdout.splitlines() if line.strip()}
    return sorted(tenants)


def _default_client_for_tenant(tenant_id: str | None) -> ResourceGraphClient:
    credential = AzureCliCredential(tenant_id=tenant_id) if tenant_id else AzureCliCredential()
    return ResourceGraphClient(credential)


def _accounts_for_tenant(
    tenant_id: str | None,
    client_for_tenant: Callable[[str | None], Any],
) -> list[dict[str, Any]]:
    try:
        client = client_for_tenant(tenant_id)
        rows = _query_resource_graph(client, ACCOUNTS_QUERY)
    except (HttpResponseError, ClientAuthenticationError):
        # Skip tenants we can't query (no access, MFA required, etc.).
        return []
    # Stamp the tenant we discovered each account under; this is the tenant whose
    # credential is authorized for the account's subscription (needed for
    # cross-tenant subs like MCAPS).
    return [normalize_account(row, tenant_id=tenant_id) for row in rows]


def discover_accounts(
    tenant_ids: list[str | None] | None = None,
    client_for_tenant: Callable[[str | None], Any] | None = None,
    max_workers: int = 8,
) -> list[dict[str, Any]]:
    client_for_tenant = client_for_tenant or _default_client_for_tenant
    if tenant_ids is None:
        tenant_ids = _list_tenant_ids() or [None]

    # Query each tenant in parallel; Resource Graph only sees one tenant per call.
    workers = max(1, min(max_workers, len(tenant_ids)))
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
        grouped = executor.map(
            lambda tenant_id: _accounts_for_tenant(tenant_id, client_for_tenant), tenant_ids
        )

    accounts: list[dict[str, Any]] = []
    seen: set[tuple[Any, Any, Any]] = set()
    for group in grouped:
        for account in group:
            key = (account.get("subscription_id"), account.get("resource_group"), account.get("name"))
            if key in seen:
                continue
            seen.add(key)
            accounts.append(account)
    return accounts


def discover_deployments(
    account_name: str,
    resource_group: str | None,
    subscription_id: str | None = None,
    tenant_id: str | None = None,
    client: Any | None = None,
    credential: Any | None = None,
) -> list[dict[str, Any]]:
    if not resource_group:
        raise ValueError("resource_group is required to list deployments")
    if client is None:
        if not subscription_id:
            raise ValueError("subscription_id is required to list deployments")
        if credential is None:
            # Scope the token to the account's tenant so cross-tenant
            # subscriptions (e.g. MCAPS) authorize correctly.
            credential = (
                AzureCliCredential(tenant_id=tenant_id) if tenant_id else AzureCliCredential()
            )
        client = CognitiveServicesManagementClient(credential, subscription_id)
    deployments = client.deployments.list(resource_group, account_name)
    return normalize_deployments(deployments)


def render_account_table(accounts: list[dict[str, Any]]) -> None:
    table = Table(title="Available Azure AI Foundry accounts")
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Name", style="bold")
    table.add_column("Subscription", style="magenta")
    table.add_column("Resource Group", style="green")
    table.add_column("Location", style="yellow")
    for index, account in enumerate(accounts, start=1):
        table.add_row(
            str(index),
            str(account.get("name") or ""),
            str(account.get("subscription_name") or account.get("subscription_id") or ""),
            str(account.get("resource_group") or ""),
            str(account.get("location") or ""),
        )
    console.print(table)


def render_deployment_table(deployments: list[dict[str, Any]]) -> None:
    table = Table(title="Model deployments")
    table.add_column("#", justify="right", style="cyan")
    table.add_column("Deployment", style="bold")
    table.add_column("Model", style="magenta")
    table.add_column("Version", style="green")
    table.add_column("SKU", style="yellow")
    for index, deployment in enumerate(deployments, start=1):
        table.add_row(
            str(index),
            str(deployment.get("deployment_name") or ""),
            str(deployment.get("model_name") or ""),
            str(deployment.get("version") or ""),
            str(deployment.get("sku") or ""),
        )
    console.print(table)


def write_env_file(env_path: str | os.PathLike[str], endpoint: str | None, model: str | None) -> None:
    path = Path(env_path)
    lines = []
    if endpoint:
        lines.append(f'FOUNDRY_PROJECT_ENDPOINT="{endpoint}"')
    if model:
        lines.append(f'FOUNDRY_MODEL="{model}"')
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")


def interactive_picker(env_path: str | os.PathLike[str] | None = None, auto_select: bool = False) -> tuple[str | None, str | None]:
    try:
        accounts = discover_accounts()
    except (HttpResponseError, ValueError) as exc:
        console.print(f"[bold red]Unable to query Azure resources:[/bold red] {exc}")
        return None, None

    if not accounts:
        console.print("[yellow]No Azure AI Foundry-compatible accounts were found.[/yellow]")
        return None, None

    if not auto_select:
        render_account_table(accounts)
        try:
            selection = IntPrompt.ask("Select an account", default=1)
        except KeyboardInterrupt:
            console.print("\nCancelled.")
            return None, None

        if selection < 1 or selection > len(accounts):
            console.print("[bold red]Selection out of range.[/bold red]")
            return None, None

        chosen = accounts[selection - 1]
    else:
        chosen = accounts[0]
    console.print(f"\nSelected account: [bold]{chosen['name']}[/bold]")

    try:
        deployments = discover_deployments(
            chosen["name"],
            chosen["resource_group"],
            chosen.get("subscription_id"),
            chosen.get("tenant_id"),
        )
    except (HttpResponseError, ValueError) as exc:
        console.print(f"[bold red]Unable to list deployments:[/bold red] {exc}")
        return chosen["name"], None

    if not deployments:
        console.print("[yellow]No deployments were found for that account.[/yellow]")
        return chosen["name"], None

    if not auto_select:
        render_deployment_table(deployments)
        try:
            deployment_selection = IntPrompt.ask("Select a deployment", default=1)
        except KeyboardInterrupt:
            console.print("\nCancelled.")
            return chosen["name"], None

        if deployment_selection < 1 or deployment_selection > len(deployments):
            console.print("[bold red]Deployment selection out of range.[/bold red]")
            return chosen["name"], None

        selected_deployment = deployments[deployment_selection - 1]
    else:
        selected_deployment = deployments[0]
    endpoint = chosen.get("endpoint")

    console.print("\n[bold]Suggested backend/.env values[/bold]")
    if endpoint:
        console.print(f'FOUNDRY_PROJECT_ENDPOINT="{endpoint}"')
    else:
        console.print("FOUNDRY_PROJECT_ENDPOINT=\"<your-project-endpoint>\"")
    console.print(f'FOUNDRY_MODEL="{selected_deployment["deployment_name"]}"')

    if env_path is not None:
        write_env_file(env_path, endpoint, selected_deployment.get("deployment_name"))
        console.print(f"\nWrote environment values to {env_path}")

    return chosen["name"], selected_deployment.get("deployment_name")


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="Discover Azure AI Foundry accounts and model deployments")
    parser.add_argument("--env-path", type=str, default=None, help="Optional path to write FOUNDRY_PROJECT_ENDPOINT/FOUNDRY_MODEL values")
    parser.add_argument("--auto-select", action="store_true", help="Automatically pick the first account and first deployment")
    args = parser.parse_args()

    interactive_picker(env_path=args.env_path, auto_select=args.auto_select)
    return 0


if __name__ == "__main__":
    main()
