import json
import logging
from .ai_api import RequestsAIAdapter, chat_endpoint, uses_messages
from .ai_config import ai_disclosure
from .redaction import redact_text

class AIGuard:
    def __init__(self, config=None, log_callback=None, adapter=None):
        self.logger = logging.getLogger("AIGuard")
        self.log_callback = log_callback  # GUI日志回调
        self.adapter = adapter if adapter is not None else RequestsAIAdapter()
        self.update_config(config)

    def log(self, message):
        """输出日志到GUI和logger"""
        message = redact_text(message, [getattr(self, "api_key", "")])
        if self.log_callback:
            self.log_callback(message)
        self.logger.info(message)

    def update_config(self, config):
        config = config or {}
        self.api_key = str(config.get('api_key', '') or '')
        # No provider, model or endpoint defaults: only explicit user configuration is valid.
        self.base_url = str(config.get('base_url', '') or '').strip()
        self.model = str(config.get('model', '') or '').strip()
        self.enabled = config.get('enable', False) is True
        prompt = config.get('prompt', '')
        self.custom_prompt = prompt if isinstance(prompt, str) else ''
        self.confirmed = not ai_disclosure({'ai': config})['confirmation_required']

    def check_relevance(self, title, content="", raise_on_error=False, stop_event=None):
        """
        检查项目是否与原版默认的无人机巡检业务或用户自定义规则相关
        返回: (is_relevant: bool | None, reason: str)，None 表示待复核。
        """
        if not self.enabled:
            return True, "AI未启用"

        if not self.api_key:
            if raise_on_error:
                raise ValueError("AI未配置Key")
            return None, "待复核：AI未配置Key"

        if not self.confirmed:
            if raise_on_error:
                raise ValueError("AI端点和筛选标准尚未经用户明确确认")
            return None, "待复核：AI端点和筛选标准尚未确认"

        self.log(f"🤖 [AI分析] 开始分析: {title[:40]}...")

        system_prompt = self.custom_prompt
        if not system_prompt.strip():
            if raise_on_error:
                raise ValueError("AI筛选标准为空或未显式展示")
            return None, "待复核：AI筛选标准为空或未确认"

        user_content = f"项目标题: {title}\n项目内容: {content[:800]}"

        # 判断是否使用 Claude 原生格式（基于模型名称和URL）
        is_claude_native = uses_messages(self.base_url, self.model)
        
        # 构造请求payload（自动兼容 Claude 和 OpenAI/DeepSeek 格式）
        if is_claude_native:
            # Claude 原生格式：system 作为顶级参数
            payload = {
                "model": self.model,
                "system": system_prompt,
                "messages": [
                    {"role": "user", "content": user_content}
                ],
                "temperature": 0.1,
                "max_tokens": 300
            }
        else:
            # OpenAI/DeepSeek 兼容格式：system 在 messages 数组中
            payload = {
                "model": self.model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ],
                "temperature": 0.1,
                "max_tokens": 300
            }

        # 只使用用户填写的完整端点，不添加后缀或尝试其他地址。
        try:
            url = chat_endpoint(self.base_url)
        except ValueError:
            if raise_on_error:
                raise
            return None, '待复核：API URL 格式无效'

        self.log("🔗 [AI分析] 正在请求已配置的 API")
        self.log(f"📦 [AI分析] 使用模型: {self.model}")

        try:
            import requests
            import time
            
            headers = {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}"
            }
            if is_claude_native:
                headers.update({'x-api-key': self.api_key, 'anthropic-version': '2023-06-01'})
            
            max_retries = 3
            retry_delay = 2  # 秒
            
            for attempt in range(max_retries):
                if stop_event and stop_event.is_set():
                    return None, "待复核：任务已停止"
                try:
                    self.log(f"⏳ [AI分析] 正在等待AI响应...")
                    resp = self.adapter.request(
                        'POST', url, headers=headers, payload=payload, timeout=(10, 45))

                    if resp.status_code != 200:
                        self.log(f"❌ [AI分析] API返回错误: HTTP {resp.status_code}")
                        raise Exception(f"HTTP {resp.status_code}：请检查模型权限、额度和 API 地址")
                    
                    result = resp.json()
                    if 'choices' in result:
                        ai_content = result['choices'][0]['message']['content']
                    else:
                        ai_content = ''.join(
                            block.get('text', '') for block in result.get('content', [])
                            if block.get('type') == 'text'
                        )
                    
                    self.log(f"✅ [AI分析] 收到AI响应")
                    
                    # 解析AI返回的JSON
                    try:
                        # 尝试从响应中提取JSON
                        if '```json' in ai_content:
                            json_str = ai_content.split('```json')[1].split('```')[0].strip()
                        elif '```' in ai_content:
                            json_str = ai_content.split('```')[1].split('```')[0].strip()
                        elif '{' in ai_content and '}' in ai_content:
                            start = ai_content.find('{')
                            end = ai_content.rfind('}') + 1
                            json_str = ai_content[start:end]
                        else:
                            json_str = ai_content
                            
                        analysis = json.loads(json_str)
                        if not isinstance(analysis, dict) or type(analysis.get('relevant')) is not bool:
                            raise ValueError("AI结果中的 relevant 必须是 JSON 布尔值")
                        is_relevant = analysis['relevant']
                        reason = analysis.get('reason', 'AI未提供理由')
                        if not isinstance(reason, str):
                            raise ValueError("AI结果中的 reason 必须是字符串")
                        
                        if is_relevant:
                            self.log(f"✅ [AI判定] 相关 - {reason}")
                        else:
                            self.log(f"🚫 [AI判定] 不相关 - {reason}")
                            
                        return is_relevant, reason
                        
                    except (ValueError, TypeError):
                        if raise_on_error:
                            raise
                        self.log("⚠️ [AI分析] 返回格式无效，保留为待复核")
                        return None, "待复核：AI返回格式无效"
                        
                except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
                    # 网络连接错误或超时，可以重试
                    if attempt < max_retries - 1:
                        self.log(f"⚠️ [AI分析] 网络异常，{retry_delay}秒后重试 ({attempt + 1}/{max_retries})")
                        if stop_event:
                            if stop_event.wait(retry_delay):
                                return None, "待复核：任务已停止"
                        else:
                            time.sleep(retry_delay)
                    else:
                        self.log(f"❌ [AI分析] 网络异常，已重试{max_retries}次仍失败")
                        if raise_on_error:
                            raise
                        return None, f"待复核：AI网络异常（已重试{max_retries}次）"

        except ImportError:
            self.log(f"❌ [AI分析] 缺少requests库")
            if raise_on_error:
                raise
            return None, "待复核：缺少 requests 库"
        except Exception as e:
            error_msg = redact_text(str(e), [self.api_key])
            self.log(f"❌ [AI分析] 请求失败: {error_msg[:100]}")
            self.logger.error(f"AI请求失败: {error_msg}")
            if raise_on_error:
                raise ValueError(error_msg) from None
            return None, f"待复核：AI请求异常: {error_msg[:50]}"
