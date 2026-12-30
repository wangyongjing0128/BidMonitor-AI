"""Shared notification delivery and retry handling for desktop and server."""
import hashlib
from .email import EmailNotifier
from .sms import SMSNotifier
from .wechat import WeChatNotifier
from .voice import VoiceNotifier


SMTP_PROVIDERS = {
    "QQ邮箱": ("smtp.qq.com", 465, True),
    "163邮箱": ("smtp.163.com", 465, True),
    "126邮箱": ("smtp.126.com", 465, True),
    "Gmail": ("smtp.gmail.com", 587, False),
    "Outlook": ("smtp.office365.com", 587, False),
    "企业邮箱": ("smtp.exmail.qq.com", 465, True),
    "阿里邮箱": ("smtp.aliyun.com", 465, True),
}


class NotificationService:
    def __init__(self, storage, log_callback=None, adapter=None):
        self.storage = storage
        self.log = log_callback or (lambda message: None)
        self.adapter = adapter

    def _targets(self, config):
        seen = set()
        # Unimplemented or non-automatic providers are disabled, not retryable failures.
        sms_provider = (config.get("sms_config") or {}).get("provider", "aliyun")
        wechat_provider = (config.get("wechat_config") or {}).get("provider", "pushplus")
        voice_provider = (config.get("voice_config") or {}).get("provider", "aliyun")
        disabled = set()
        if sms_provider != "aliyun":
            disabled.add("sms")
        if wechat_provider != "pushplus":
            disabled.add("wechat")
        if voice_provider != "aliyun":
            disabled.add("voice")
        if config.get("_legacy_email_delivery") and config.get("email_enabled", True):
            email = config.get("email") or {}
            address = email.get("receiver")
            if address:
                recipient = hashlib.sha256(address.strip().encode()).hexdigest()
                seen.add(("email", recipient))
                yield "email", recipient, address, email, "旧版邮件配置"
        for contact in config.get("contacts", []):
            if not contact.get("enabled", True):
                continue
            email = contact.get("email") or {}
            if isinstance(email, str):
                server, port, ssl = SMTP_PROVIDERS.get(
                    contact.get("email_type"), SMTP_PROVIDERS["QQ邮箱"])
                email = dict(address=email, password=contact.get("email_password", ""),
                             smtp_server=server, smtp_port=port, use_ssl=ssl)
            destinations = {
                "email": email.get("address"),
                "sms": contact.get("phone"),
                "voice": contact.get("phone"),
                "wechat": contact.get("wechat_token"),
            }
            for channel, address in destinations.items():
                if channel in disabled or not config.get(channel + "_enabled") or not address:
                    continue
                # Tokens and addresses are never stored in the delivery ledger.
                recipient = hashlib.sha256(address.strip().encode()).hexdigest()
                key = (channel, recipient)
                if key not in seen:
                    seen.add(key)
                    yield channel, recipient, address, email, contact.get("name", "联系人")

    def _send(self, channel, address, email, config, bids, stop_event=None):
        if self.adapter is not None:
            return self.adapter.send(channel, address, bids, config)
        if channel == "email":
            return EmailNotifier({
                "smtp_server": email.get("smtp_server", "smtp.qq.com"),
                "smtp_port": email.get("smtp_port", 465),
                "use_ssl": email.get("use_ssl", True),
                "sender": email.get("sender") or email.get("username") or address,
                "receiver": address,
                "password": email.get("password", ""),
            }).send(bids)
        if channel == "wechat":
            return WeChatNotifier({"provider": "pushplus", "token": address}).send(bids)
        summary = {"count": len(bids), "source": "招标网站"}
        if channel == "sms":
            return SMSNotifier(config.get("sms_config", {})).send(address, bids, summary)
        return VoiceNotifier(config.get("voice_config", {})).call_with_evidence(
            address, stop_event=stop_event, **summary)

    @staticmethod
    def _outcome(result):
        """Map channel evidence to ledger semantics; bool True is submission only."""
        if result is True:
            return {"status": "submitted"}
        if isinstance(result, dict):
            status = result.get("status")
            receipt_id = str(result.get("receipt_id") or "").strip()
            if status == "delivered" and receipt_id:
                return {"status": "delivered", "receipt_id": receipt_id}
            if status == "submitted":
                outcome = {"status": "submitted"}
                provider_request_id = str(result.get("provider_request_id") or "").strip()
                if provider_request_id:
                    outcome["provider_request_id"] = provider_request_id
                return outcome
            if status == "delivered":
                return {"status": "failed", "error": "已送达声明缺少真实回执标识"}
            if status == "failed":
                if result.get("stopped"):
                    return {
                        "status": "failed",
                        "error": "已停止，呼叫未获提供方受理",
                        "stopped": True,
                        "request_sent": result.get("sent") is not False,
                    }
                if result.get("sent") is False:
                    return {
                        "status": "failed",
                        "error": "未发出请求（DNS 解析失败，未创建语音呼叫）",
                        "request_sent": False,
                    }
                return {"status": "failed", "error": "渠道返回失败"}
        return {"status": "failed"}

    def send_test(self, channel, config, recipient=None):
        """Run an explicit test without writing an announcement's delivery ledger."""
        if channel not in ("email", "sms", "wechat", "voice"):
            raise ValueError("未知通知测试渠道")
        config = config or {}
        try:
            if self.adapter is not None:
                from ..storage.storage import BidInfo
                address = recipient
                if channel == "email":
                    address = config.get("receiver") or config.get("sender")
                elif channel == "wechat":
                    address = config.get("token") or config.get("webhook_url")
                test_bid = BidInfo(
                    title="通知配置测试", url="https://example.test/notification-test",
                    publish_date="", source="本机配置测试",
                    content="仅用于用户明确发起的通知配置测试。")
                raw_result = self.adapter.send(
                    channel, address or "", [test_bid], {channel + "_config": config})
            elif channel == "email":
                raw_result = EmailNotifier(config).send_test()
            elif channel == "sms":
                raw_result = SMSNotifier(config).send_test(recipient or "")
            elif channel == "wechat":
                raw_result = WeChatNotifier(config).send_test()
            else:
                raw_result = VoiceNotifier(config).send_test(recipient or "")
            outcome = self._outcome(raw_result)
        except Exception as error:
            # Do not copy unsaved credentials from arbitrary exceptions into UI results.
            outcome = {"status": "failed", "error": type(error).__name__}
        status = outcome["status"]
        labels = {"failed": "失败", "submitted": "已提交", "delivered": "已送达"}
        messages = {
            "failed": "测试通知失败；未记录已提交或已送达。",
            "submitted": "测试通知请求已提交；服务受理不代表已送达。",
            "delivered": "测试通知已送达；已取得真实回执。",
        }
        public_result = {
            "ok": status in ("submitted", "delivered"),
            "status": status,
            "status_label": labels[status],
            "message": messages[status],
            "receipt_id": outcome.get("receipt_id"),
            "error": outcome.get("error", ""),
        }
        if outcome.get("provider_request_id"):
            public_result["provider_request_id"] = outcome["provider_request_id"]
        return public_result

    def send_pending(self, config, stop_event=None):
        bids = self.storage.get_unnotified()
        targets = list(self._targets(config))
        if not bids or not targets:
            return 0
        complete = {bid.unique_id for bid in bids}
        attempted = 0
        for channel, recipient, address, email, name in targets:
            if stop_event and stop_event.is_set():
                return attempted
            sent = self.storage.delivered_ids(channel, recipient)
            pending = [b for b in bids if b.unique_id not in sent]
            batch_size = 10 if channel in ("email", "wechat") else max(1, len(pending))
            for start in range(0, len(pending), batch_size):
                if stop_event and stop_event.is_set():
                    return attempted
                batch = pending[start:start + batch_size]
                try:
                    raw_result = self._send(
                        channel, address, email, config, batch, stop_event=stop_event)
                    outcome = self._outcome(raw_result)
                except Exception as error:
                    outcome = {"status": "failed", "error": type(error).__name__}
                if outcome.get("stopped") and not outcome.get("request_sent", True):
                    # Stop took effect before any request left this process: do not
                    # fabricate a failed attempt or consume a retry budget for it.
                    return attempted
                attempted += 1
                status = outcome["status"]
                self.storage.record_delivery_state(
                    batch, channel, recipient, status,
                    contact_name=name,
                    failure_reason=outcome.get("error", ""),
                    receipt_id=outcome.get("receipt_id"),
                )
                if status == "delivered":
                    self.log(f"✅ {channel} 通知已送达: {name}，{len(batch)} 条；有真实回执")
                elif status == "submitted":
                    self.log(f"📨 {channel} 通知已提交: {name}，{len(batch)} 条；不代表已送达")
                else:
                    self.log(f"❌ {channel} 通知失败: {name}，保留待重试")
                if stop_event and stop_event.is_set():
                    # The attempt above is recorded exactly as observed; no further
                    # targets or batches run and unattempted bids stay unnotified.
                    return attempted
                if status == "failed":
                    # Back off until the next round instead of hammering a failing channel.
                    complete.difference_update(b.unique_id for b in pending[start:])
                    break
        # A disabled failed target is still outstanding; do not make it unreachable on re-enable.
        complete.difference_update(self.storage.failed_delivery_ids())
        self.storage.mark_notified([b.url for b in bids if b.unique_id in complete])
        return attempted
