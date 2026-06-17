import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from utils import foundry_discovery as fd


class FoundryDiscoveryTests(unittest.TestCase):
    def test_normalize_account_maps_resource_graph_row(self) -> None:
        account = fd.normalize_account(
            {
                "name": "demo-foundry",
                "resourceGroup": "rg-demo",
                "kind": "AIServices",
                "location": "eastus",
                "subscriptionId": "sub-a",
                "subscriptionName": "Subscription A",
                "endpoint": "https://demo.services.ai.azure.com",
            }
        )

        self.assertEqual(account["name"], "demo-foundry")
        self.assertEqual(account["resource_group"], "rg-demo")
        self.assertEqual(account["subscription_id"], "sub-a")
        self.assertEqual(account["subscription_name"], "Subscription A")
        self.assertEqual(account["endpoint"], "https://demo.services.ai.azure.com")

    def test_normalize_deployments_extracts_model_details(self) -> None:
        deployments = fd.normalize_deployments(
            [
                {
                    "name": "gpt-5.2",
                    "sku": {"name": "Standard"},
                    "properties": {"model": {"name": "gpt-5.2", "version": "2025-01-01"}},
                }
            ]
        )

        self.assertEqual(deployments[0]["deployment_name"], "gpt-5.2")
        self.assertEqual(deployments[0]["model_name"], "gpt-5.2")
        self.assertEqual(deployments[0]["sku"], "Standard")

    def test_normalize_deployments_handles_sdk_objects(self) -> None:
        sdk_deployment = SimpleNamespace(
            as_dict=lambda: {
                "name": "gpt-5.2",
                "sku": {"name": "Standard"},
                "properties": {"model": {"name": "gpt-5.2", "version": "2025-01-01"}},
            }
        )

        deployments = fd.normalize_deployments([sdk_deployment])

        self.assertEqual(deployments[0]["deployment_name"], "gpt-5.2")
        self.assertEqual(deployments[0]["model_name"], "gpt-5.2")

    def test_write_env_file_writes_expected_values(self) -> None:
        temp_path = Path(self._testMethodName + ".env")
        try:
            fd.write_env_file(temp_path, "https://example.services.ai.azure.com", "gpt-5.2")
            self.assertEqual(temp_path.read_text(encoding="utf-8"), 'FOUNDRY_PROJECT_ENDPOINT="https://example.services.ai.azure.com"\nFOUNDRY_MODEL="gpt-5.2"\n')
        finally:
            temp_path.unlink(missing_ok=True)

    def test_discover_accounts_uses_resource_graph_single_query(self) -> None:
        calls: list[Any] = []

        class FakeGraphClient:
            def resources(self, request: Any) -> Any:
                calls.append(request)
                return SimpleNamespace(
                    data=[
                        {
                            "name": "acct-a",
                            "kind": "OpenAI",
                            "location": "eastus",
                            "resourceGroup": "rg-a",
                            "subscriptionId": "sub-a",
                            "subscriptionName": "Subscription A",
                            "endpoint": "https://a.services.ai.azure.com",
                        },
                        {
                            "name": "acct-b",
                            "kind": "AIServices",
                            "location": "westus",
                            "resourceGroup": "rg-b",
                            "subscriptionId": "sub-b",
                            "subscriptionName": "Subscription B",
                            "endpoint": "https://b.services.ai.azure.com",
                        },
                    ],
                    skip_token=None,
                )

        accounts = fd.discover_accounts(
            tenant_ids=["tenant-1"], client_for_tenant=lambda _t: FakeGraphClient()
        )

        self.assertEqual(len(calls), 1)
        self.assertEqual(len(accounts), 2)
        self.assertEqual(accounts[0]["subscription_name"], "Subscription A")
        self.assertEqual(accounts[1]["subscription_id"], "sub-b")

    def test_discover_accounts_follows_skip_token_paging(self) -> None:
        pages = [
            SimpleNamespace(
                data=[{"name": "acct-a", "subscriptionId": "sub-a", "resourceGroup": "rg-a"}],
                skip_token="more",
            ),
            SimpleNamespace(
                data=[{"name": "acct-b", "subscriptionId": "sub-b", "resourceGroup": "rg-b"}],
                skip_token=None,
            ),
        ]

        class PagingGraphClient:
            def __init__(self) -> None:
                self.index = 0

            def resources(self, request: Any) -> Any:
                page = pages[self.index]
                self.index += 1
                return page

        accounts = fd.discover_accounts(
            tenant_ids=["tenant-1"], client_for_tenant=lambda _t: PagingGraphClient()
        )

        self.assertEqual([a["name"] for a in accounts], ["acct-a", "acct-b"])

    def test_discover_accounts_merges_and_dedupes_across_tenants(self) -> None:
        seen_tenants: list[str | None] = []

        tenant_rows = {
            "home": [
                {"name": "acct-home", "subscriptionId": "sub-home", "resourceGroup": "rg-h"},
                {"name": "shared", "subscriptionId": "sub-shared", "resourceGroup": "rg-s"},
            ],
            "mcaps": [
                {"name": "acct-mcaps", "subscriptionId": "sub-mcaps", "resourceGroup": "rg-m"},
                # Duplicate of the home tenant row (same sub/rg/name) must be deduped.
                {"name": "shared", "subscriptionId": "sub-shared", "resourceGroup": "rg-s"},
            ],
        }

        def client_for_tenant(tenant_id: str | None) -> Any:
            seen_tenants.append(tenant_id)
            rows = tenant_rows[tenant_id]

            class FakeGraphClient:
                def resources(self, request: Any) -> Any:
                    return SimpleNamespace(data=rows, skip_token=None)

            return FakeGraphClient()

        accounts = fd.discover_accounts(
            tenant_ids=["home", "mcaps"], client_for_tenant=client_for_tenant
        )

        self.assertEqual(sorted(seen_tenants), ["home", "mcaps"])
        names = sorted(a["name"] for a in accounts)
        self.assertEqual(names, ["acct-home", "acct-mcaps", "shared"])
        by_name = {a["name"]: a for a in accounts}
        self.assertEqual(by_name["acct-home"]["tenant_id"], "home")
        self.assertEqual(by_name["acct-mcaps"]["tenant_id"], "mcaps")

    def test_discover_accounts_skips_unreadable_tenant(self) -> None:
        from azure.core.exceptions import ClientAuthenticationError

        def client_for_tenant(tenant_id: str | None) -> Any:
            if tenant_id == "broken":
                raise ClientAuthenticationError("no token for tenant")

            class FakeGraphClient:
                def resources(self, request: Any) -> Any:
                    return SimpleNamespace(
                        data=[{"name": "acct-ok", "subscriptionId": "sub-ok", "resourceGroup": "rg"}],
                        skip_token=None,
                    )

            return FakeGraphClient()

        accounts = fd.discover_accounts(
            tenant_ids=["broken", "good"], client_for_tenant=client_for_tenant
        )

        self.assertEqual([a["name"] for a in accounts], ["acct-ok"])

    def test_discover_deployments_uses_provided_client(self) -> None:
        class FakeDeployments:
            def list(self, resource_group: str, account_name: str) -> Any:
                self.args = (resource_group, account_name)
                return [
                    {
                        "name": "gpt-5.2",
                        "sku": {"name": "Standard"},
                        "properties": {"model": {"name": "gpt-5.2", "version": "2025-01-01"}},
                    }
                ]

        class FakeCsClient:
            def __init__(self) -> None:
                self.deployments = FakeDeployments()

        client = FakeCsClient()
        deployments = fd.discover_deployments("acct-a", "rg-a", "sub-a", client=client)

        self.assertEqual(deployments[0]["deployment_name"], "gpt-5.2")
        self.assertEqual(client.deployments.args, ("rg-a", "acct-a"))

    def test_discover_deployments_requires_subscription_without_client(self) -> None:
        with self.assertRaises(ValueError):
            fd.discover_deployments("acct-a", "rg-a")

    def test_discover_deployments_scopes_credential_to_account_tenant(self) -> None:
        captured: dict[str, Any] = {}

        class FakeDeployments:
            def list(self, resource_group: str, account_name: str) -> Any:
                return []

        class FakeCsClient:
            def __init__(self, credential: Any, subscription_id: str) -> None:
                captured["credential"] = credential
                captured["subscription_id"] = subscription_id
                self.deployments = FakeDeployments()

        def fake_credential(tenant_id: str | None = None) -> Any:
            captured["tenant_id"] = tenant_id
            return SimpleNamespace(tenant_id=tenant_id)

        with patch.object(fd, "CognitiveServicesManagementClient", FakeCsClient), patch.object(
            fd, "AzureCliCredential", fake_credential
        ):
            fd.discover_deployments("acct-a", "rg-a", "sub-mcaps", "tenant-mcaps")

        self.assertEqual(captured["tenant_id"], "tenant-mcaps")
        self.assertEqual(captured["subscription_id"], "sub-mcaps")


if __name__ == "__main__":
    unittest.main()
