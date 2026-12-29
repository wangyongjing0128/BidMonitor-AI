"""桌面应用 Module：GUI、CLI 与自动化测试共用的业务 Interface。"""
import copy
import json
import threading
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

import yaml

from .history import History
from .monitor_core import MonitorCore
from .notifier.service import NotificationService
from .storage.storage import Storage


@dataclass(frozen=True)
class RunSnapshot:
    """一次运行独占的配置快照；调用者后续修改不会影响本轮运行。"""

    _config: dict
    legacy_email_enabled: bool = False

    @classmethod
    def capture(cls, config, legacy_email_enabled=False):
        return cls(copy.deepcopy(config), legacy_email_enabled)

    @property
    def interval(self):
        return int(self._config.get("interval", 20))

    def config(self):
        return copy.deepcopy(self._config)


class DesktopApplication:
    """通过一个小型 Interface 组合配置、采集、存储、历史和通知。"""

    def __init__(self, home=None, config_file=None, database_file=None,
                 crawler_factory=None, notification_factory=NotificationService):
        from . import paths

        self.home = Path(home).expanduser().resolve() if home is not None else paths.runtime_home()
        self.config_file = Path(config_file) if config_file is not None else self.home / "user_config.json"
        self.database_file = Path(database_file) if database_file is not None else self.home / "data" / "bids.db"
        self._crawler_factory = crawler_factory
        self._notification_factory = notification_factory
        self._state_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._running = False

    @property
    def _yaml_config(self):
        return self.config_file.suffix.lower() in (".yaml", ".yml")

    def load_config(self):
        if not self.config_file.exists():
            return {}
        with self.config_file.open("r", encoding="utf-8") as stream:
            return (yaml.safe_load(stream) if self._yaml_config else json.load(stream)) or {}

    def save_config(self, config):
        self.config_file.parent.mkdir(parents=True, exist_ok=True)
        with self.config_file.open("w", encoding="utf-8") as stream:
            if self._yaml_config:
                yaml.safe_dump(config, stream, allow_unicode=True, sort_keys=False)
            else:
                json.dump(config, stream, ensure_ascii=False, indent=2)
        return copy.deepcopy(config)

    @staticmethod
    def _validate_source(name, url):
        name = str(name or "").strip()
        url = str(url or "").strip()
        parsed = urlsplit(url)
        if not name:
            raise ValueError("来源名称不能为空")
        if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
            raise ValueError("列表页 URL 无效，请填写完整的 http:// 或 https:// 地址")
        return name, url

    def register_source(self, name, url):
        name, url = self._validate_source(name, url)
        config = self.load_config()
        if not config:
            config = {
                "keywords": {"include": ["无人机"], "exclude": []}
                if self._yaml_config else "无人机",
                "crawler": {"enabled_sites": [], "use_selenium": False},
                "custom_sites": [],
            }
        sources = copy.deepcopy(config.get("custom_sites", []))
        if any(str(site.get("url", "")).strip() == url for site in sources if isinstance(site, dict)):
            raise ValueError("该来源 URL 已登记")
        sources.append({"name": name, "url": url})
        config["custom_sites"] = sources
        return self.save_config(config)

    def save_sources(self, enabled_sites, custom_sites):
        """保存 GUI 的整组来源；与 CLI 共用名称、URL 和重复校验。"""
        sources = []
        seen_urls = set()
        for site in copy.deepcopy(custom_sites or []):
            if not isinstance(site, dict):
                raise ValueError("来源配置格式错误，请重新添加")
            name, url = self._validate_source(site.get("name"), site.get("url"))
            if url in seen_urls:
                raise ValueError("该来源 URL 已登记")
            seen_urls.add(url)
            site["name"], site["url"] = name, url
            sources.append(site)
        config = self.load_config()
        if not config:
            config = {
                "keywords": {"include": ["无人机"], "exclude": []}
                if self._yaml_config else "无人机",
                "crawler": {"enabled_sites": [], "use_selenium": False},
                "custom_sites": [],
            }
        config["enabled_sites"] = list(dict.fromkeys(
            str(site) for site in (enabled_sites or [])))
        config["custom_sites"] = sources
        return self.save_config(config)

    def snapshot(self, config=None):
        config = copy.deepcopy(self.load_config() if config is None else config)
        keyword_config = config.get("keywords", {})
        legacy_email_enabled = isinstance(keyword_config, dict) and isinstance(config.get("email"), dict)
        if isinstance(keyword_config, dict):
            config["keywords"] = keyword_config.get("include", [])
            config["exclude"] = config.get("exclude", keyword_config.get("exclude", []))
        for key in ("keywords", "exclude", "must_contain"):
            config[key] = self._words(config.get(key, ""))
        crawler_config = config.get("crawler", {})
        config["enabled_sites"] = config.get(
            "enabled_sites", crawler_config.get("enabled_sites", []))
        config["use_selenium"] = config.get(
            "use_selenium", crawler_config.get("use_selenium", False))
        return RunSnapshot.capture(config, legacy_email_enabled)

    def run_once(self, snapshot, progress_callback=None, log_callback=None, stop_event=None):
        if not isinstance(snapshot, RunSnapshot):
            raise TypeError("run_once 需要 snapshot() 创建的运行配置快照")
        with self._state_lock:
            if self._running:
                raise RuntimeError("已有采集任务正在运行")
            self._running = True
            # GUI 在启动请求时创建令牌；即使用户在线程进入本方法前停止，
            # 该令牌也不会被新 Event 覆盖。无令牌的独立运行仍可在 idle stop 后开始。
            self._stop_event = stop_event if stop_event is not None else threading.Event()
            stop_event = self._stop_event
        storage = None
        try:
            storage = Storage(self.database_file)
            config = snapshot.config()
            keywords = self._words(config.get("keywords", ""))
            exclude = self._words(config.get("exclude", ""))
            must_contain = self._words(config.get("must_contain", ""))
            core_config = copy.deepcopy(config)
            crawler_config = copy.deepcopy(core_config.get("crawler", {}))
            crawler_config["enabled_sites"] = list(config.get("enabled_sites", []))
            crawler_config["use_selenium"] = bool(config.get("use_selenium", False))
            core_config["crawler"] = crawler_config
            legacy_email = config.get("email") if snapshot.legacy_email_enabled else None
            core = MonitorCore(
                keywords=keywords,
                exclude_keywords=exclude,
                must_contain_keywords=must_contain,
                notify_method="email" if legacy_email else None,
                email=legacy_email.get("receiver", "") if legacy_email else "",
                email_config=legacy_email,
                log_callback=log_callback,
                ai_config=config.get("ai"),
                storage=storage,
                config=core_config,
                crawler_factory=self._crawler_factory,
            )
            result = core.run_once(
                progress_callback=progress_callback,
                stop_event=stop_event,
            )
            if not stop_event.is_set() and not legacy_email:
                self._notification_factory(storage, log_callback).send_pending(config, stop_event)
            result["stopped"] = stop_event.is_set()
            return result
        finally:
            if storage is not None:
                storage.close()
            with self._state_lock:
                self._running = False

    def stop(self):
        with self._state_lock:
            self._stop_event.set()

    def history_sources(self):
        return History(self.database_file).sources()

    def query_history(self, **filters):
        return History(self.database_file).query(**filters)

    def export_history(self, path, **filters):
        return History(self.database_file).export(path, **filters)

    def clear_history(self):
        with self._state_lock:
            if self._running:
                raise RuntimeError("请先停止采集，再清除历史")
        storage = Storage(self.database_file)
        try:
            storage.clear_all()
        finally:
            storage.close()

    def close(self):
        self.stop()

    @staticmethod
    def _words(value):
        if isinstance(value, str):
            return [word.strip() for word in value.replace("，", ",").split(",") if word.strip()]
        return [str(word).strip() for word in (value or []) if str(word).strip()]
