from unittest.mock import patch

import pytest
import secret_settings
from azure.core.exceptions import ResourceNotFoundError


@pytest.fixture(autouse=True)
def reset_client():
    secret_settings._vault_client.cache_clear()
    yield
    secret_settings._vault_client.cache_clear()


def test_uses_environment_without_key_vault(monkeypatch):
    monkeypatch.delenv("KEY_VAULT_URL", raising=False)
    monkeypatch.setenv("COSMOS_KEY", "local-key")

    with patch("secret_settings.SecretClient") as client:
        assert secret_settings.get_secret("COSMOS_KEY") == "local-key"

    client.assert_not_called()


def test_reads_latest_version_from_key_vault(monkeypatch):
    monkeypatch.setenv("KEY_VAULT_URL", "https://example.vault.azure.net")
    monkeypatch.setenv("COSMOS_KEY", "local-key")

    with patch("secret_settings.SecretClient") as client:
        client.return_value.get_secret.return_value.value = "vault-key"
        assert secret_settings.get_secret("COSMOS_KEY") == "vault-key"

    client.return_value.get_secret.assert_called_once_with("cosmos-key")


def test_missing_vault_secret_is_an_error(monkeypatch):
    monkeypatch.setenv("KEY_VAULT_URL", "https://example.vault.azure.net")
    monkeypatch.setenv("COSMOS_KEY", "local-key")

    with patch("secret_settings.SecretClient") as client:
        client.return_value.get_secret.side_effect = ResourceNotFoundError()
        with pytest.raises(ResourceNotFoundError):
            secret_settings.get_secret("COSMOS_KEY")
