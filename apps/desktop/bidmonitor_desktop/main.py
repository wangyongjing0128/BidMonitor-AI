"""桌面版 CLI；采集、来源和历史均通过桌面应用 Module。"""
import argparse
import logging
import sys
from pathlib import Path

from . import paths
from .application import DesktopApplication
from .notifier.email import EmailNotifier
from .scheduler.runner import Scheduler


def load_config(config_path: str) -> dict:
    """保留旧配置读取入口，格式判断与桌面 Module 一致。"""
    return DesktopApplication(config_file=config_path).load_config()


def setup_logging(config: dict):
    """配置日志。"""
    log_config = config.get("logging", {})
    level = getattr(logging, log_config.get("level", "INFO").upper())
    log_file = log_config.get("file")
    handlers = [logging.StreamHandler()]
    if log_file:
        log_file = Path(log_file)
        if not log_file.is_absolute():
            log_file = paths.runtime_home() / log_file
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )


def _parser():
    parser = argparse.ArgumentParser(description="招标信息监控系统桌面版 CLI")
    parser.add_argument(
        "--config", "-c", default=str(paths.runtime_home() / "config" / "config.yaml"),
        help="配置文件路径（默认：config/config.yaml）",
    )
    parser.add_argument("--crawl-once", action="store_true", help="使用启动时的配置快照执行一次采集")
    parser.add_argument("--test-email", action="store_true", help="发送测试邮件")
    parser.add_argument("--add-source", nargs=2, metavar=("名称", "URL"), help="登记一个自定义公开来源")
    parser.add_argument("--history", action="store_true", help="查看本机历史结果")
    return parser


def _print_history(application):
    total, rows = application.query_history()
    print(f"历史结果共 {total} 条" + (f"，当前显示前 {len(rows)} 条" if total > len(rows) else ""))
    for row in rows:
        print(
            f"{row['title']} | {row['publish_date'] or '未知日期'} | "
            f"{row['source']} | {row['url']}"
        )
    return 0


def main(argv=None, application=None):
    args = _parser().parse_args(argv)
    app = application or DesktopApplication(config_file=args.config)
    try:
        if args.add_source:
            name, url = args.add_source
            app.register_source(name, url)
            print(f"已登记来源：{name} | {url}")

        if args.test_email:
            config = app.load_config()
            setup_logging(config)
            email_config = config.get("email")
            if not email_config:
                print("错误：尚未配置邮件参数", file=sys.stderr)
                return 1
            success = EmailNotifier(email_config).send_test()
            print("测试邮件请求已完成" if success else "测试邮件发送失败")
            if not success:
                return 1

        if args.crawl_once:
            config = app.load_config()
            setup_logging(config)
            result = app.run_once(app.snapshot(config))
            print(f"本次新增 {result['new_count']} 条；本次初始化采集器 {result['total_crawlers']} 个")
            source_status = app.source_status()
            print(source_status["summary"])
            for source in source_status["sources"]:
                if source["last_attempt_at"]:
                    print(f"来源状态：{source['name']} | {source['message']}")
            if result.get("source_error"):
                print(result["source_error"], file=sys.stderr)
                return 2
            for site in result.get("failed_sites", []):
                label = "部分采集" if site.get("status") in ("partial", "partial_load") else "来源失败"
                print(f"{label}：{site['name']}：{site['error']}", file=sys.stderr)
            if result.get("stopped"):
                print("采集已停止")
            elif result.get("failed_sites"):
                return 1

        if args.history:
            return _print_history(app)

        if not any((args.add_source, args.test_email, args.crawl_once, args.history)):
            config = app.load_config()
            setup_logging(config)
            snapshot = app.snapshot(config)
            configuration_error = app.validate_run(snapshot)
            if configuration_error:
                print(app.source_status()["summary"])
                print(configuration_error["source_error"], file=sys.stderr)
                return 2
            schedule_config = config.get("schedule", {})
            scheduler = Scheduler(
                interval_minutes=schedule_config.get("interval_minutes", snapshot.interval),
                run_immediately=schedule_config.get("run_immediately", True),
            )
            logging.getLogger("main").info("定时监控已启动，按 Ctrl+C 停止")
            try:
                scheduler.start(lambda: app.run_once(snapshot))
            finally:
                app.stop()
        return 0
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1
    finally:
        app.close()


if __name__ == "__main__":
    raise SystemExit(main())
