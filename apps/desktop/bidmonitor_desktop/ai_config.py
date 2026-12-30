"""Transparent, user-owned AI configuration and acknowledgement policy."""
import copy
import hashlib

from .ai_api import chat_endpoint


AI_ACKNOWLEDGEMENT_KEY = "transparency_acknowledgement"

# This is the exact industry criterion silently used by the previous AIGuard.
# It is exposed for migration, never used for an enabled run before acknowledgement.
LEGACY_AI_FILTER_CRITERIA = (
    "你是一个专业的招投标项目筛选专家。我们公司是做【光伏巡检无人机】和【风电巡检无人机】的，"
    "产品主要用于光伏发电板巡检（含红外热斑检测）和风力发电设施巡检（含叶片检测）。\n\n"
    "请判断该项目是否适合我们公司投标。\n\n"
    "【符合条件】：\n"
    "- 光伏电站/光伏发电项目的无人机巡检服务采购\n"
    "- 风电场/风力发电项目的无人机巡检服务采购\n"
    "- 光伏组件红外检测、热斑检测服务\n"
    "- 风机叶片无人机检测服务\n"
    "- 新能源电站无人机运维服务\n\n"
    "【排除条件】：\n"
    "- 单纯采购无人机设备（非服务）\n"
    "- 测绘、航拍、农业植保、消防等其他领域无人机\n"
    "- 光伏/风电的工程建设、设备安装（无巡检需求）\n"
    "- 清洗、清洁、运输等非巡检服务\n"
    "- 监理、咨询、设计类服务\n\n"
    "返回JSON: {\"relevant\": true/false, \"reason\": \"50字以内的判断理由\"}"
)


class AIConfigurationError(ValueError):
    """AI cannot run because its explicit user configuration is incomplete."""


class AIConsentRequired(ValueError):
    """The disclosed endpoint/model/criteria have not been acknowledged."""


def _ai(config):
    if "ai" not in config:
        return {}, False
    ai = config["ai"]
    if ai is None:
        return {}, False
    if not isinstance(ai, dict):
        raise AIConfigurationError("AI 配置格式错误；未启用 AI 请求")
    return ai, True


def _criteria(ai, present):
    if "prompt" in ai:
        return ai["prompt"] if isinstance(ai["prompt"], str) else ""
    return LEGACY_AI_FILTER_CRITERIA if present else ""


def acknowledgement(endpoint, criteria, model=""):
    # Bind recipient, behavior/cost model and criteria; never hash or persist the API Key.
    content = endpoint + "\0" + model + "\0" + criteria
    return "v1:" + hashlib.sha256(content.encode("utf-8")).hexdigest()


def ai_disclosure(config, current=None):
    ai, present = _ai(config)
    endpoint_value = ai.get("base_url", "")
    endpoint = endpoint_value.strip() if isinstance(endpoint_value, str) else ""
    criteria = _criteria(ai, present)
    legacy_implicit = present and "prompt" not in ai
    if isinstance(current, dict):
        current_ai, current_present = _ai(current)
        if (current_present and "prompt" not in current_ai and
                criteria == LEGACY_AI_FILTER_CRITERIA):
            legacy_implicit = True
    model_value = ai.get("model", "")
    model = model_value.strip() if isinstance(model_value, str) else ""
    expected_acknowledgement = acknowledgement(endpoint, criteria, model)
    acknowledged = ai.get(AI_ACKNOWLEDGEMENT_KEY) == expected_acknowledgement
    enabled = ai.get("enable", False) is True
    fee_notice = (
        "模型测试和正式筛选可能产生费用；端点、账号、服务条款及以上费用由用户承担。"
    )
    message = (
        "AI 数据外发与费用确认\n\n"
        f"用户配置的接收端点：{endpoint or '未填写'}\n"
        f"模型：{model or '未选择'}\n"
        "请求只使用该显式端点，不回退到未披露的第三方地址。\n\n"
        "每条关键词命中的公告将外发：\n"
        "1. 完整标题（不截断）；\n"
        "2. 正文前 800 字符；\n"
        "3. 下方完整 AI 筛选标准。\n\n"
        f"完整 AI 筛选标准：\n{criteria or '未填写'}\n\n"
        f"费用责任：{fee_notice}\n"
        "只有明确确认后才会保存启用状态；测试模型不会自动启用正式筛选。"
    )
    return {
        "enabled": enabled,
        "endpoint": endpoint,
        "model": model,
        "criteria": criteria,
        "criteria_source": "legacy_implicit" if legacy_implicit else (
            "custom" if "prompt" in ai else "empty"),
        "complete_title": True,
        "content_character_limit": 800,
        "fee_notice": fee_notice,
        "confirmation_required": enabled and not acknowledged,
        "acknowledgement": expected_acknowledgement,
        "message": message,
    }


def validate_enabled_ai(config):
    ai, present = _ai(config)
    if not present or ai.get("enable", False) is not True:
        return None
    try:
        endpoint = chat_endpoint(ai.get("base_url", ""))
    except ValueError as error:
        raise AIConfigurationError(f"AI 端点配置错误：{error}") from None
    criteria = _criteria(ai, present)
    if not isinstance(ai.get("prompt", criteria), str) or not criteria.strip():
        raise AIConfigurationError("请填写可见的 AI 筛选标准；不会使用隐藏行业标准")
    if not str(ai.get("api_key", "")).strip():
        raise AIConfigurationError("AI 已启用但未配置 API Key；未创建 AI 请求")
    if not str(ai.get("model", "")).strip():
        raise AIConfigurationError("AI 已启用但未选择模型；未创建 AI 请求")
    return endpoint, criteria


def prepare_ai_save(config, current, consent=False):
    """Preserve omitted criteria; bind consent to endpoint + model + criteria."""
    ai, present = _ai(config)
    if not present:
        return
    current_ai, current_present = _ai(current)
    if current_present:
        for key in ("prompt", AI_ACKNOWLEDGEMENT_KEY):
            if key not in ai and key in current_ai:
                ai[key] = copy.deepcopy(current_ai[key])
    validate_enabled_ai(config)
    disclosure = ai_disclosure(config, current)
    if not disclosure["confirmation_required"]:
        return
    if consent is not True:
        raise AIConsentRequired(disclosure["message"])
    # Expand the old implicit criterion verbatim; acknowledgement is explicit and durable.
    ai["prompt"] = disclosure["criteria"]
    ai[AI_ACKNOWLEDGEMENT_KEY] = disclosure["acknowledgement"]
