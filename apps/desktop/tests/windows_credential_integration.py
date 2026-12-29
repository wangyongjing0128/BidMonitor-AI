"""Real Windows Credential Manager integration using one unique CI-owned item."""
import argparse
import json
import os
import platform
import sys
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

from apps.desktop.bidmonitor_desktop.credentials import WindowsCredentialStore
from apps.desktop.bidmonitor_desktop.redaction import redact_text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--cleanup-only", action="store_true",
                        help="仅删除当前 CI 命名空间拥有的测试项；必须提供环境命名空间")
    args = parser.parse_args(argv)
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    evidence_path = args.evidence_dir / (
        "windows-credential-cleanup.json" if args.cleanup_only
        else "windows-credential-integration.json")
    unique = uuid.uuid4().hex
    allocated_namespace = os.environ.get("BIDMONITOR_CI_CREDENTIAL_NAMESPACE", "")
    namespace = allocated_namespace or f"BidMonitor/Desktop/CI/Issue7/{unique}"
    if args.cleanup_only and not allocated_namespace:
        raise ValueError("独立清理必须提供本 run 预分配的 CI 凭据命名空间")
    secret_id = "ai.api_key"
    value = f"ci-only-not-a-user-credential-{unique}"
    store = WindowsCredentialStore(namespace)
    evidence = {
        "schema_version": 1,
        "issue": 7,
        "adapter": "WindowsCredentialStore",
        "platform": platform.platform(),
        "python": sys.version,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "isolation": "UUID namespace; only this CI-owned item is read or deleted",
        "mode": "cleanup_only" if args.cleanup_only else "write_read_delete",
        "target_name_recorded": False,
        "secret_recorded": False,
        "operations": {"write": False, "read_back": False, "delete": False, "missing_after_delete": False},
        "status": "running",
    }

    def write_evidence():
        evidence_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")

    exit_code = 1
    try:
        if os.name != "nt":
            raise RuntimeError("Windows 凭据集成验证只能在 Windows 当前用户会话运行")
        if args.cleanup_only:
            store.delete(secret_id)
            evidence["operations"]["delete"] = True
            evidence["status"] = "passed"
            exit_code = 0
        else:
            store.write(secret_id, value)
            evidence["operations"]["write"] = True
            if store.read(secret_id) != value:
                raise RuntimeError("写入后的 Windows 凭据读取验证失败")
            evidence["operations"]["read_back"] = True
            store.delete(secret_id)
            evidence["operations"]["delete"] = True
            if store.read(secret_id) is not None:
                raise RuntimeError("删除后的 Windows 凭据仍然存在")
            evidence["operations"]["missing_after_delete"] = True
            evidence["status"] = "passed"
            exit_code = 0
    except Exception as error:
        evidence["status"] = "failed"
        evidence["error"] = {
            "type": type(error).__name__,
            "message": redact_text(str(error), [value]),
            "traceback": redact_text(traceback.format_exc(), [value]),
        }
    finally:
        # Cleanup addresses only this unique item; no enumeration or private reads occur.
        if (not args.cleanup_only and not evidence["operations"]["missing_after_delete"]
                and os.name == "nt"):
            try:
                store.delete(secret_id)
                evidence["cleanup"] = "unique CI item deleted"
            except Exception as error:
                evidence["cleanup"] = "failed"
                evidence["cleanup_error"] = redact_text(str(error), [value])
                evidence["status"] = "failed"
                exit_code = 1
        evidence["finished_at"] = datetime.now(timezone.utc).isoformat()
        write_evidence()
    print(json.dumps({"status": evidence["status"], "evidence": str(evidence_path)}, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
