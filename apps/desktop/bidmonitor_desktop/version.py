"""桌面版唯一版本来源；开发标识和提交由同一构建身份派生。"""
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


VERSION = "1.8.0"
RELEASE_CHANNEL = "development"  # development、release-candidate 或 stable
RELEASE_CANDIDATE = 1
PRODUCT_TITLE = "招标信息监控系统"

_VERSION_PATTERN = re.compile(
    r"^[vV]?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def _version_parts(value):
    if not isinstance(value, str):
        raise ValueError("版本必须是字符串")
    match = _VERSION_PATTERN.fullmatch(value.strip())
    if not match:
        raise ValueError(f"无法识别语义化版本：{value!r}")
    core = tuple(int(part) for part in match.groups()[:3])
    prerelease = match.group(4)
    normalized = ".".join(str(part) for part in core)
    if prerelease:
        normalized += f"-{prerelease}"
    return normalized, core, prerelease


def normalize_version(value):
    return _version_parts(value)[0]


def is_newer_version(candidate, current):
    """按 SemVer 比较核心版本和预发布标识，构建元数据不参与先后。"""
    _, candidate_core, candidate_pre = _version_parts(candidate)
    _, current_core, current_pre = _version_parts(current)
    if candidate_core != current_core:
        return candidate_core > current_core
    if candidate_pre is None or current_pre is None:
        return candidate_pre is None and current_pre is not None
    if candidate_pre == current_pre:
        return False
    candidate_identifiers = candidate_pre.split(".")
    current_identifiers = current_pre.split(".")
    for left, right in zip(candidate_identifiers, current_identifiers):
        if left == right:
            continue
        if left.isdigit() and right.isdigit():
            return int(left) > int(right)
        if left.isdigit() != right.isdigit():
            return not left.isdigit()
        return left > right
    return len(candidate_identifiers) > len(current_identifiers)


@dataclass(frozen=True)
class BuildVersion:
    """一次源码或冻结构建的版本身份；提交只读发现，不访问网络。"""

    commit: str = ""
    development: Optional[bool] = None
    channel: Optional[str] = None
    candidate: Optional[int] = None
    base_version: Optional[str] = None

    def __post_init__(self):
        if not isinstance(self.commit, str):
            raise ValueError("构建提交必须是完整的 40 位 Git SHA")
        self_commit = self.commit.lower()
        if self_commit and not re.fullmatch(r"[0-9a-f]{40}", self_commit):
            raise ValueError("构建提交必须是完整的 40 位 Git SHA")
        object.__setattr__(self, "commit", self_commit)

        channel = self.channel
        if channel is None:
            if self.development is None:
                channel = RELEASE_CHANNEL
            else:
                if not isinstance(self.development, bool):
                    raise ValueError("development 必须是布尔值")
                channel = "development" if self.development else "stable"
        if channel not in ("development", "release-candidate", "stable"):
            raise ValueError("发布通道仅支持 development、release-candidate 或 stable")
        expected_development = channel == "development"
        if self.development is not None and self.development != expected_development:
            raise ValueError("development 与发布通道不一致")
        candidate = self.candidate
        if channel == "release-candidate":
            candidate = RELEASE_CANDIDATE if candidate is None else candidate
            if type(candidate) is not int or candidate < 1:
                raise ValueError("Release Candidate 序号必须是正整数")
        elif candidate is not None:
            raise ValueError("只有 Release Candidate 可以设置候选序号")
        object.__setattr__(self, "development", expected_development)
        object.__setattr__(self, "channel", channel)
        object.__setattr__(self, "candidate", candidate)
        base_version = VERSION if self.base_version is None else self.base_version
        if not isinstance(base_version, str):
            raise ValueError("受控构建基础版本必须是数字语义化版本")
        normalized, _core, prerelease = _version_parts(base_version)
        if prerelease is not None or normalized != base_version:
            raise ValueError("基础版本只允许 x.y.z；开发/RC 通道由 RELEASE_CHANNEL 单独派生")
        object.__setattr__(self, "base_version", normalized)

    @property
    def display_version(self):
        if self.channel == "development":
            return self.base_version + "-dev"
        if self.channel == "release-candidate":
            return f"{self.base_version}-rc.{self.candidate}"
        return self.base_version

    @property
    def release_channel(self):
        return self.channel

    def as_dict(self):
        window_title = f"{PRODUCT_TITLE} · {self.display_version}"
        if self.development:
            window_title += f" · 开发构建 · {self.commit or '提交未知'}"
        elif self.channel == "release-candidate":
            window_title += f" · Release Candidate {self.candidate}"
        return {
            "version": self.base_version,
            "display_version": self.display_version,
            "release_channel": self.release_channel,
            "release_candidate": self.candidate,
            "development": self.development,
            "commit": self.commit,
            "window_title": window_title,
        }

    @classmethod
    def current(cls):
        if getattr(sys, "frozen", False):
            build_info = Path(sys.executable).resolve().with_name("BUILD-INFO.json")
            try:
                metadata = json.loads(build_info.read_text(encoding="utf-8"))
                if not isinstance(metadata, dict):
                    raise ValueError("BUILD-INFO.json 必须是对象")
                return cls(
                    commit=metadata.get("commit", ""),
                    channel=metadata.get("release_channel"),
                    candidate=metadata.get("release_candidate"),
                    base_version=metadata.get("base_version", VERSION),
                )
            except (OSError, ValueError, TypeError):
                # 损坏或缺失的旁置元数据不能伪造提交；包核验会拒绝这种产物。
                return cls()
        root = Path(__file__).resolve().parents[3]
        try:
            completed = subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=root,
                capture_output=True, text=True, encoding="ascii", timeout=5,
            )
            commit = completed.stdout.strip() if completed.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            commit = ""
        return cls(commit=commit)
