"""AI 服务登记表，以及各种接口格式的请求构造与回复解析。

这里只有纯函数（不联网），联网统一走 assistant._transport / assistant._get_transport，测试里可以整体替换。

每个服务记录：
  label / label_en   中英文名称
  group              intl 国际 / cn 国内 / local 本地与自定义
  kind               接口格式：anthropic | openai_compat | gemini | azure | bedrock | ollama
  base_url           默认接口地址（azure、custom 没有默认值，要自己填）
  regions            有多个地域时的可选地址（第一个是默认）
  env                单用户模式下可以读取的密钥环境变量（服务器多用户模式不读）
  vision             接口格式能否带图片（模型本身是否能读图另说）
  models             获取模型列表：yes 官方文档有列表接口 / try 文档没写，试一下 / no 不支持
  tools              能否用于“AI 助手”对话里的工具调用
  key_required       是否必须填密钥（本机服务一般不用）
  local              是否是本机服务（服务器多用户模式下禁用）
  key_url            申请密钥的官方页面（只写核对过官方文档的地址）
  doc                核对接口格式所用的官方文档
每条记录后面的注释写明核对时看的官方文档（2026-12）。代码里不写任何具体的模型名：模型名请在页面上点“获取模型列表”选择，或手动填写。
"""
from __future__ import annotations

import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from .api import InputError


class AssistantError(InputError):
    """AI 服务返回错误、网络不通等（显示给用户）。"""


ANTHROPIC_VERSION = "2026-10-21"   # https://platform.claude.com/docs/en/api/versioning （这个版本起不接受 temperature 参数）

GROUPS = [
    {"id": "intl", "label": "国际", "label_en": "International"},
    {"id": "cn", "label": "国内", "label_en": "China"},
    {"id": "local", "label": "本地与自定义", "label_en": "Local & custom"},
]

KINDS = ("anthropic", "openai_compat", "gemini", "azure", "bedrock", "ollama")


def _region(rid: str, label: str, label_en: str, url: str) -> Dict[str, str]:
    return {"id": rid, "label": label, "label_en": label_en, "base_url": url}


def _p(label: str, label_en: str, group: str, kind: str, base_url: str = "", *, env: Optional[str] = None,
       regions: Optional[List[Dict[str, str]]] = None, vision: bool = False, models: str = "try", tools: bool = True,
       key_required: bool = True, local: bool = False, key_url: str = "", note: str = "", note_en: str = "",
       doc: str = "", model_hint: str = "", model_hint_en: str = "", image_url_string: bool = False,
       needs_base: bool = False) -> Dict[str, Any]:
    if regions and not base_url:
        base_url = regions[0]["base_url"]
    return {"label": label, "label_en": label_en, "group": group, "kind": kind, "base_url": base_url,
            "regions": regions or [], "env": env, "vision": vision, "models": models, "tools": tools,
            "key_required": key_required, "local": local, "key_url": key_url, "note": note, "note_en": note_en,
            "doc": doc, "model_hint": model_hint, "model_hint_en": model_hint_en,
            "image_url_string": image_url_string, "needs_base": needs_base}


PROVIDERS: Dict[str, Dict[str, Any]] = {
    # ------------------------------------------------------------------ 国际
    # 文档：https://platform.claude.com/docs/en/api/overview （POST /v1/messages；x-api-key 或 Authorization: Bearer；
    #       anthropic-version 必填）；https://platform.claude.com/docs/en/api/models/list （GET /v1/models，data[].id）
    "anthropic": _p("Claude（Anthropic）", "Claude (Anthropic)", "intl", "anthropic", "https://api.anthropic.com",
                    env="ANTHROPIC_API_KEY", vision=True, models="yes", key_url="https://platform.claude.com",
                    note="在 Claude Console（platform.claude.com）创建 API 密钥。",
                    note_en="Create an API key in the Claude Console (platform.claude.com).",
                    doc="https://platform.claude.com/docs/en/api/overview"),
    # 文档：https://developers.openai.com/api/reference/overview （https://api.openai.com/v1，Authorization: Bearer）
    "openai": _p("OpenAI", "OpenAI", "intl", "openai_compat", "https://api.openai.com/v1", env="OPENAI_API_KEY",
                 vision=True, models="yes", key_url="https://platform.openai.com/settings/organization/api-keys",
                 note="在 OpenAI 平台的 API keys 页面创建密钥。", note_en="Create a key on the OpenAI platform's API keys page.",
                 doc="https://developers.openai.com/api/reference/overview"),
    # 文档：https://ai.google.dev/gemini-api/docs/generate-content/text-generation （POST {base}/models/{model}:generateContent，
    #       x-goog-api-key，system_instruction、contents/parts、inline_data 图片、generationConfig.maxOutputTokens）
    #       https://ai.google.dev/api/models （GET {base}/models，models[].name = "models/…"，nextPageToken）
    #       https://ai.google.dev/gemini-api/docs/openai （工具调用对话走 {base}/openai/chat/completions，Bearer）
    #       https://ai.google.dev/gemini-api/docs/api-key （密钥在 Google AI Studio 创建）
    "gemini": _p("Google Gemini", "Google Gemini", "intl", "gemini", "https://generativelanguage.googleapis.com/v1beta",
                 env="GEMINI_API_KEY", vision=True, models="yes", key_url="https://aistudio.google.com/apikey",
                 note="在 Google AI Studio 创建密钥。单轮功能用原生 generateContent 接口，AI 助手对话用官方的 OpenAI 兼容接口。",
                 note_en="Create a key in Google AI Studio. Single requests use the native generateContent API; "
                         "assistant chat uses Google's OpenAI-compatible endpoint.",
                 doc="https://ai.google.dev/gemini-api/docs/generate-content/text-generation"),
    # 文档：https://learn.microsoft.com/en-us/azure/ai-services/openai/reference （{endpoint}/openai/deployments/{部署}/
    #       chat/completions?api-version=…，api-key 头）；https://learn.microsoft.com/azure/ai-foundry/openai/api-version-lifecycle
    #       （v1 接口 {endpoint}/openai/v1/，不需要 api-version，model 填部署名）
    "azure": _p("Azure OpenAI", "Azure OpenAI", "intl", "azure", "", env="AZURE_OPENAI_API_KEY", vision=True,
                models="no", needs_base=True,
                note="接口地址填你的资源地址（如 https://资源名.openai.azure.com），模型名填“部署名”。api-version 留空用 v1 接口；"
                     "填日期版本（如 2024-10-21）则用旧的部署路径。密钥在 Azure 门户该资源的“密钥和终结点”页面。",
                note_en="Base URL is your resource endpoint (https://NAME.openai.azure.com); model is your deployment "
                        "name. Leave api-version empty for the v1 API, or give a dated version for the legacy "
                        "deployments path. Keys are on the resource's Keys and Endpoint page in the Azure portal.",
                model_hint="填部署名（deployment）", model_hint_en="Deployment name",
                doc="https://learn.microsoft.com/en-us/azure/ai-services/openai/reference"),
    # 文档：https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html （Bedrock API 密钥，Authorization: Bearer，
    #       POST https://bedrock-runtime.{region}.amazonaws.com/model/{modelId}/converse）
    #       https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html （system、inferenceConfig、
    #       image.source.bytes、toolConfig、toolUse/toolResult）
    #       不用 AWS 访问密钥 + SigV4 签名（只支持 Bedrock API 密钥）。bedrock-runtime 不提供模型列表接口。
    "bedrock": _p("Amazon Bedrock", "Amazon Bedrock", "intl", "bedrock", env="AWS_BEARER_TOKEN_BEDROCK", vision=True,
                  models="no", regions=[
                      _region("us-east-1", "美国东部（弗吉尼亚北部）", "US East (N. Virginia)",
                              "https://bedrock-runtime.us-east-1.amazonaws.com"),
                      _region("us-west-2", "美国西部（俄勒冈）", "US West (Oregon)",
                              "https://bedrock-runtime.us-west-2.amazonaws.com"),
                      _region("eu-central-1", "欧洲（法兰克福）", "Europe (Frankfurt)",
                              "https://bedrock-runtime.eu-central-1.amazonaws.com"),
                      _region("ap-northeast-1", "亚太（东京）", "Asia Pacific (Tokyo)",
                              "https://bedrock-runtime.ap-northeast-1.amazonaws.com"),
                      _region("ap-southeast-1", "亚太（新加坡）", "Asia Pacific (Singapore)",
                              "https://bedrock-runtime.ap-southeast-1.amazonaws.com")],
                  key_url="https://console.aws.amazon.com/bedrock",
                  note="用 Bedrock API 密钥（在 Bedrock 控制台左侧“API keys”生成，短期密钥只能在生成它的地域用），"
                       "不支持 AWS 访问密钥。模型名填模型 ID 或推理配置文件 ID；Bedrock 不提供模型列表接口。",
                  note_en="Uses a Bedrock API key (Bedrock console > API keys; short-term keys only work in their "
                          "Region), not AWS access keys. Enter a model ID or inference profile ID; listing is not available.",
                  model_hint="模型 ID 或推理配置文件 ID", model_hint_en="Model ID or inference profile ID",
                  doc="https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys.html"),
    # 文档：https://docs.x.ai/developers/rest-api-reference/inference/models （https://api.x.ai/v1，Bearer，GET /v1/models）
    "xai": _p("xAI Grok", "xAI Grok", "intl", "openai_compat", "https://api.x.ai/v1", env="XAI_API_KEY", models="yes",
              note="在 xAI 控制台创建密钥。", note_en="Create a key in the xAI console.",
              doc="https://docs.x.ai/developers/rest-api-reference/inference/models"),
    # 文档：https://docs.mistral.ai/studio-api/conversations/vision （https://api.mistral.ai/v1/chat/completions，Bearer，
    #       image_url 是字符串）；https://docs.mistral.ai/api/endpoint/models （GET /v1/models）
    "mistral": _p("Mistral AI", "Mistral AI", "intl", "openai_compat", "https://api.mistral.ai/v1",
                  env="MISTRAL_API_KEY", vision=True, models="yes", image_url_string=True,
                  note="在 Mistral 控制台创建密钥。", note_en="Create a key in the Mistral console.",
                  doc="https://docs.mistral.ai/api/endpoint/models"),
    # 文档：https://console.groq.com/docs/openai （https://api.groq.com/openai/v1）；
    #       https://console.groq.com/docs/api-reference （GET /openai/v1/models）
    "groq": _p("Groq", "Groq", "intl", "openai_compat", "https://api.groq.com/openai/v1", env="GROQ_API_KEY",
               models="yes", key_url="https://console.groq.com/keys",
               note="在 Groq 控制台创建密钥。", note_en="Create a key in the Groq console.",
               doc="https://console.groq.com/docs/openai"),
    # 文档：https://docs.together.ai/docs/inference/openai-compatibility （https://api.together.ai/v1；仅美国处理
    #       https://us-api.together.ai/v1；image_url 可用 base64；GET /v1/models）
    "together": _p("Together AI", "Together AI", "intl", "openai_compat", env="TOGETHER_API_KEY", vision=True,
                   models="yes", regions=[
                       _region("global", "全球", "Global", "https://api.together.ai/v1"),
                       _region("us", "仅美国处理", "US-only processing", "https://us-api.together.ai/v1")],
                   note="在 Together AI 控制台创建密钥。", note_en="Create a key in the Together AI console.",
                   doc="https://docs.together.ai/docs/inference/openai-compatibility"),
    # 文档：https://docs.fireworks.ai/tools-sdks/openai-compatibility （https://api.fireworks.ai/inference/v1；
    #       文档没有写模型列表接口）
    "fireworks": _p("Fireworks AI", "Fireworks AI", "intl", "openai_compat", "https://api.fireworks.ai/inference/v1",
                    env="FIREWORKS_API_KEY", models="try",
                    note="模型名用完整路径（accounts/…/models/…）。", note_en="Use the full model path (accounts/…/models/…).",
                    doc="https://docs.fireworks.ai/tools-sdks/openai-compatibility"),
    # 文档：https://openrouter.ai/docs/api/api-reference/models/list-all-models-and-their-properties
    #       （GET https://openrouter.ai/api/v1/models，Bearer）
    "openrouter": _p("OpenRouter", "OpenRouter", "intl", "openai_compat", "https://openrouter.ai/api/v1",
                     env="OPENROUTER_API_KEY", models="yes",
                     note="一个密钥可以用多家的模型；模型名形如 厂商/模型。", note_en="One key for many vendors; model ids look like vendor/model.",
                     doc="https://openrouter.ai/docs/api/reference/overview"),
    # 文档：https://docs.perplexity.ai/guides/chat-completions-guide （POST https://api.perplexity.ai/chat/completions，
    #       Bearer；Sonar 接口不支持自定义函数，因此不能用于 AI 助手的工具调用）
    "perplexity": _p("Perplexity Sonar", "Perplexity Sonar", "intl", "openai_compat", "https://api.perplexity.ai",
                     env="PERPLEXITY_API_KEY", models="no", tools=False,
                     note="Sonar 接口不支持工具调用：可用于 AI 解读、润色等单轮功能，不能用于“AI 助手”对话。",
                     note_en="Sonar does not support function calling: fine for single requests, not for assistant chat.",
                     doc="https://docs.perplexity.ai/guides/chat-completions-guide"),
    # ------------------------------------------------------------------ 国内
    # 文档：https://api-docs.deepseek.com/ （https://api.deepseek.com，Bearer，/chat/completions；密钥 platform.deepseek.com）
    #       https://api-docs.deepseek.com/api/list-models （GET /models）
    "deepseek": _p("DeepSeek（深度求索）", "DeepSeek", "cn", "openai_compat", "https://api.deepseek.com",
                   env="DEEPSEEK_API_KEY", models="yes", key_url="https://platform.deepseek.com/api_keys",
                   note="在 DeepSeek 开放平台创建密钥。", note_en="Create a key on the DeepSeek platform.",
                   doc="https://api-docs.deepseek.com/"),
    # 文档：https://www.alibabacloud.com/help/en/model-studio/base-url （各地域 OpenAI 兼容地址；旧的 dashscope 域名仍可用）
    #       https://www.alibabacloud.com/help/en/model-studio/compatibility-of-openai-with-dashscope （Bearer，DASHSCOPE_API_KEY）
    "qwen": _p("通义千问（阿里云百炼）", "Qwen (Alibaba Cloud Model Studio)", "cn", "openai_compat",
               env="DASHSCOPE_API_KEY", vision=True, models="try", regions=[
                   _region("cn-beijing", "中国（北京）", "China (Beijing)", "https://dashscope.aliyuncs.com/compatible-mode/v1"),
                   _region("singapore", "国际（新加坡）", "International (Singapore)",
                           "https://dashscope-intl.aliyuncs.com/compatible-mode/v1"),
                   _region("us-virginia", "美国（弗吉尼亚）", "US (Virginia)", "https://dashscope-us.aliyuncs.com/compatible-mode/v1"),
                   _region("cn-hongkong", "中国（香港）", "China (Hong Kong)",
                           "https://cn-hongkong.dashscope.aliyuncs.com/compatible-mode/v1")],
               note="密钥与地域绑定：在哪个地域创建的密钥，就选哪个地域。",
               note_en="Keys are bound to a Region: pick the Region where the key was created.",
               doc="https://www.alibabacloud.com/help/en/model-studio/base-url"),
    # 文档：https://platform.kimi.com/docs/guide/migrating-from-openai-to-kimi （https://api.moonshot.cn/v1）；
    #       https://platform.kimi.ai/docs/api/overview （国际 https://api.moonshot.ai/v1，Bearer，GET /v1/models，
    #       密钥 platform.kimi.ai/console/api-keys）
    "moonshot": _p("月之暗面 Kimi（Moonshot）", "Moonshot Kimi", "cn", "openai_compat", env="MOONSHOT_API_KEY",
                   models="yes", regions=[
                       _region("cn", "中国", "China", "https://api.moonshot.cn/v1"),
                       _region("global", "国际", "International", "https://api.moonshot.ai/v1")],
                   key_url="https://platform.kimi.ai/console/api-keys",
                   note="国内站和国际站的密钥不通用，请选对地域。", note_en="China and international keys are separate.",
                   doc="https://platform.kimi.ai/docs/api/overview"),
    # 文档：https://docs.bigmodel.cn/cn/guide/develop/openai/introduction （https://open.bigmodel.cn/api/paas/v4/，
    #       image_url 可用 base64；密钥 bigmodel.cn/usercenter/proj-mgmt/apikeys）
    #       https://docs.z.ai/api-reference/introduction （国际 https://api.z.ai/api/paas/v4，Bearer）
    "zhipu": _p("智谱 GLM（BigModel）", "Zhipu GLM (BigModel / Z.ai)", "cn", "openai_compat", env="ZAI_API_KEY",
                vision=True, models="try", regions=[
                    _region("cn", "中国（bigmodel.cn）", "China (bigmodel.cn)", "https://open.bigmodel.cn/api/paas/v4"),
                    _region("global", "国际（z.ai）", "International (z.ai)", "https://api.z.ai/api/paas/v4")],
                key_url="https://bigmodel.cn/usercenter/proj-mgmt/apikeys",
                note="在智谱开放平台（bigmodel.cn）创建密钥；国际站在 z.ai。", note_en="Create a key at bigmodel.cn (China) or z.ai.",
                doc="https://docs.bigmodel.cn/cn/guide/develop/openai/introduction"),
    # 文档：https://cloud.baidu.com/doc/qianfan/s/Hmh4suq26 （OpenAI SDK 兼容：https://qianfan.baidubce.com/v2，
    #       api_key 填千帆 API Key；密钥 console.bce.baidu.com/qianfan/ais/console/apiKey）
    "qianfan": _p("百度千帆 / 文心（ERNIE）", "Baidu Qianfan (ERNIE)", "cn", "openai_compat", "https://qianfan.baidubce.com/v2",
                  env="QIANFAN_API_KEY", models="try", key_url="https://console.bce.baidu.com/qianfan/ais/console/apiKey",
                  note="用千帆控制台“API Key”页面创建的密钥（v2 接口，不是旧的 AK/SK）。",
                  note_en="Use an API Key from the Qianfan console (v2 API), not the old AK/SK pair.",
                  doc="https://cloud.baidu.com/doc/qianfan/s/Hmh4suq26"),
    # 文档：https://docs.volcengine.com/docs/ark/compatible-with-openai-sdk （https://ark.cn-beijing.volces.com/api/v3，
    #       ARK_API_KEY；model 填模型 ID 或推理接入点 ID）
    "doubao": _p("字节豆包（火山方舟）", "ByteDance Doubao (Volcengine Ark)", "cn", "openai_compat",
                 "https://ark.cn-beijing.volces.com/api/v3", env="ARK_API_KEY", models="try",
                 note="在火山方舟控制台的 API Key 管理页创建密钥。模型名填模型 ID 或推理接入点 ID（ep-…）。",
                 note_en="Create a key in the Volcengine Ark console. Model: a model ID or an endpoint ID (ep-…).",
                 model_hint="模型 ID 或推理接入点 ID（ep-…）", model_hint_en="Model ID or endpoint ID (ep-…)",
                 doc="https://docs.volcengine.com/docs/ark/compatible-with-openai-sdk"),
    # 文档：https://cloud.tencent.com/document/product/1729/111007 （https://api.hunyuan.cloud.tencent.com/v1，Bearer，
    #       image_url 可用 base64；密钥 console.cloud.tencent.com/hunyuan/start）
    "hunyuan": _p("腾讯混元", "Tencent Hunyuan", "cn", "openai_compat", "https://api.hunyuan.cloud.tencent.com/v1",
                  env="HUNYUAN_API_KEY", vision=True, models="try", key_url="https://console.cloud.tencent.com/hunyuan/start",
                  note="在混元控制台的 API Key 页面创建密钥。", note_en="Create a key on the Hunyuan console's API Key page.",
                  doc="https://cloud.tencent.com/document/product/1729/111007"),
    # 文档：https://platform.minimax.io/docs/api-reference/text-openai-api （国际 https://api.minimax.io/v1，支持图片）；
    #       https://platform.minimax.cn/docs/api-reference/text-openai-api （国内 https://api.minimax.cn/v1）
    "minimax": _p("MiniMax", "MiniMax", "cn", "openai_compat", env="MINIMAX_API_KEY", vision=True, models="try",
                  regions=[_region("cn", "中国", "China", "https://api.minimax.cn/v1"),
                           _region("global", "国际", "International", "https://api.minimax.io/v1")],
                  note="国内站和国际站的密钥不通用，请选对地域。", note_en="China and international keys are separate.",
                  doc="https://platform.minimax.io/docs/api-reference/text-openai-api"),
    # 文档：https://platform.stepfun.com/docs/zh/quickstart/overview （https://api.stepfun.com/v1，Bearer；
    #       密钥 platform.stepfun.com/interface-key）
    "stepfun": _p("阶跃星辰（StepFun）", "StepFun", "cn", "openai_compat", "https://api.stepfun.com/v1",
                  env="STEPFUN_API_KEY", models="try", key_url="https://platform.stepfun.com/interface-key",
                  note="在阶跃星辰开放平台的“接口密钥”页面创建密钥。", note_en="Create a key on the StepFun platform.",
                  doc="https://platform.stepfun.com/docs/zh/quickstart/overview"),
    # 文档：https://docs.siliconflow.cn/cn/api-reference/chat-completions/chat-completions （https://api.siliconflow.cn/v1，
    #       Bearer，支持 image_url）；https://docs.siliconflow.cn/reference/retrieve-a-list-of-models （GET /v1/models）
    "siliconflow": _p("硅基流动（SiliconFlow）", "SiliconFlow", "cn", "openai_compat", "https://api.siliconflow.cn/v1",
                      env="SILICONFLOW_API_KEY", vision=True, models="yes",
                      note="在硅基流动控制台创建密钥；一个密钥可用多家开源模型。", note_en="One key for many open models.",
                      doc="https://docs.siliconflow.cn/cn/api-reference/chat-completions/chat-completions"),
    # ------------------------------------------------------------------ 本地与自定义
    # 文档：https://docs.ollama.com/api/openai-compatibility （http://localhost:11434/v1/，密钥可不填，支持 tools 和
    #       base64 图片）；https://docs.ollama.com/api/tags （GET /api/tags，models[].name）
    "ollama": _p("Ollama（本机）", "Ollama (local)", "local", "ollama", "http://localhost:11434", vision=True,
                 models="yes", key_required=False, local=True,
                 note="先在本机运行 Ollama 并下载模型；不需要密钥。只能在单用户模式下使用。",
                 note_en="Run Ollama locally and pull a model first; no key needed. Single-user mode only.",
                 doc="https://docs.ollama.com/api/openai-compatibility"),
    # 文档：https://lmstudio.ai/docs/developer/openai-compat （http://localhost:1234/v1，/v1/models、/v1/chat/completions）
    "lmstudio": _p("LM Studio（本机）", "LM Studio (local)", "local", "openai_compat", "http://localhost:1234/v1",
                   models="yes", key_required=False, local=True,
                   note="在 LM Studio 里启动本机服务器；一般不需要密钥。只能在单用户模式下使用。",
                   note_en="Start the LM Studio local server; usually no key. Single-user mode only.",
                   doc="https://lmstudio.ai/docs/developer/openai-compat"),
    # 文档：https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/ （http://localhost:8000/v1；
    #       启动时用 --api-key 才需要密钥）
    "vllm": _p("vLLM（本机）", "vLLM (local)", "local", "openai_compat", "http://localhost:8000/v1", env="VLLM_API_KEY",
               models="try", key_required=False, local=True,
               note="vllm serve 启动时设了 --api-key 才需要填密钥。只能在单用户模式下使用。",
               note_en="Only needs a key if the server was started with --api-key. Single-user mode only.",
               doc="https://docs.vllm.ai/en/stable/serving/online_serving/openai_compatible_server/"),
    "custom": _p("其他 OpenAI 兼容接口", "Other OpenAI-compatible API", "local", "openai_compat", "", models="try",
                 key_required=False, needs_base=True,
                 note="填写服务的接口地址（通常以 /v1 结尾）；需要密钥时填密钥。",
                 note_en="Enter the service's base URL (usually ending in /v1) and a key if it needs one.",
                 doc="https://developers.openai.com/api/reference/overview"),
}

LOCAL_BLOCKED = ("服务器多用户模式下不能使用本机模型服务（Ollama、LM Studio、vLLM）：请求会从服务器发出，"
                 "等于让访客访问服务器本机的服务。请改用在线服务，或在自己电脑上以单用户方式运行控制台。")

IMAGE_TYPES = {"image/png": "png", "image/jpeg": "jpeg", "image/jpg": "jpeg", "image/gif": "gif", "image/webp": "webp"}


def info(pid: str) -> Dict[str, Any]:
    return PROVIDERS[pid]


def public_list() -> List[Dict[str, Any]]:
    """给网页的服务列表（按 国际 / 国内 / 本地与自定义 分组的顺序）。"""
    out = []
    for gid in (g["id"] for g in GROUPS):
        for pid, p in PROVIDERS.items():
            if p["group"] != gid:
                continue
            out.append({"id": pid, "default_base_url": p["base_url"],
                        **{k: p[k] for k in ("label", "label_en", "group", "kind", "env", "vision", "models", "tools",
                                             "key_required", "local", "key_url", "note", "note_en", "doc",
                                             "model_hint", "model_hint_en", "regions", "needs_base")}})
    return out


def known_base(url: str) -> Optional[str]:
    """接口地址正好是某个服务的默认或地域地址时，返回该服务的编号（用于迁移旧设置）。"""
    u = (url or "").rstrip("/")
    for pid, p in PROVIDERS.items():
        if pid == "openai":
            continue
        urls = [p["base_url"]] + [r["base_url"] for r in p["regions"]]
        if u and u in urls:
            return pid
    return None


def region_of(pid: str, base: str) -> Optional[str]:
    for r in PROVIDERS[pid]["regions"]:
        if r["base_url"] == base:
            return r["id"]
    return None


# ====================================================================== 图片与消息
def check_images(images: Any) -> List[Dict[str, str]]:
    out = []
    for im in images or []:
        if not isinstance(im, dict):
            raise InputError("图片格式无效")
        mt = str(im.get("media_type") or "").lower()
        data = im.get("data")
        if mt not in IMAGE_TYPES or not isinstance(data, str) or not data:
            raise InputError("只支持 PNG、JPEG、GIF、WEBP 图片")
        out.append({"media_type": "image/jpeg" if mt == "image/jpg" else mt, "data": data})
    return out


def _norm_messages(messages: Any) -> List[Dict[str, str]]:
    if isinstance(messages, str):
        messages = [{"role": "user", "content": messages}]
    out = []
    for m in messages or []:
        role = "assistant" if m.get("role") == "assistant" else "user"
        out.append({"role": role, "content": str(m.get("content") or "")})
    if not out or out[-1]["role"] != "user":
        raise InputError("最后一条消息须为用户的提问")
    return out


def _openai_user_content(p: Dict[str, Any], text: str, images: List[Dict[str, str]]) -> Any:
    if not images:
        return text
    parts: List[Dict[str, Any]] = []
    for im in images:
        url = f"data:{im['media_type']};base64,{im['data']}"
        parts.append({"type": "image_url", "image_url": url if p["image_url_string"] else {"url": url}})
    return parts + [{"type": "text", "text": text}]


def openai_target(pid: str, base: str, key: Optional[str], model: str,
                  api_version: str = "") -> Tuple[str, Dict[str, str], Dict[str, Any]]:
    """OpenAI 兼容的 chat/completions 请求地址、请求头和要放进请求体的 model 字段（工具调用对话也用这个）。"""
    p = PROVIDERS[pid]
    kind = p["kind"]
    if kind == "azure":
        headers = {"api-key": key or ""}
        if api_version and api_version != "v1":
            dep = urllib.parse.quote(model, safe="")
            q = urllib.parse.urlencode({"api-version": api_version})
            return f"{base}/openai/deployments/{dep}/chat/completions?{q}", headers, {}
        return f"{base}/openai/v1/chat/completions", headers, {"model": model}
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    if kind == "gemini":
        return f"{base}/openai/chat/completions", headers, {"model": _gemini_model(model)}
    if kind == "ollama":
        return f"{base}/v1/chat/completions", headers, {"model": model}
    return f"{base}/chat/completions", headers, {"model": model}


def _gemini_model(model: str) -> str:
    return model[len("models/"):] if model.startswith("models/") else model


# ====================================================================== 单轮请求
def build_chat(pid: str, base: str, key: Optional[str], model: str, messages: Any, system: str = "",
               max_tokens: int = 4000, images: Any = None, temperature: Optional[float] = None,
               api_version: str = "") -> Tuple[str, Dict[str, str], Dict[str, Any]]:
    """构造一次不带工具的请求：返回 (url, headers, body)。图片附在最后一条用户消息上。"""
    p = PROVIDERS[pid]
    kind = p["kind"]
    msgs = _norm_messages(messages)
    imgs = check_images(images)
    if imgs and not p["vision"]:
        raise AssistantError(f"{p['label']} 的接口不支持发送图片")
    last = msgs[-1]["content"]
    if kind == "anthropic":
        body: Dict[str, Any] = {"model": model, "max_tokens": int(max_tokens)}
        if system:
            body["system"] = system
        out = [dict(m) for m in msgs]
        if imgs:
            out[-1]["content"] = [{"type": "image", "source": {"type": "base64", "media_type": im["media_type"],
                                                               "data": im["data"]}} for im in imgs] + \
                                 [{"type": "text", "text": last}]
        body["messages"] = out
        # API 版本 2026-10-21 起 temperature 参数已移除（发送会返回 400），这里不发送。
        return f"{base}/v1/messages", {"x-api-key": key or "", "anthropic-version": ANTHROPIC_VERSION}, body
    if kind == "gemini":
        contents = []
        for i, m in enumerate(msgs):
            parts: List[Dict[str, Any]] = []
            if i == len(msgs) - 1:
                parts += [{"inline_data": {"mime_type": im["media_type"], "data": im["data"]}} for im in imgs]
            parts.append({"text": m["content"]})
            contents.append({"role": "model" if m["role"] == "assistant" else "user", "parts": parts})
        body = {"contents": contents, "generationConfig": {"maxOutputTokens": int(max_tokens)}}
        if system:
            body["system_instruction"] = {"parts": [{"text": system}]}
        if temperature is not None:
            body["generationConfig"]["temperature"] = float(temperature)
        url = f"{base}/models/{urllib.parse.quote(_gemini_model(model), safe='')}:generateContent"
        return url, {"x-goog-api-key": key or ""}, body
    if kind == "bedrock":
        out = []
        for i, m in enumerate(msgs):
            content: List[Dict[str, Any]] = []
            if i == len(msgs) - 1:
                content += [{"image": {"format": IMAGE_TYPES[im["media_type"]], "source": {"bytes": im["data"]}}}
                            for im in imgs]
            content.append({"text": m["content"]})
            out.append({"role": m["role"], "content": content})
        body = {"messages": out, "inferenceConfig": {"maxTokens": int(max_tokens)}}
        if system:
            body["system"] = [{"text": system}]
        if temperature is not None:
            body["inferenceConfig"]["temperature"] = float(temperature)
        return bedrock_url(base, model), {"Authorization": f"Bearer {key}"}, body
    # openai_compat / azure / ollama：OpenAI 的 chat/completions 格式。
    # 不发送 max_tokens：OpenAI 新模型改用 max_completion_tokens，各家兼容接口的叫法也不一致，用服务默认的长度更稳妥。
    url, headers, extra = openai_target(pid, base, key, model, api_version)
    out = ([{"role": "system", "content": system}] if system else []) + [dict(m) for m in msgs]
    if imgs:
        out[-1]["content"] = _openai_user_content(p, last, imgs)
    body = {**extra, "messages": out}
    if temperature is not None:
        body["temperature"] = float(temperature)
    return url, headers, body


def bedrock_url(base: str, model: str) -> str:
    return f"{base}/model/{urllib.parse.quote(model, safe='')}/converse"


def parse_chat(pid: str, r: Any) -> Tuple[str, Optional[str]]:
    """解析回复，返回 (文字, 提示)；提示为 None、"length"（被截断）或 "refusal"（模型拒绝/被过滤）。"""
    kind = PROVIDERS[pid]["kind"]
    bad = AssistantError("AI 服务返回的内容格式不对（请检查接口地址是不是这个服务的）")
    if not isinstance(r, dict):
        raise bad
    if kind == "anthropic":
        content = r.get("content")
        if not isinstance(content, list):
            raise bad
        text = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
        stop = r.get("stop_reason")
        return text.strip(), ("refusal" if stop == "refusal" else "length" if stop == "max_tokens" else None)
    if kind == "gemini":
        cands = r.get("candidates")
        if not isinstance(cands, list) or not cands:
            if isinstance(r.get("promptFeedback"), dict) and r["promptFeedback"].get("blockReason"):
                return "", "refusal"
            raise bad
        c = cands[0] if isinstance(cands[0], dict) else {}
        parts = (c.get("content") or {}).get("parts") or []
        text = "\n".join(x.get("text", "") for x in parts if isinstance(x, dict) and not x.get("thought"))
        fin = c.get("finishReason")
        note = "length" if fin == "MAX_TOKENS" else (
            "refusal" if fin in ("SAFETY", "PROHIBITED_CONTENT", "RECITATION", "BLOCKLIST", "SPII") else None)
        return text.strip(), note
    if kind == "bedrock":
        msg = (r.get("output") or {}).get("message") if isinstance(r.get("output"), dict) else None
        if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
            raise bad
        text = "\n".join(b.get("text", "") for b in msg["content"] if isinstance(b, dict) and "text" in b)
        stop = r.get("stopReason")
        note = "length" if stop in ("max_tokens", "model_context_window_exceeded") else (
            "refusal" if stop in ("guardrail_intervened", "content_filtered") else None)
        return text.strip(), note
    try:
        choice = r["choices"][0]
        msg = choice["message"]
    except (KeyError, IndexError, TypeError):
        raise bad from None
    content = msg.get("content") if isinstance(msg, dict) else None
    if isinstance(content, list):   # 少数兼容接口把回答分成几段
        content = "".join(x.get("text", "") for x in content if isinstance(x, dict))
    fin = choice.get("finish_reason") if isinstance(choice, dict) else None
    note = "length" if fin == "length" else ("refusal" if fin == "content_filter" or msg.get("refusal") else None)
    return (content or "").strip(), note


# ====================================================================== 模型列表
def build_list(pid: str, base: str, key: Optional[str]) -> Optional[Tuple[str, Dict[str, str]]]:
    """获取模型列表的 GET 请求；服务不提供列表接口时返回 None。"""
    p = PROVIDERS[pid]
    kind = p["kind"]
    if p["models"] == "no":
        return None
    if kind == "anthropic":
        return f"{base}/v1/models?limit=1000", {"x-api-key": key or "", "anthropic-version": ANTHROPIC_VERSION}
    if kind == "gemini":
        return f"{base}/models?pageSize=1000", {"x-goog-api-key": key or ""}
    if kind == "ollama":
        return f"{base}/api/tags", {}
    return f"{base}/models", ({"Authorization": f"Bearer {key}"} if key else {})


def parse_list(pid: str, r: Any) -> List[Dict[str, str]]:
    kind = PROVIDERS[pid]["kind"]
    out: List[Dict[str, str]] = []
    if kind == "gemini":
        for m in (r.get("models") if isinstance(r, dict) else None) or []:
            if not isinstance(m, dict) or not isinstance(m.get("name"), str):
                continue
            methods = m.get("supportedGenerationMethods")
            if isinstance(methods, list) and "generateContent" not in methods:
                continue
            mid = _gemini_model(m["name"])
            out.append({"id": mid, "label": str(m.get("displayName") or mid)})
    elif kind == "ollama":
        for m in (r.get("models") if isinstance(r, dict) else None) or []:
            name = m.get("name") or m.get("model") if isinstance(m, dict) else None
            if isinstance(name, str):
                out.append({"id": name, "label": name})
    else:
        data = r.get("data") if isinstance(r, dict) else r   # 个别服务直接返回数组
        for m in data or []:
            if isinstance(m, dict) and isinstance(m.get("id"), str):
                out.append({"id": m["id"], "label": str(m.get("display_name") or m.get("name") or m["id"])})
            elif isinstance(m, str):
                out.append({"id": m, "label": m})
    seen, uniq = set(), []
    for m in out:
        if m["id"] not in seen and len(m["id"]) <= 200:
            seen.add(m["id"])
            uniq.append({"id": m["id"], "label": m["label"][:120]})
    return uniq


# ====================================================================== 错误
_HINTS = {400: "AI 服务拒绝了这次请求", 401: "密钥无效或已过期", 403: "这个密钥没有权限使用该模型或接口",
          404: "找不到模型或接口（请检查模型名和接口地址）", 408: "AI 服务响应超时，请稍后再试", 413: "内容太长，请缩短后再试",
          422: "请求参数不被接受（请检查模型名）", 429: "请求太频繁或额度不足（请稍后再试，或检查账户余额和配额）",
          529: "AI 服务暂时繁忙"}
_BAD_MODEL = re.compile(r"\bmodel\b|not supported|unsupported|does not support|is deprecated", re.I)
_BAD_KEY = re.compile(r"api[ _-]?key[^.]{0,40}(invalid|not valid|incorrect|expired)|API_KEY_INVALID|invalid[ _-]api[ _-]?key|"
                      r"authentication|unauthori[sz]ed", re.I)


def error_message(code: int, detail: Any) -> str:
    """把 HTTP 错误整理成中文说明（服务返回的原话附在后面，最多 1200 字）。"""
    if isinstance(detail, list) and detail:
        detail = detail[0]
    msg = ""
    if isinstance(detail, dict):
        err = detail.get("error")
        if isinstance(err, dict):
            msg = err.get("message") or err.get("msg") or ""
        elif isinstance(err, str):
            msg = err
        if not msg:
            msg = detail.get("message") or detail.get("Message") or detail.get("msg") or ""
    msg = " ".join(str(msg).split())
    if len(msg) > 1200:
        msg = msg[:1200] + "…"
    hint = _HINTS.get(code, "AI 服务出错")
    if code >= 500 and code not in (529,):
        hint = "AI 服务暂时出错"
    if code in (400, 403) and _BAD_KEY.search(msg):   # 例如 Gemini 对无效密钥返回 400
        hint = _HINTS[401]
    elif code == 400 and "bound to a different conversation" in msg:
        hint = ("AI 服务拒绝接着这段对话：对话记录和模型当时看到的不一致"
                "（新的 Claude 模型会核对每一步的思考记录是否属于同一段对话）。点“新对话”重新开始即可")
    elif code == 400 and _BAD_MODEL.search(msg):
        hint = "AI 服务拒绝了这次请求（模型名可能不对，或这个模型不支持这项设置）"
    return f"{hint}（HTTP {code}）" + (f"：{msg}" if msg else "")


def redact(text: str, key: Optional[str]) -> str:
    """去掉文字里的密钥（以及密钥较长的前缀），保证错误信息和日志里不出现密钥。"""
    if not key:
        return text
    text = text.replace(key, "***")
    if len(key) >= 16:
        text = text.replace(key[:12], "***")
    return text


# ====================================================================== 工具调用（AI 助手对话）
def gemini_safe_schema(s: Any) -> Any:
    """Gemini 的函数声明不接受 "type": [a, b] 这样的写法，改成 anyOf。"""
    if isinstance(s, dict):
        out = {k: gemini_safe_schema(v) for k, v in s.items()}
        t = out.get("type")
        if isinstance(t, list):
            out.pop("type")
            out["anyOf"] = [{"type": x} for x in t]
        return out
    if isinstance(s, list):
        return [gemini_safe_schema(x) for x in s]
    return s


def json_dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, default=str)
