"""Reads secrets from Azure Key Vault, or from environment variables locally."""
import os
from functools import lru_cache

from azure.identity import DefaultAzureCredential
from azure.keyvault.secrets import SecretClient


@lru_cache
def _vault_client() -> SecretClient:
    # Managed identity in Azure, "az login" on a developer machine.
    return SecretClient(
        vault_url=os.environ["KEY_VAULT_URL"],
        credential=DefaultAzureCredential()
    )


def get_secret(name: str) -> str | None:
    """Return a secret by its environment variable name.

    With KEY_VAULT_URL set, COSMOS_KEY is read from the vault secret
    "cosmos-key" (latest version). A missing secret raises an error instead
    of silently falling back to the environment.
    """
    if not os.getenv("KEY_VAULT_URL"):
        return os.getenv(name)

    return _vault_client().get_secret(name.lower().replace("_", "-")).value
