"""桌面版唯一版本来源；开发标识和提交由同一构建身份派生。"""
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


VERSION = "1.8.0"
RELEASE_CHANNEL = "development"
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
    development: bool = RELEASE_CHANNEL == "development"

    def __post_init__(self):
        if not isinstance(self.commit, str):
            raise ValueError("构建提交必须是完整的 40 位 Git SHA")
        self_commit = self.commit.lower()
        if self_commit and not re.fullmatch(r"[0-9a-f]{40}", self_commit):
            raise ValueError("构建提交必须是完整的 40 位 Git SHA")
        object.__setattr__(self, "commit", self_commit)

    @property
    def display_version(self):
        return VERSION + ("-dev" if self.development else "")

    @property
    def release_channel(self):
        return "development" if self.development else "stable"

    def as_dict(self):
        window_title = f"{PRODUCT_TITLE} · {self.display_version}"
        if self.development:
            window_title += f" · 开发构建 · {self.commit or '提交未知'}"
        return {
            "version": VERSION,
            "display_version": self.display_version,
            "release_channel": self.release_channel,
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
                    development=metadata.get("release_channel") == "development",
                )
            except (OSError, ValueError, TypeError):
                # 损坏或缺失的旁置元数据不能伪造提交；包核验会拒绝这种产物。
                return cls(development=RELEASE_CHANNEL == "development")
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
