"""Secret configuration paths and the current-user Windows Credential Manager Adapter."""
import ctypes
import hashlib
import os
import re
from ctypes import wintypes
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit


CREDENTIAL_REFS_KEY = "_credential_refs"
_SECRET_KEYS = {
    "api_key", "apikey", "password", "email_password", "token", "wechat_token",
    "access_token", "refresh_token", "auth_token", "authorization",
    "access_key_id", "access_key_secret", "secret_id", "secret_key",
    "client_secret", "app_secret", "private_key", "signing_key",
    "webhook", "webhook_url", "signature", "auth_code", "smtp_password",
    "proxy_authorization", "x_api_key", "accesskeyid", "accesskeysecret",
    "secret", "pwd", "credential", "credentials", "ak", "sk",
    "授权码", "密码", "密钥",
}


class CredentialStoreError(RuntimeError):
    """A credential operation failed; callers must not fall back to plaintext."""


class CredentialRecoveryError(CredentialStoreError):
    """Automatic recovery was incomplete; callers must not claim restoration."""


def is_secret_key(key):
    raw = str(key).strip()
    normalized = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", raw).lower().replace("-", "_")
    return (
        normalized in _SECRET_KEYS
        or normalized.endswith(("_password", "_secret", "_token", "_key", "_auth_code"))
        or any(raw.endswith(suffix) for suffix in ("授权码", "密码", "密钥"))
    )


def validate_no_embedded_credentials(config):
    """Reject URL userinfo/query credentials instead of copying them into ordinary files."""
    def walk(value, path=()):
        if isinstance(value, dict):
            for key, child in value.items():
                if not is_secret_key(key):
                    yield from walk(child, path + (str(key),))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from walk(child, path + (index,))
        elif isinstance(value, str) and value.strip().lower().startswith(("http://", "https://")):
            parsed = urlsplit(value.strip())
            query_keys = {key.lower() for key, _value in parse_qsl(
                parsed.query, keep_blank_values=True)}
            path_id = _path_id(path) or "<根配置>"
            # Public sources legitimately use code/key for categories and paging.
            # Strong credential names remain forbidden everywhere; the ambiguous
            # bare "key" is rejected only on the AI endpoint, which has api_key.
            if (parsed.username is not None or parsed.password is not None
                    or any(is_secret_key(key) for key in query_keys)
                    or query_keys.intersection({"auth", "sig"})
                    or (path_id == "ai.base_url" and query_keys.intersection({"key", "code"}))):
                yield path_id
    paths = list(walk(config))
    if paths:
        raise CredentialStoreError(
            "配置 URL 含用户凭据或认证查询参数（位置：{}）；请改用秘密字段，未保存或迁移".format(
                ", ".join(paths)))


def _path_id(path):
    return ".".join(str(part) for part in path)


def _parts(secret_id):
    return [int(part) if part.isdigit() else part for part in secret_id.split(".")]


def iter_secret_values(config, include_empty=False):
    """Yield canonical paths and values without ever placing them in diagnostics."""
    def walk(value, path):
        if isinstance(value, dict):
            for key, child in value.items():
                child_path = path + (str(key),)
                if is_secret_key(key):
                    if child is not None and (include_empty or str(child) != ""):
                        yield _path_id(child_path), str(child)
                else:
                    yield from walk(child, child_path)
        elif isinstance(value, list):
            for index, child in enumerate(value):
                yield from walk(child, path + (index,))
    yield from walk(config, ())


def contains_secret_value(config, secrets):
    """Inspect only string values; dict keys and numeric values are not secret leaks."""
    expected = [str(value) for value in secrets if value is not None and str(value)]
    long_expected = [value for value in expected if len(value) >= 8]
    def walk(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if isinstance(key, str) and any(secret in key for secret in long_expected):
                    return True
                if walk(child):
                    return True
            return False
        if isinstance(value, (list, tuple)):
            return any(walk(child) for child in value)
        return isinstance(value, str) and any(secret in value for secret in expected)
    return walk(config)


def get_secret(config, secret_id):
    value = config
    for part in _parts(secret_id):
        value = value[part]
    return value


def set_secret(config, secret_id, value):
    parts = _parts(secret_id)
    parent = config
    for part in parts[:-1]:
        parent = parent[part]
    parent[parts[-1]] = value


def remove_secret(config, secret_id):
    parts = _parts(secret_id)
    parent = config
    for part in parts[:-1]:
        parent = parent[part]
    parent.pop(parts[-1], None)


def public_config(config):
    """Remove Adapter bookkeeping from the caller's effective configuration."""
    config.pop(CREDENTIAL_REFS_KEY, None)
    return config


def namespace_for_config(config_file):
    identity = os.path.normcase(os.fspath(Path(config_file).expanduser().resolve()))
    digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
    return f"BidMonitor/Desktop/{digest}"


class WindowsCredentialStore:
    """CRED_TYPE_GENERIC credentials belonging only to the current Windows user."""

    CRED_TYPE_GENERIC = 1
    CRED_PERSIST_LOCAL_MACHINE = 2
    ERROR_NOT_FOUND = 1168

    def __init__(self, namespace):
        namespace = str(namespace).strip()
        if not namespace or any(character in namespace for character in "\r\n\x00"):
            raise ValueError("凭据命名空间无效")
        self.namespace = namespace

    def _target(self, secret_id):
        secret_id = str(secret_id)
        if (not secret_id or len(secret_id) > 512
                or any(character in secret_id for character in "\r\n\x00/")):
            raise CredentialStoreError("凭据标识无效；未访问 Windows 凭据管理器")
        return f"{self.namespace}/{secret_id}"

    @staticmethod
    def _api():
        if os.name != "nt":
            raise CredentialStoreError("Windows 凭据管理器仅在 Windows 上可用；不会改写为明文配置")
        try:
            return ctypes.WinDLL("advapi32", use_last_error=True)
        except (AttributeError, OSError):
            raise CredentialStoreError("无法加载 Windows 凭据管理器；不会改写为明文配置") from None

    @classmethod
    def _structures(cls):
        class FILETIME(ctypes.Structure):
            _fields_ = [("dwLowDateTime", wintypes.DWORD),
                        ("dwHighDateTime", wintypes.DWORD)]

        class CREDENTIALW(ctypes.Structure):
            _fields_ = [
                ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                ("LastWritten", FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
                ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                ("UserName", wintypes.LPWSTR),
            ]
        return CREDENTIALW

    @staticmethod
    def _raise(operation, error_code=None):
        code = ctypes.get_last_error() if error_code is None else error_code
        # Do not include target values, blobs, or arbitrary OS exception text.
        raise CredentialStoreError(
            f"Windows 凭据管理器{operation}失败（系统错误 {code}）；未回退为明文配置")

    def read(self, secret_id):
        api = self._api()
        credential_type = self._structures()
        pointer = ctypes.POINTER(credential_type)()
        api.CredReadW.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD,
                                  ctypes.POINTER(ctypes.POINTER(credential_type))]
        api.CredReadW.restype = wintypes.BOOL
        api.CredFree.argtypes = [ctypes.c_void_p]
        api.CredFree.restype = None
        if not api.CredReadW(self._target(secret_id), self.CRED_TYPE_GENERIC, 0,
                             ctypes.byref(pointer)):
            code = ctypes.get_last_error()
            if code == self.ERROR_NOT_FOUND:
                return None
            self._raise("读取", code)
        try:
            credential = pointer.contents
            blob = ctypes.string_at(credential.CredentialBlob, credential.CredentialBlobSize)
            try:
                return blob.decode("utf-8")
            except UnicodeDecodeError:
                raise CredentialStoreError("Windows 凭据内容格式无效；未回退为明文配置") from None
        finally:
            api.CredFree(pointer)

    def write(self, secret_id, value):
        api = self._api()
        credential_type = self._structures()
        blob = str(value).encode("utf-8")
        if not blob:
            raise CredentialStoreError("不能写入空凭据；请使用删除操作")
        blob_buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
        credential = credential_type()
        credential.Flags = 0
        credential.Type = self.CRED_TYPE_GENERIC
        credential.TargetName = self._target(secret_id)
        credential.CredentialBlobSize = len(blob)
        credential.CredentialBlob = ctypes.cast(
            blob_buffer, ctypes.POINTER(ctypes.c_ubyte))
        credential.Persist = self.CRED_PERSIST_LOCAL_MACHINE
        credential.UserName = None
        api.CredWriteW.argtypes = [ctypes.POINTER(credential_type), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        if not api.CredWriteW(ctypes.byref(credential), 0):
            self._raise("写入")

    def delete(self, secret_id):
        api = self._api()
        api.CredDeleteW.argtypes = [wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        if not api.CredDeleteW(self._target(secret_id), self.CRED_TYPE_GENERIC, 0):
            code = ctypes.get_last_error()
            if code != self.ERROR_NOT_FOUND:
                self._raise("删除", code)
