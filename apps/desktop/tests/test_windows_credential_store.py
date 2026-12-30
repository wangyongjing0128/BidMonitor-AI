import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from apps.desktop.bidmonitor_desktop.application import DesktopApplication
from apps.desktop.bidmonitor_desktop.credentials import (
    WindowsCredentialStore, namespace_for_config,
)


class WindowsCredentialNamespaceTest(unittest.TestCase):
    def test_application_wires_json_and_yaml_to_their_own_current_user_namespaces(self):
        vault = {}

        def write_secret(store, secret_id, value):
            vault[f"{store.namespace}/{secret_id}"] = value

        def read_secret(store, secret_id):
            return vault.get(f"{store.namespace}/{secret_id}")

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            json_config = home / "user_config.json"
            yaml_config = home / "config" / "config.yaml"
            with patch.object(WindowsCredentialStore, "write", write_secret), \
                    patch.object(WindowsCredentialStore, "read", read_secret):
                json_app = DesktopApplication(home=home, config_file=json_config)
                yaml_app = DesktopApplication(home=home, config_file=yaml_config)
                self.addCleanup(json_app.close)
                self.addCleanup(yaml_app.close)

                json_app.save_config({"email_configs": [{"password": "json-only-secret"}]})
                yaml_app.save_config({"email_configs": [{"password": "yaml-only-secret"}]})

                self.assertEqual({
                    f"{namespace_for_config(json_config)}/email_configs.0.password",
                    f"{namespace_for_config(yaml_config)}/email_configs.0.password",
                }, set(vault))
                self.assertEqual(
                    "json-only-secret",
                    json_app.load_config()["email_configs"][0]["password"])
                self.assertEqual(
                    "yaml-only-secret",
                    yaml_app.load_config()["email_configs"][0]["password"])

    def test_same_home_json_and_yaml_configurations_use_distinct_stable_targets(self):
        home = Path("C:/Users/CI/AppData/Local/BidMonitor/Desktop")
        json_namespace = namespace_for_config(home / "user_config.json")
        yaml_namespace = namespace_for_config(home / "config" / "config.yaml")

        self.assertNotEqual(json_namespace, yaml_namespace)
        self.assertEqual(json_namespace, namespace_for_config(home / "user_config.json"))
        self.assertNotIn("CI", json_namespace)


if __name__ == "__main__":
    unittest.main()
