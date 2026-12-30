"""桌面版 CLI；采集、来源和历史均通过桌面应用 Module。"""
import argparse
import json
import logging
import os
import sys
import threading
import time
from pathlib import Path

from . import paths
from .application import DesktopApplication
from .redaction import SecretRedactionFilter
from .utils.system import tray_dependency_diagnostics


def load_config(config_path: str) -> dict:
    """保留旧配置读取入口，格式判断与桌面 Module 一致。"""
    return DesktopApplication(config_file=config_path).load_config()


def setup_logging(config: dict, data_home=None, application=None):
    """配置日志。"""
    log_config = config.get("logging", {})
    level = getattr(logging, log_config.get("level", "INFO").upper())
    log_file = log_config.get("file")
    handlers = [logging.StreamHandler()]
    if log_file:
        if application is not None:
            log_file = application.resolve_log_file(log_file)
        else:
            log_file = Path(log_file)
            if not log_file.is_absolute():
                home = Path(data_home).expanduser().resolve() if data_home is not None else paths.runtime_home()
                log_file = home / log_file
        log_file.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.FileHandler(log_file, encoding="utf-8"))
    if application is not None:
        for handler in handlers:
            handler.addFilter(SecretRedactionFilter(application.redact_sensitive))
    logging.basicConfig(
        level=level,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        handlers=handlers,
    )


def _parser():
    parser = argparse.ArgumentParser(description="招标信息监控系统桌面版 CLI")
    parser.add_argument(
        "--config", "-c", default=None,
        help="配置文件路径（默认：实际数据目录下 config/config.yaml）",
    )
    parser.add_argument("--crawl-once", action="store_true", help="使用启动时的配置快照执行一次采集")
    parser.add_argument("--test-email", action="store_true", help="明确验证真实邮件渠道；必须与 --yes 合用")
    parser.add_argument("--add-source", nargs=2, metavar=("名称", "URL"), help="登记一个自定义公开来源")
    parser.add_argument("--history", action="store_true", help="查看本机历史结果及 AI 判定")
    parser.add_argument(
        "--notification-channels", action="store_true",
        help="只读列出通知渠道能力、验证时间、脱敏证据、启用和发布状态",
    )
    parser.add_argument(
        "--history-ai-state", choices=("relevant", "rejected", "pending", "none"),
        help="与 --history 合用：只查看 AI 相关、已筛除、待复核或无 AI 判定公告",
    )
    parser.add_argument("--correct-ai", metavar="公告URL", help="将一条已筛除公告纠正为 AI 相关；遵循通知开关和账本")
    parser.add_argument("--retry-ai", action="store_true", help="显式执行一轮可停止的待复核重试；不循环到成功")
    parser.add_argument("--migrate-ai-review", action="store_true", help="备份并迁移旧 AI 待复核记录；过去未入库筛除不可恢复")
    parser.add_argument("--data-paths", action="store_true", help="显示实际数据目录、配置、数据库和日志路径")
    parser.add_argument("--build-info", action="store_true", help="只读输出当前真实运行版本、通道和提交的 JSON")
    parser.add_argument("--migrate-credentials", action="store_true", help="备份无秘密普通配置并迁移旧版明文凭据")
    parser.add_argument("--migrate-notifications", action="store_true", help="备份并迁移旧通知账本；历史成功最多成为已提交")
    parser.add_argument("--export-diagnostics", metavar="JSON", help="导出遮蔽秘密的诊断；不清理历史公告")
    parser.add_argument("--backup", metavar="ZIP", help="创建并验证不含 Windows 凭据的普通配置和数据库备份")
    parser.add_argument(
        "--prepare-upgrade", action="store_true",
        help="安装器替换程序前自动备份并验证数据；旧安装数据同时受控迁移，不删除旧目录",
    )
    parser.add_argument(
        "--target-installed", action="store_true",
        help="仅与 --prepare-upgrade 合用；便携旧数据在备份后受控迁入安装数据目录",
    )
    parser.add_argument(
        "--upgrade-receipt", metavar="INI",
        help="仅与 --prepare-upgrade 合用；原子写入安装器核验的确切备份回执",
    )
    parser.add_argument("--verify-backup", metavar="ZIP", help="独立验证备份清单、SHA-256、普通配置和 SQLite 完整性")
    parser.add_argument("--restore-backup", metavar="ZIP", help="恢复普通配置和数据库；必须同时传入 --yes")
    parser.add_argument(
        "--delete-all-data", metavar="确认短语",
        help="彻底删除选定桌面数据目录；确认短语必须是：彻底删除桌面数据",
    )
    parser.add_argument(
        "--yes", action="store_true",
        help="明确同意：配合 --test-email、 --migrate-credentials、 --migrate-notifications、 --migrate-ai-review 或 --restore-backup 使用",
    )
    parser.add_argument(
        "--tray-dependencies", action="store_true",
        help="只读报告本进程 pystray/Pillow 实际导入结果，不读取配置或用户数据",
    )
    return parser


def _print_history(application, ai_state=""):
    total, rows = application.query_history(ai_state=ai_state)
    print(f"历史结果共 {total} 条" + (f"，当前显示前 {len(rows)} 条" if total > len(rows) else ""))
    for row in rows:
        print(
            f"{row['title']} | {row['publish_date'] or '未知日期'} | "
            f"{row['source']} | {row['ai_state_label']} | "
            f"{row['ai_reason'] or '无 AI 理由'} | "
            f"{row['notification_state_label']} | {row['url']}"
        )
    return 0


def _print_data_paths(application):
    diagnostics = application.data_diagnostics()
    modes = {"portable": "便携模式", "installed": "安装模式", "explicit": "显式目录"}
    print(f"运行模式：{modes.get(diagnostics['mode'], diagnostics['mode'])}")
    print(f"数据目录：{diagnostics['data_home']}")
    print(f"配置文件：{diagnostics['config_file']}")
    print(f"数据库：{diagnostics['database_file']}")
    print(f"日志文件：{diagnostics['log_file']}")
    if diagnostics["legacy_home"]:
        print(f"旧版数据目录：{diagnostics['legacy_home']}")
    if diagnostics["migration_required"]:
        print(f"状态：{diagnostics['message']}")
    else:
        print("状态：路径选择不会自动移动、复制、覆盖或删除旧数据")


def main(argv=None, application=None):
    args = _parser().parse_args(argv)
    app = application
    try:
        if args.upgrade_receipt is not None and not args.prepare_upgrade:
            raise ValueError("--upgrade-receipt 只能与 --prepare-upgrade 合用")
        if args.target_installed and not args.prepare_upgrade:
            raise ValueError("--target-installed 只能与 --prepare-upgrade 合用")
        ai_actions = [
            args.correct_ai is not None, args.retry_ai, args.migrate_ai_review,
        ]
        if args.history_ai_state and not args.history:
            raise ValueError("--history-ai-state 只能与 --history 合用")
        if any(ai_actions):
            other_actions = (
                args.export_diagnostics is not None, args.backup is not None,
                args.verify_backup is not None, args.restore_backup is not None,
                args.delete_all_data is not None, args.data_paths,
                args.add_source is not None, args.test_email, args.crawl_once,
                args.history, args.migrate_credentials, args.migrate_notifications,
                args.notification_channels, args.tray_dependencies,
                args.build_info, args.prepare_upgrade,
            )
            if sum(ai_actions) != 1 or any(other_actions):
                raise ValueError("AI 纠正、待复核重试和三态迁移必须分别单独执行")
        data_protection_actions = [
            args.export_diagnostics is not None,
            args.backup is not None, args.prepare_upgrade, args.verify_backup is not None,
            args.restore_backup is not None, args.delete_all_data is not None,
        ]
        if args.notification_channels and any((
                args.data_paths, args.add_source, args.test_email, args.crawl_once,
                args.history, args.migrate_credentials, args.migrate_notifications,
                args.correct_ai is not None, args.retry_ai, args.migrate_ai_review,
                args.tray_dependencies, *data_protection_actions)):
            raise ValueError("--notification-channels 是只读状态查询，必须单独执行")
        if any(data_protection_actions) and (
                sum(data_protection_actions) != 1 or any((
                    args.data_paths, args.build_info, args.add_source, args.test_email, args.crawl_once,
                    args.history, args.migrate_credentials, args.tray_dependencies,
                ))):
            raise ValueError("诊断、备份、升级准备、验证、恢复和彻底删除必须分别单独执行，不能与其他操作组合")
        if args.data_paths and any((
                args.add_source, args.test_email, args.crawl_once, args.history,
                args.migrate_credentials, args.tray_dependencies)):
            raise ValueError("--data-paths 是只读诊断，不能与采集、来源、邮件、历史、迁移或托盘诊断同时使用")
        if args.build_info and any((
                args.data_paths, args.add_source, args.test_email, args.crawl_once,
                args.history, args.migrate_credentials, args.tray_dependencies,
                args.migrate_notifications, args.notification_channels,
                args.correct_ai is not None, args.retry_ai, args.migrate_ai_review,
                *data_protection_actions)):
            raise ValueError("--build-info 是只读版本诊断，不能与任何其他操作组合")
        if args.yes and not (
                args.test_email or args.migrate_credentials or args.migrate_notifications
                or args.migrate_ai_review or args.restore_backup):
            raise ValueError(
                "--yes 只能与真实邮件验证、凭据迁移、通知账本迁移、AI 三态迁移或恢复备份合用")
        if args.migrate_notifications and any((
                args.data_paths, args.add_source, args.test_email, args.crawl_once,
                args.history, args.migrate_credentials, args.tray_dependencies,
                *data_protection_actions)):
            raise ValueError("通知账本迁移必须单独执行，不能与其他操作组合")
        if args.migrate_credentials and any((
                args.add_source, args.test_email, args.crawl_once, args.history,
                args.tray_dependencies)):
            raise ValueError("凭据迁移必须单独执行，不能与采集、来源、邮件、历史或托盘诊断组合")
        if args.tray_dependencies:
            if any((args.build_info, args.add_source, args.test_email, args.crawl_once, args.history,
                    args.migrate_credentials, *data_protection_actions)):
                raise ValueError("--tray-dependencies 是只读诊断，不能与其他操作同时使用")
            diagnostics = tray_dependency_diagnostics()
            print(json.dumps(diagnostics, ensure_ascii=False))
            return 0 if diagnostics["importable"] else 3
        if app is None:
            if args.target_installed:
                os.environ["BIDMONITOR_DESKTOP_MODE"] = "installed"
            config_file = args.config if args.config is not None else paths.cli_config_path()
            app = DesktopApplication(config_file=config_file)
        if args.build_info:
            print(json.dumps(app.version_info(), ensure_ascii=False))
            return 0
        if args.data_paths:
            _print_data_paths(app)
            return 0
        if args.notification_channels:
            status = app.notification_channels()
            print(status["summary"])
            release_labels = {"verified": "已验证", "unverified": "未验证", "disabled": "禁用"}
            for channel in status["channels"]:
                print(
                    f"{channel['label']} | 发布状态：{release_labels[channel['release_state']]} | "
                    f"启用状态：{channel['enabled_label']} | "
                    f"验证时间：{channel['verified_at'] or '无'} | "
                    f"证据：{channel['evidence']['summary']} | {channel['support_statement']}"
                )
            return 0

        if args.migrate_ai_review:
            result = app.migrate_ai_review_states(confirmed=args.yes)
            if result["status"] == "confirmation_required":
                print(result["message"] + " 确认后请同时传入 --yes。", file=sys.stderr)
                return 2
            print(result.get("message", "当前 AI 公告与待复核记录无需迁移"))
            if result.get("backup_file"):
                print(f"迁移前 SQLite 备份：{result['backup_file']}")
            return 0
        if args.correct_ai is not None:
            result = app.correct_ai_rejection(args.correct_ai)
            print(
                f"AI 相关公告：{result['url']}；状态：{result['status']}；"
                f"通知请求 {result['notification_request_count']} 次")
            return 0
        if args.retry_ai:
            result = app.retry_ai_pending()
            print(
                f"待复核重试：尝试 {result['attempted']} 条，相关 {result['relevant']} 条，"
                f"筛除 {result['rejected']} 条，仍待复核 {result['pending']} 条；"
                f"通知请求 {result.get('notification_request_count', 0)} 次")
            return 0 if not result["stopped"] else 3

        if args.export_diagnostics is not None:
            destination = app.export_diagnostics(args.export_diagnostics)
            print(f"诊断已导出并遮蔽秘密：{destination}；未自动清理历史公告。")
            return 0
        if args.prepare_upgrade:
            result = app.prepare_upgrade(receipt_file=args.upgrade_receipt)
            print(json.dumps(result, ensure_ascii=False))
            return 0

        if args.backup is not None:
            result = app.create_backup(args.backup)
            print(f"备份已创建并验证：{result['backup_file']}")
            print("备份不含 Windows 凭据或认证材料；恢复后需要重新授权秘密。")
            return 0
        if args.verify_backup is not None:
            result = app.verify_backup(args.verify_backup)
            notice = (f"；公告 {result['database']['notice_count']} 条"
                      if result.get("database") else "")
            print(
                f"备份有效：{result['backup_file']}{notice}；"
                "不含 Windows 凭据，恢复后需重新授权秘密。"
            )
            return 0
        if args.restore_backup is not None:
            result = app.restore_backup(args.restore_backup, confirmed=args.yes)
            if result["status"] == "confirmation_required":
                print(result["message"] + " 确认后请同时传入 --yes。", file=sys.stderr)
                return 2
            print(result["message"])
            return 0
        if args.delete_all_data is not None:
            result = app.delete_all_data(confirmation=args.delete_all_data)
            if result["status"] == "confirmation_required":
                print(result["message"], file=sys.stderr)
                print(
                    f"如确认仅彻底删除 {result['data_home']}，请使用确认短语："
                    + result["required_confirmation"], file=sys.stderr,
                )
                return 2
            print(result["message"])
            return 0

        if args.migrate_credentials:
            result = app.migrate_legacy_credentials(consent=args.yes)
            if result["status"] == "consent_required":
                print(result["message"] + " 确认后请同时传入 --yes。", file=sys.stderr)
                return 2
            print(result.get("message", "没有需要迁移的旧明文凭据"))
            if result.get("backup_file"):
                print(f"无秘密普通配置备份：{result['backup_file']}")
            return 0

        if args.migrate_notifications:
            result = app.migrate_notification_ledger(confirmed=args.yes)
            if result["status"] == "confirmation_required":
                print(result["message"] + " 确认后请同时传入 --yes。", file=sys.stderr)
                return 2
            print(result.get("message", "当前通知账本无需迁移"))
            if result.get("backup_file"):
                print(f"迁移前 SQLite 备份：{result['backup_file']}")
            return 0

        if args.add_source:
            name, url = args.add_source
            app.register_source(name, url)
            print(f"已登记来源：{name} | {url}")

        if args.test_email:
            config = app.load_config()
            setup_logging(config, app.home, application=app)
            email_config = config.get("email")
            if not email_config:
                print("错误：尚未配置邮件参数", file=sys.stderr)
                return 1
            result = app.test_notification("email", email_config, consent=args.yes)
            if result["status"] == "consent_required":
                print(result["message"] + " 确认后请同时传入 --yes。", file=sys.stderr)
                return 2
            print(result["message"])
            if not result["ok"]:
                return 1

        if args.crawl_once:
            config = app.load_config()
            setup_logging(config, app.home, application=app)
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
            return _print_history(app, args.history_ai_state or "")

        if not any((args.add_source, args.test_email, args.crawl_once, args.history)):
            config = app.load_config()
            setup_logging(config, app.home, application=app)
            snapshot = app.snapshot(config)
            configuration_error = app.validate_run(snapshot)
            if configuration_error:
                print(app.source_status()["summary"])
                print(configuration_error["source_error"], file=sys.stderr)
                return 2
            schedule_config = config.get("schedule", {})
            if not isinstance(schedule_config, dict):
                schedule_config = {}
            interval_minutes = schedule_config.get("interval_minutes", snapshot.interval)
            run_immediately = schedule_config.get("run_immediately", True)
            finished = threading.Event()
            run_results = []

            def on_result(result):
                run_results.append(result)
                if result.get("source_error"):
                    print(result["source_error"], file=sys.stderr)

            logging.getLogger("main").info("定时监控已启动，按 Ctrl+C 停止")
            started = False
            try:
                app.start_monitoring(
                    snapshot,
                    result_callback=on_result,
                    finished_callback=finished.set,
                    interval_minutes=interval_minutes,
                    run_immediately=run_immediately,
                )
                started = True
                # Short timed waits stay interruptible by Ctrl+C on Windows as well.
                while not finished.wait(0.1):
                    pass
            except KeyboardInterrupt:
                logging.getLogger("main").info("收到停止信号，正在停止定时监控")
            finally:
                app.stop()
                if started:
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline and not finished.wait(0.05):
                        pass
            if run_results and not run_results[-1].get("stopped"):
                last_result = run_results[-1]
                if last_result.get("error_code") == "MONITOR_RUNTIME_ERROR":
                    return 1
                if last_result.get("source_error"):
                    return 2
        return 0
    except (OSError, ValueError, TypeError, RuntimeError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1
    finally:
        if app is not None:
            app.close()


if __name__ == "__main__":
    raise SystemExit(main())
