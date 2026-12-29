import tempfile
import unittest
from pathlib import Path

from apps.desktop.bidmonitor_desktop.application import DesktopApplication


class WindowsCredentialNamespaceTest(unittest.TestCase):
    def test_application_wires_json_and_yaml_to_their_own_current_user_namespaces(self):
        from apps.desktop.bidmonitor_desktop.credentials import namespace_for_config

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            json_app = DesktopApplication(home=home, config_file=home / "user_config.json")
            yaml_app = DesktopApplication(home=home, config_file=home / "config" / "config.yaml")
            self.addCleanup(json_app.close)
            self.addCleanup(yaml_app.close)

            self.assertEqual(namespace_for_config(json_app.config_file),
                             json_app._credential_store.namespace)
            self.assertEqual(namespace_for_config(yaml_app.config_file),
                             yaml_app._credential_store.namespace)
            self.assertNotEqual(json_app._credential_store.namespace,
                                yaml_app._credential_store.namespace)

    def test_same_home_json_and_yaml_configurations_use_distinct_stable_targets(self):
        from apps.desktop.bidmonitor_desktop.credentials import namespace_for_config

        home = Path("C:/Users/CI/AppData/Local/BidMonitor/Desktop")
        json_namespace = namespace_for_config(home / "user_config.json")
        yaml_namespace = namespace_for_config(home / "config" / "config.yaml")

        self.assertNotEqual(json_namespace, yaml_namespace)
        self.assertEqual(json_namespace, namespace_for_config(home / "user_config.json"))
        self.assertNotIn("CI", json_namespace)


if __name__ == "__main__":
    unittest.main()
