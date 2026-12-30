"""通知渠道能力与真实验证证据的公开投影。确定性测试不构成真实验证。"""
import json
import os
import tempfile
from pathlib import Path


EVIDENCE_FILENAME = "notification-channel-evidence.json"
_CHANNEL_ORDER = (
    "email", "pushplus", "aliyun_sms", "aliyun_voice",
    "tencent_sms", "enterprise_wechat",
)
_LABELS = {
    "email": "邮件",
    "pushplus": "PushPlus",
    "aliyun_sms": "阿里云短信",
    "aliyun_voice": "阿里云语音",
    "tencent_sms": "腾讯云短信",
    "enterprise_wechat": "企业微信",
}
_DISABLED_REASONS = {
    "tencent_sms": "腾讯云短信只有模拟占位实现，未真实实现前禁用。",
    "enterprise_wechat": "企业微信未接入桌面自动通知流程，禁用且不声明可用。",
}
_LEGACY_CHANNELS = {
    "email": "email", "sms": "aliyun_sms", "wechat": "pushplus", "voice": "aliyun_voice",
}


_REQUEST_CONFIG_KEYS = (
    "email", "email_configs", "sms_config", "wechat_config", "voice_config", "contacts",
)


def notification_config_changed(before, after):
    """Any Module-saved request/target change conservatively retires old evidence."""
    return any(before.get(key) != after.get(key) for key in _REQUEST_CONFIG_KEYS)


def verification_channel(channel, config):
    """Resolve the provider-specific public identity before any request is made."""
    config = config or {}
    if channel == "sms":
        provider = config.get("provider", "aliyun")
        if provider not in ("aliyun", "tencent"):
            raise ValueError("未知短信服务商")
        return "aliyun_sms" if provider == "aliyun" else "tencent_sms"
    if channel == "wechat":
        provider = config.get("provider", "pushplus")
        if provider not in ("pushplus", "enterprise"):
            raise ValueError("未知微信服务商")
        return "pushplus" if provider == "pushplus" else "enterprise_wechat"
    if channel not in _LEGACY_CHANNELS:
        raise ValueError("未知通知测试渠道")
    return _LEGACY_CHANNELS[channel]


def validation_error(channel_id, config, recipient=None):
    """Reject incomplete user-owned configuration before constructing an Adapter request."""
    config = config or {}
    if channel_id == "aliyun_voice" and config.get("provider", "aliyun") != "aliyun":
        return "未知语音服务商，未创建第三方请求"
    required = {
        "email": ("smtp_server", "smtp_port", "sender", "receiver", "password"),
        "pushplus": ("token",),
        "aliyun_sms": ("access_key_id", "access_key_secret", "sign_name", "template_code"),
        "aliyun_voice": ("access_key_id", "access_key_secret", "tts_code"),
    }
    missing = [key for key in required.get(channel_id, ())
               if not str(config.get(key) or "").strip()]
    if channel_id in ("aliyun_sms", "aliyun_voice") and not str(recipient or "").strip():
        missing.append("recipient")
    if missing:
        return "验证配置不完整，未创建第三方请求；请补齐：" + "、".join(missing)
    if channel_id == "email":
        try:
            port = int(config["smtp_port"])
        except (TypeError, ValueError):
            return "SMTP 端口无效，未创建邮件请求"
        if not 1 <= port <= 65535:
            return "SMTP 端口无效，未创建邮件请求"
    return ""


def consent_required(channel_id):
    return {
        "ok": False,
        "status": "consent_required",
        "status_label": "需要明确同意",
        "channel": channel_id,
        "message": (
            f"将向{_LABELS[channel_id]}发送一次真实测试请求，可能产生费用、网络流量或服务方记录。"
            "请仅使用自己有权使用的配置和已获授权的测试收件目标。测试不会自动启用渠道；"
            "服务受理只记为已提交，不代表已送达。证据不保存秘密或完整私人收件信息。"
        ),
    }


def disabled_result(channel_id):
    return {
        "ok": False, "status": "disabled", "status_label": "已禁用",
        "channel": channel_id, "message": _DISABLED_REASONS[channel_id],
    }


def _evidence_kind(channel_id, status):
    if status == "delivered":
        return "structured_delivery_receipt"
    if status == "failed":
        return "channel_failure"
    return {
        "email": "smtp_acceptance",
        "pushplus": "pushplus_code_200",
        "aliyun_sms": "aliyun_send_sms_ok",
        "aliyun_voice": "aliyun_single_call_by_tts_ok",
    }[channel_id]


def read_evidence(evidence_file):
    path = Path(evidence_file)
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as stream:
        document = json.load(stream)
    if not isinstance(document, dict) or not isinstance(document.get("channels"), dict):
        raise ValueError("通知渠道验证证据格式无效")
    return document["channels"]


def _write_evidence(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({"schema_version": 1, "channels": records}, stream,
                      ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def begin_verification(evidence_file, channel_id):
    """Preflight persistence and retire a prior pass before any external request."""
    records = read_evidence(evidence_file)
    records.pop(channel_id, None)
    _write_evidence(evidence_file, records)


def record_evidence(evidence_file, channel_id, result, attempted_at):
    """Persist fixed evidence types only, never raw config, targets or identifiers."""
    records = read_evidence(evidence_file)
    status = result.get("status")
    if status not in ("failed", "submitted", "delivered"):
        raise ValueError("未知通知验证结果，未写入证据")
    verified = status in ("submitted", "delivered")
    summaries = {
        "failed": "本次验证失败，未形成通过证据。",
        "submitted": "服务提供方已受理本次测试请求；不代表已送达。",
        "delivered": "本次测试取得结构化送达回执；只记录回执类型，不保存回执标识。",
    }
    provider_types = {"aliyun_sms": "BizId", "aliyun_voice": "CallId"}
    provider_request_type = None
    if status == "submitted" and result.get("provider_request_id"):
        provider_request_type = provider_types.get(channel_id)
    evidence = {
        "status": status,
        "kind": _evidence_kind(channel_id, status),
        "summary": summaries[status],
        "provider_request_type": provider_request_type,
        "receipt_type": (
            "structured_receipt"
            if status == "delivered" and result.get("receipt_id") else None),
    }
    records[channel_id] = {
        "verification_state": "verified" if verified else "failed",
        "verified_at": attempted_at if verified else None,
        "last_attempt_at": attempted_at,
        "evidence": evidence,
    }
    _write_evidence(evidence_file, records)
    return records[channel_id]


def _public_evidence(channel_id, record):
    if not isinstance(record, dict):
        return None
    evidence = record.get("evidence")
    if not isinstance(evidence, dict) or evidence.get("status") not in (
            "failed", "submitted", "delivered"):
        return None
    status = evidence["status"]
    receipt_type = evidence.get("receipt_type")
    if status == "delivered" and receipt_type != "structured_receipt":
        return None
    state = record.get("verification_state")
    verified_at = record.get("verified_at")
    if state == "verified" and status in ("submitted", "delivered") and verified_at:
        public_state = "verified"
    elif state == "failed" and status == "failed":
        public_state = "failed"
        verified_at = None
    else:
        return None
    return {
        "verification_state": public_state,
        "verified_at": str(verified_at) if verified_at else None,
        "last_attempt_at": str(record.get("last_attempt_at") or "") or None,
        "evidence": {
            "status": status,
            "kind": _evidence_kind(channel_id, status),
            "summary": {
                "failed": "本次验证失败，未形成通过证据。",
                "submitted": "服务提供方已受理本次测试请求；不代表已送达。",
                "delivered": "本次测试取得结构化送达回执；只记录回执类型，不保存回执标识。",
            }[status],
            "provider_request_type": (
                {"aliyun_sms": "BizId", "aliyun_voice": "CallId"}.get(channel_id)
                if status == "submitted" and evidence.get("provider_request_type") ==
                {"aliyun_sms": "BizId", "aliyun_voice": "CallId"}.get(channel_id)
                else None),
            "receipt_type": "structured_receipt" if status == "delivered" else None,
        },
    }


def channel_catalog(config, evidence=None):
    """Return support claims separately from user switches and actual evidence."""
    config = config or {}
    evidence = evidence or {}
    sms_provider = (config.get("sms_config") or {}).get("provider", "aliyun")
    wechat_provider = (config.get("wechat_config") or {}).get("provider", "pushplus")
    voice_provider = (config.get("voice_config") or {}).get("provider", "aliyun")
    legacy_email = (
        isinstance(config.get("keywords"), dict) and isinstance(config.get("email"), dict)
        and bool(config.get("email_enabled", True))
    )
    enabled = {
        "email": bool(config.get("email_enabled", legacy_email)),
        "pushplus": bool(config.get("wechat_enabled", False)) and wechat_provider == "pushplus",
        "aliyun_sms": bool(config.get("sms_enabled", False)) and sms_provider == "aliyun",
        "aliyun_voice": (
            bool(config.get("voice_enabled", False)) and voice_provider == "aliyun"),
        "tencent_sms": False,
        "enterprise_wechat": False,
    }
    channels = []
    for channel_id in _CHANNEL_ORDER:
        disabled_reason = _DISABLED_REASONS.get(channel_id, "")
        supported = not disabled_reason
        record = _public_evidence(channel_id, evidence.get(channel_id)) if supported else None
        state = record["verification_state"] if record else (
            "unverified" if supported else "disabled")
        evidence_status = record["evidence"]["status"] if record else "not_run"
        release_state = (
            "verified" if state == "verified" else
            "unverified" if supported else "disabled"
        )
        if state == "verified" and evidence_status == "submitted":
            statement = "已验证本次请求提交能力；服务受理不代表已送达。"
        elif state == "verified" and evidence_status == "delivered":
            statement = "已验证本次测试的真实送达回执；不外推以后或其他目标。"
        elif state == "failed":
            statement = "最近一次渠道验证失败；没有通过证据，不声明已验证。"
        elif supported:
            statement = "真实渠道尚未验证；只能声明请求提交实现，不能承诺送达。"
            if enabled[channel_id]:
                statement += "当前启用仅来自用户配置，不是验证结论。"
        else:
            statement = disabled_reason
        channels.append({
            "channel": channel_id,
            "label": _LABELS[channel_id],
            "capability": "submission" if supported else "disabled",
            "verification_state": state,
            "verified_at": record["verified_at"] if record else None,
            "last_attempt_at": record["last_attempt_at"] if record else None,
            "evidence": record["evidence"] if record else {
                "status": "not_run", "summary": "没有真实渠道验证证据。",
            },
            "enabled": enabled[channel_id],
            "enabled_label": "已启用" if enabled[channel_id] else "已禁用",
            "release_state": release_state,
            "disabled_reason": disabled_reason,
            "support_statement": statement,
        })
    release_notes = {
        state: [channel["label"] for channel in channels
                if channel["release_state"] == state]
        for state in ("verified", "unverified", "disabled")
    }
    return {
        "channels": channels,
        "release_notes": release_notes,
        "summary": (
            f"已验证 {len(release_notes['verified'])} 个；"
            f"未验证 {len(release_notes['unverified'])} 个；"
            f"禁用 {len(release_notes['disabled'])} 个。"
            "确定性测试不列为真实渠道验证。"
        ),
    }
