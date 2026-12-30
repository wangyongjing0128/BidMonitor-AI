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
                "Windows Server 2025", "不是 Windows 10/11", "不能替代", "--prerelease",
                "10 项资产", "11 个文件"):
            self.assertIn(contract, notes)

    def test_smartscreen_and_mit_assets_have_actionable_unambiguous_text(self):
        smartscreen = self.read("SMARTSCREEN.md")
        for contract in (
                "未知发布者", "未购买商业代码签名证书", "Get-FileHash", "SHA256SUMS.txt",
                "不要运行", "自签名证书", "if ($line -match", "--tag", "--commit"):
            self.assertIn(contract, smartscreen)
        self.assertNotIn("-notmatch", smartscreen)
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
        # 发布/上游状态是点时间记录，不作永久布尔值断言；只断言类型和逻辑一致性。
        blockers = index["remaining_blockers"]
        self.assertIs(type(blockers["rc_or_stable_release_created"]), bool)
        self.assertIsInstance(blockers["open_issues"], list)
        precheck = index["upstream_main_precheck"]
        self.assertRegex(precheck["upstream_main_sha"], r"^[0-9a-f]{40}$")
        self.assertIs(type(precheck["already_ancestor_of_issue15_start_head"]), bool)
        if precheck["already_ancestor_of_issue15_start_head"]:
            self.assertEqual(0, precheck["new_upstream_commits_to_merge"])

    def test_issue15_acceptance_doc_states_asset_count_and_screenshot_uniqueness_honestly(self):
        acceptance = (ROOT / "apps/desktop/docs/acceptance/issue-15.md").read_text(encoding="utf-8")
        self.assertIn("10 项资产", acceptance)
        self.assertNotIn("11 项资产", acceptance)
        for contract in (
                "22 个唯一内容哈希", "3 个唯一内容哈希", "4 个唯一内容哈希",
                "04-tray-disappeared-window-restored.png", "字节相同", "GitHub Environment"):
            self.assertIn(contract, acceptance)

    def test_minimal_deployment_doc_byte_total_matches_real_files(self):
        from apps.desktop.packaging.release import canonical_document_bytes

        doc_files = [
            RELEASE_DOCS / "USER-GUIDE.zh-CN.md",
            RELEASE_DOCS / "RELEASE-NOTES.md",
            RELEASE_DOCS / "SMARTSCREEN.md",
            ROOT / "LICENSE",
        ]
        # Canonical LF bytes are what release.py finalize writes on every OS.
        lf_total = sum(len(canonical_document_bytes(path)) for path in doc_files)
        independent_lf_total = sum(len(path.read_bytes().replace(b"\r\n", b"\n")) for path in doc_files)
        self.assertEqual(independent_lf_total, lf_total)
        acceptance = (ROOT / "apps/desktop/docs/acceptance/issue-15.md").read_text(encoding="utf-8")
        self.assertIn(f"{lf_total:,} 字节", acceptance)
        breakdown = " + ".join(f"{len(canonical_document_bytes(path)):,}" for path in doc_files)
        self.assertIn(breakdown, acceptance)

    def test_gitattributes_forces_lf_eol_for_all_release_document_sources(self):
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        for rule in (
                "/LICENSE text eol=lf",
                "apps/desktop/docs/release/*.md text eol=lf",
                "apps/desktop/packaging/LICENSE.txt text eol=lf"):
            self.assertIn(rule, attrs)

    def test_user_guide_cli_flags_exist_in_desktop_cli_parser(self):
        import os
        import re
        import subprocess
        import sys

        guide = self.read("USER-GUIDE.zh-CN.md")
        exe_blocks = [
            block for block in re.findall(r"```powershell\n(.*?)```", guide, flags=re.S)
            if "BidMonitorDesktop.exe" in block or "$exe" in block
        ]
        self.assertTrue(exe_blocks)
        environment = os.environ.copy()
        environment.update({"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
        completed = subprocess.run(
            [sys.executable, "-m", "apps.desktop.bidmonitor_desktop.main", "--help"],
            cwd=ROOT, env=environment, capture_output=True, text=True,
            encoding="utf-8", timeout=20,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        for block in exe_blocks:
            for flag in set(re.findall(r"--[a-z][a-z0-9-]*", block)):
                self.assertIn(flag, completed.stdout, flag)


if __name__ == "__main__":
    unittest.main()
