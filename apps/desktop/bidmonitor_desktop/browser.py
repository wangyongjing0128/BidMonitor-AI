"""可选浏览器采集的系统 Chrome 边界；普通 HTTP 采集不依赖此模块能力。"""
import importlib.util
import os
from pathlib import Path
import shutil
import webbrowser


CHROME_DOWNLOAD_URL = "https://www.google.cn/chrome/"


class SystemChromeAdapter:
    """检测用户已安装的系统 Chrome；不下载或捆绑 Chromium。"""

    def __init__(self, opener=None):
        self._opener = opener or webbrowser.open

    @staticmethod
    def _chrome_path():
        candidates = []
        for environment, suffix in (
            ("PROGRAMFILES", r"Google\Chrome\Application\chrome.exe"),
            ("PROGRAMFILES(X86)", r"Google\Chrome\Application\chrome.exe"),
            ("LOCALAPPDATA", r"Google\Chrome\Application\chrome.exe"),
        ):
            base = os.environ.get(environment)
            if base:
                candidates.append(Path(base) / suffix)
        candidates.append(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe")
        for path in candidates:
            if path.is_file():
                return str(path)
        # 不把名称含糊的其他 "chrome" 可执行文件认定为 Google Chrome。
        for executable in ("google-chrome", "google-chrome-stable"):
            path = shutil.which(executable)
            if path:
                return path
        return None

    @staticmethod
    def _selenium_available():
        return all(importlib.util.find_spec(module) is not None
                   for module in ("selenium", "webdriver_manager"))

    def detect(self):
        chrome_path = self._chrome_path()
        selenium_available = self._selenium_available()
        if not chrome_path:
            code = "NO_CHROME"
            message = (
                "未检测到系统 Google Chrome。浏览器采集需要您安装的系统 Chrome；"
                "普通采集无需 Chrome。只有您同意后才会打开官方下载页面。"
            )
        elif not selenium_available:
            code = "NO_LIB"
            message = "已检测到系统 Chrome，但缺少 Selenium/webdriver-manager；普通采集不受影响。"
        else:
            code = "OK"
            message = "已检测到系统 Chrome；浏览器启动仍需实际测试，来源不会因此被标记为已验证。"
        return {
            "available": bool(chrome_path and selenium_available),
            "system_chrome_installed": bool(chrome_path),
            "chrome_path": chrome_path,
            "selenium_available": selenium_available,
            "code": code,
            "message": message,
            "download_url": CHROME_DOWNLOAD_URL,
        }

    def open_download_page(self):
        return bool(self._opener(CHROME_DOWNLOAD_URL))
