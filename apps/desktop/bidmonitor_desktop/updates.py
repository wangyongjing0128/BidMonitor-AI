"""仅由用户主动触发的发布方 Fork Releases Adapter。"""
import http.client
import json
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import unquote, urlsplit


REPOSITORY = "wangyongjing0128/BidMonitor-AI"
LATEST_RELEASE_URL = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASE_PAGE_PREFIX = f"https://github.com/{REPOSITORY}/releases/"


def is_release_url_for_tag(url, raw_tag):
    """只允许固定 Fork 的对应标签页；接受等价的 URL 百分号编码。"""
    if not isinstance(url, str) or not isinstance(raw_tag, str):
        return False
    try:
        parsed = urlsplit(url)
        path = unquote(parsed.path).rstrip("/")
    except ValueError:
        return False
    expected_path = f"/{REPOSITORY}/releases/tag/{raw_tag.strip()}"
    return (
        parsed.scheme == "https" and parsed.netloc == "github.com" and
        not parsed.query and not parsed.fragment and path == expected_path
    )


class UpdateError(RuntimeError):
    """更新 Adapter 的可预期失败基类。"""


class UpdateNetworkError(UpdateError):
    """网络、TLS、超时或 HTTP 请求失败；不等于无新版本。"""


class InvalidReleaseResponse(UpdateError):
    """发布方响应缺少或包含无法信任的字段。"""


class GitHubReleasesAdapter:
    """查询固定 Fork；传输和浏览器可替换，常规测试不访问真实 Releases。"""

    def __init__(self, transport=None, opener=None, timeout=10):
        self._transport = transport or urllib.request.urlopen
        self._opener = opener or webbrowser.open
        self._timeout = timeout

    def fetch_latest_release(self):
        request = urllib.request.Request(
            LATEST_RELEASE_URL,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "BidMonitorDesktop-Update-Check",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        try:
            with self._transport(request, timeout=self._timeout) as response:
                content = response.read(1024 * 1024 + 1)
        except urllib.error.HTTPError as error:
            raise UpdateNetworkError(
                f"发布方 Releases 请求返回 HTTP {error.code}：{error.reason}") from error
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise UpdateNetworkError(str(error)) from error
        if not isinstance(content, bytes):
            raise InvalidReleaseResponse("Release 响应不是字节内容")
        if len(content) > 1024 * 1024:
            raise InvalidReleaseResponse("Release 响应超过 1 MiB 限制")
        try:
            payload = json.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise InvalidReleaseResponse("Release 响应不是有效 UTF-8 JSON") from error
        if not isinstance(payload, dict):
            raise InvalidReleaseResponse("Release 响应不是对象")
        return payload

    def open_release(self, url):
        if not isinstance(url, str) or not url.startswith(RELEASE_PAGE_PREFIX):
            raise InvalidReleaseResponse("拒绝打开非发布方 Fork 的更新地址")
        return bool(self._opener(url, new=2))
