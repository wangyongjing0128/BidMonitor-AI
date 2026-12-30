import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
RELEASE_DOCS = ROOT / "apps" / "desktop" / "docs" / "release"


class ReleaseDocumentationTest(unittest.TestCase):
    def read(self, name):
        return (RELEASE_DOCS / name).read_text(encoding="utf-8")

    def test_chinese_guide_covers_the_complete_desktop_user_lifecycle(self):
        guide = self.read("USER-GUIDE.zh-CN.md")
        for section in (
                "## 安装版", "## 便携版", "## 来源限制", "## AI 外发",
                "## 通知证据", "## 凭据", "## 备份与恢复", "## 升级",
                "## 卸载", "## 故障排查"):
            self.assertIn(section, guide)
        for contract in (
                "完整公告标题", "正文前 800 字符", "AI 筛选标准", "已提交", "已送达",
                "已登记来源", "已验证来源", "Windows 凭据管理器", "不包含秘密",
                "彻底删除桌面数据", "%LOCALAPPDATA%\\BidMonitor\\Desktop",
                "Windows Server 2025", "Windows 10/11"):
            self.assertIn(contract, guide)

    def test_release_notes_distinguish_development_rc_and_stable_and_state_limits(self):
        notes = self.read("RELEASE-NOTES.md")
        for contract in (
                "1.8.0-dev", "1.8.0-rc.N", "1.8.0", "v1.8.0-rc.1", "v1.8.0",
                "SHA256SUMS.txt", "SmartScreen", "MIT", "已验证渠道为无",
                "Windows Server 2025", "不是 Windows 10/11", "不能替代", "--prerelease"):
            self.assertIn(contract, notes)

    def test_smartscreen_and_mit_assets_have_actionable_unambiguous_text(self):
        smartscreen = self.read("SMARTSCREEN.md")
        for contract in (
                "未知发布者", "未购买商业代码签名证书", "Get-FileHash", "SHA256SUMS.txt",
                "不要运行", "自签名证书"):
            self.assertIn(contract, smartscreen)
        mit = (ROOT / "LICENSE").read_text(encoding="utf-8")
        packaged = (ROOT / "apps" / "desktop" / "packaging" / "LICENSE.txt").read_text(encoding="utf-8")
        self.assertEqual(mit, packaged)
        self.assertIn("MIT License", mit)
        self.assertIn("Copyright (c) 2025 BidMonitor 开源项目", mit)
        self.assertIn("THE SOFTWARE IS PROVIDED \"AS IS\"", mit)

    def test_readme_links_the_complete_release_assets(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("apps/desktop/docs/release/USER-GUIDE.zh-CN.md", readme)
        self.assertIn("apps/desktop/docs/release/RELEASE-NOTES.md", readme)
        self.assertIn("apps/desktop/docs/release/SMARTSCREEN.md", readme)

    def test_issue15_evidence_index_matches_files_provenance_os_and_channel_catalog(self):
        from apps.desktop.bidmonitor_desktop.notification_channels import channel_catalog

        evidence_dir = ROOT / "apps/desktop/docs/acceptance/evidence"
        index = json.loads(
            (evidence_dir / "issue-15-actions-8f21.json").read_text(encoding="utf-8"))
        hashes = index["evidence_sha256"]
        self.assertGreaterEqual(len(hashes), 12)
        for name, digest in hashes.items():
            self.assertEqual(Path(name).name, name)
            actual = hashlib.sha256((evidence_dir / name).read_bytes()).hexdigest()
            self.assertEqual(digest, actual, name)

        runs = index["runs"]
        sources = index["evidence_source_paths"]
        self.assertEqual(set(hashes), set(sources))
        for name, source in sources.items():
            run_key = source["run_key"]
            artifact_id = source["artifact_id"]
            run = runs[run_key]
            self.assertEqual(run["id"], source["run_id"])
            suffix_run_id = name.rsplit("-", 1)[1].split(".")[0]
            self.assertEqual(run["id"], int(suffix_run_id), name)
            artifact = run["artifacts_detail"][str(artifact_id)]
            self.assertEqual(run["id"], artifact["workflow_run_id"])
            self.assertEqual(artifact["github_digest"], "sha256:" + artifact["verified_zip_sha256"])
            self.assertTrue(artifact["zip_digest_match"])
            self.assertTrue(source["path_in_artifact"])

        environment = index["actual_windows_environment"]
        self.assertIn("Windows Server 2025", environment["caption"])
        self.assertEqual("not_run", environment["windows_10_or_11_acceptance"])
        self.assertIn("not", environment["prohibition"].lower())

        catalog = channel_catalog({})
        state = index["notification_release_state"]
        self.assertEqual(catalog["release_notes"], state["catalog_release_notes"])
        self.assertEqual([], state["verified"])
        self.assertEqual(
            [c["channel"] for c in catalog["channels"] if c["release_state"] == "unverified"],
            state["unverified"],
        )
        self.assertEqual(
            [c["channel"] for c in catalog["channels"] if c["release_state"] == "disabled"],
            state["disabled"],
        )
        self.assertFalse(index["remaining_blockers"]["rc_or_stable_release_created"])
        self.assertEqual(
            0, index["upstream_main_precheck"]["new_upstream_commits_to_merge"],
            "upstream/main 预检记录须反映当时真实未合并提交数",
        )


if __name__ == "__main__":
    unittest.main()
