"""Shared redaction for logs, exceptions and diagnostic exports."""
import base64
import json
import logging
import re
from urllib.parse import quote, quote_plus

from .credentials import is_secret_key as is_config_secret_key


MASK = "***已遮蔽***"
_SECRET_KEYS = {
    "api_key", "apikey", "x-api-key", "authorization", "proxy-authorization",
    "password", "email_password", "token", "wechat_token", "access_token",
    "refresh_token", "auth_token", "accesskeyid", "access_key_id",
    "accesskeysecret", "access_key_secret", "secret_id", "secret_key",
    "client_secret", "app_secret", "private_key", "signing_key", "webhook",
    "webhook_url", "signature",
}


def is_sensitive_key(key):
    normalized = str(key).strip().lower().replace("-", "_")
    return (normalized in {item.replace("-", "_") for item in _SECRET_KEYS}
            or is_config_secret_key(key))


def _variants(value):
    raw = str(value)
    if not raw:
        return set()
    encoded = raw.encode("utf-8")
    return {
        raw, json.dumps(raw, ensure_ascii=False)[1:-1],
        quote(raw, safe=""), quote_plus(raw),
        base64.b64encode(encoded).decode("ascii"),
        base64.urlsafe_b64encode(encoded).decode("ascii"),
    }


def redact_text(value, secrets=()):
    """Mask known values, their common encodings, and derived authentication fields."""
    text = str(value)
    # Responses can contain a repr-escaped nested dictionary of authentication parameters.
    text = text.replace("\\'", "'").replace('\\"', '"')
    variants = set()
    for secret in secrets:
        variants.update(_variants(secret))
    for variant in sorted((item for item in variants if item), key=len, reverse=True):
        text = text.replace(variant, MASK)
    key_pattern = "|".join(re.escape(key) for key in sorted(_SECRET_KEYS, key=len, reverse=True))
    key_pattern += (r"|[A-Za-z_][A-Za-z0-9_-]*(?:_password|_secret|_token|_key|_auth_code)"
                    r"|[A-Za-z_][A-Za-z0-9_-]*(?:password|secret|token|authcode)|授权码|密码|密钥")
    # Query/form/dictionary values, including Signature and AccessKeyId authentication material.
    text = re.sub(
        rf"(?i)([\"']?(?:{key_pattern})[\"']?\s*[:=]\s*)([\"'][^\"']*[\"']|[^\s,;&]+)",
        lambda match: match.group(1) + MASK, text)
    text = re.sub(
        r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=%-]+",
        lambda match: match.group(1) + " " + MASK, text)
    text = re.sub(
        r"(?i)\b(AUTH\s+(?:PLAIN|LOGIN)\s+)[A-Za-z0-9+/=]+",
        lambda match: match.group(1) + MASK, text)
    return text


def redact_structure(value, secrets=()):
    secrets = tuple(str(secret) for secret in secrets if secret is not None and str(secret))
    if isinstance(value, dict):
        redacted = {}
        for key, child in value.items():
            safe_key = key
            if isinstance(key, str):
                for secret in secrets:
                    # Long secrets used as keys are leaks; short values (for example
                    # "7") remain valid non-secret keys and do not block migration.
                    if len(secret) >= 8:
                        safe_key = safe_key.replace(secret, MASK)
            redacted[safe_key] = (MASK if is_sensitive_key(key) and child not in (None, "")
                                  else redact_structure(child, secrets))
        return redacted
    if isinstance(value, list):
        return [redact_structure(child, secrets) for child in value]
    if isinstance(value, tuple):
        return [redact_structure(child, secrets) for child in value]
    if isinstance(value, str):
        return redact_text(value, secrets)
    return value


class SecretRedactionFilter(logging.Filter):
    """Logging handler filter backed by the owning Module's redactor."""

    def __init__(self, redactor):
        super().__init__()
        self._redactor = redactor

    def filter(self, record):
        try:
            message = record.getMessage()
            if record.exc_info:
                message += "；异常堆栈已省略以避免泄露认证材料"
            record.msg = self._redactor(message)
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        except Exception:
            record.msg = "日志内容已遮蔽"
            record.args = ()
            record.exc_info = None
            record.exc_text = None
        return True
