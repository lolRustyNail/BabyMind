"""Small, closed contracts shared by the review providers and the host."""
from dataclasses import dataclass, field
import secrets
import threading
from typing import Any

# 35B is the default cloud candidate (real MAP evaluation 2026-12-20: 35B parsed 6/6,
# 1B returned malformed JSON). 1B stays selectable for compatibility.
VISION_MODELS = ('MiniCPM-V-4.7-35B-A3B', 'MiniCPM-V-4.7-1B')
TEXT_MODELS = ('MiniCPM5-1B', 'MiniCPM5-2B')
LOCAL_MODEL = 'MiniCPM-V-4.7-1B-Q8_0'
MAP_ORIGIN = 'https://api.modelbest.cn'
# v2: stricter cloud prompt plus parser rule (side/away/unknown pose never yields V);
# v3: keep the conservative U/B rules, but explicitly require V for a clearly frontal
# unobstructed face (closed eyes / hands beside the face must not force U).
# The local MiniCPM-V prompts in pineacam_app.monitor.vision are unchanged.
PROMPT_VERSION = 'clip-review-v3'
PREVIEW_TTL = 60
FRAME_LIMIT = 6
FRAME_BYTES = 120_000
MAX_SIDE = 640
TEXT_LIMIT = 2000
MAX_RESPONSE = 256 * 1024
MAP_TIMEOUT = 25
LOCAL_TIMEOUT = 120
REVIEW_SCOPES = frozenset(('text', 'frames'))

# Public errors are selected here. Never expose response bodies, URLs, secrets
# or raw exceptions from a transport, a key store or a model to the renderer.
_ERRORS = {
    'invalid': (400, '请检查 AI 设置或请求内容。'),
    'unsupported': (400, '当前提供方或模型不支持这项任务。'),
    'cloud_disabled': (409, '云端已关闭，可在「AI 与隐私」中设置。'),
    'consent_required': (403, '授权范围不足，请先核对允许发送的内容。'),
    'no_key': (409, '还未配置 MAP API Key。'),
    'key_managed': (409, '当前使用环境变量，请在系统中管理这把密钥。'),
    'key_store': (503, '无法使用本机加密存储，可改用仅本次会话。'),
    'settings_store': (503, '无法保存设置，请检查配置目录权限。'),
    'preview_required': (409, '请先预览本次将要发出的画面并确认。'),
    'preview_expired': (409, '画面或设置已变化，或预览已过期。请重新预览。'),
    'invalid_clip': (422, '录像片段过短或画面不完整，请换一段。'),
    'provider_unavailable': (503, '本机模型暂不可用，请检查模型文件和运行环境。'),
    'busy': (409, '已有任务在处理，请稍后再试。'),
    'auth': (403, 'MAP 密钥无效或没有对应模型的权限。'),
    'model_not_found': (404, '账户未开通该模型，或模型已下线。'),
    'rate_limited': (429, '请求较多，请稍后再试。'),
    'network': (502, '无法连接到 MAP，请检查网络后重试。'),
    'redirect': (502, '服务地址发生跳转，已停止请求。'),
    'provider_error': (502, '模型服务暂时不可用，请稍后再试。'),
    'invalid_response': (502, '返回内容不符合画面解读要求，请核对原片。'),
    'story_empty': (502, '模型没有返回故事正文，请重试或换一个模型。'),
    'story_length': (502, '模型达到输出上限，故事未生成完整。请缩短主题或换一个模型。'),
    'story_blocked': (422, '模型未接受这次故事请求，请换个主题再试。'),
    'story_timeout': (504, '故事生成超时，请稍后重试。'),
    'too_large': (413, '数据超出本次解读的大小限制。'),
    'timeout': (504, '本次解读超时，请稍后重试。'),
    'cancelled': (409, '已停止本次请求。'),
}


class AIError(Exception):
    def __init__(self, code):
        self.code = code if code in _ERRORS else 'provider_error'
        self.status, self.message = _ERRORS[self.code]
        super().__init__(self.message)


@dataclass(repr=False)
class Job:
    provider: str
    model: str
    generation: int
    task: str = 'clip_review'
    request_id: str = field(default_factory=lambda: secrets.token_urlsafe(18))
    cancel: threading.Event = field(default_factory=threading.Event)
    preview: Any = None
    allow_fallback: bool = False

    def check(self):
        if self.cancel.is_set():
            raise AIError('cancelled')
