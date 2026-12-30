"""将用户确认的 v1.8.0 / v1.8.0-rc.N 标签绑定到唯一构建身份。"""
import re
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from apps.desktop.bidmonitor_desktop import version as version_module
from apps.desktop.bidmonitor_desktop.version import BuildVersion


class ReleaseTagError(ValueError):
    pass


def identity_for_tag(tag, commit):
    """只接受当前基础版本的正式或 RC 标签；开发标签不是发布输入。"""
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-fA-F]{40}", commit):
        raise ReleaseTagError("发布提交必须是完整的 40 位 Git SHA")
    if not isinstance(tag, str):
        raise ReleaseTagError("发布标签必须是字符串")
    base_version = version_module.VERSION
    if tag == f"v{base_version}":
        build = BuildVersion(commit=commit, channel="stable", base_version=base_version)
        prerelease = False
    else:
        match = re.fullmatch(rf"v{re.escape(base_version)}-rc\.([1-9][0-9]*)", tag)
        if match is None:
            raise ReleaseTagError(
                f"发布标签只允许 v{base_version} 或 v{base_version}-rc.N（N 为正整数）：{tag!r}"
            )
        candidate = int(match.group(1))
        build = BuildVersion(
            commit=commit, channel="release-candidate", candidate=candidate,
            base_version=base_version,
        )
        prerelease = True
    return {
        "status": "passed",
        "tag": tag,
        "version": build.display_version,
        "base_version": build.base_version,
        "release_channel": build.release_channel,
        "release_candidate": build.candidate,
        "prerelease": prerelease,
        "formal_release": build.release_channel == "stable",
        "commit": build.commit,
        "window_title": build.as_dict()["window_title"],
        "build": build,
    }


def validate_release_tag_for_build(release_tag, build):
    """核验标签与 BuildVersion 一致：开发不绑标签；RC/正式精确匹配版本、RC 序号与基础版本。"""
    if build.release_channel == "development":
        if release_tag is not None:
            raise ReleaseTagError("开发构建不得绑定正式发布标签")
        return None
    identity = identity_for_tag(release_tag, build.commit)
    if (identity["base_version"] != build.base_version
            or identity["version"] != build.display_version
            or identity["release_candidate"] != build.candidate):
        raise ReleaseTagError("发布标签与构建版本或 RC 序号不一致")
    return identity


def public_plan(identity):
    return {key: value for key, value in identity.items() if key != "build"}
