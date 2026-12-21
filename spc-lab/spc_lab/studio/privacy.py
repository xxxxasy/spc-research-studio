"""隐私与联网：控制台联网的每一个地方、连到哪里、发送什么、什么时候连。

GET /api/privacy → {uses: [{key, name, hosts, sends, when, off}], never: [...], update_auto, update_asked}
文字都是 [中文, English]；hosts 里每一项是网址（字符串）或 [中文, English] 说明。
网页“帮助 → 隐私与联网”按这里的清单显示（中英文）。新增联网功能时必须同时补进这里，测试会检查。
"""
from __future__ import annotations

from typing import Any, Dict, List

USES: List[Dict[str, Any]] = [
    {"key": "ai", "modules": ["assistant"],
     "name": ["AI 助手、AI 解读与润色、AI 起草统计量、论文复现与文献知识库的 AI 功能",
              "AI assistant, AI interpretation and polishing, AI-drafted statistics, AI features of paper reproduction and the literature knowledge base"],
     "hosts": [["你在“AI 助手”页选择的服务（地址显示在设置里）", "The service you choose on the AI assistant page (its address is shown in the settings)"]],
     "sends": ["你的问题或要解读的内容、所在页面结果的摘要、AI 调用控制台功能算出的结果；默认只发数据集每列的摘要统计，"
               "原始数据行只在你那次提问时勾选“允许查看原始数据行”才发送；API 密钥放在请求头里（不随跳转带到别的网站）。",
               "Your question or the content to interpret, a summary of the current page's results and the results of console functions the AI calls. "
               "By default only per-column summary statistics are sent; raw data rows only when you tick “Let the AI see raw data rows” for that question. "
               "The API key is sent in a request header (never forwarded on redirects)."],
     "when": ["只在你提问、点“AI 解读”“润色”“AI 起草”等按钮时", "Only when you ask a question or click an AI button"],
     "off": ["不填密钥就不会联网；“忘记密钥”删除保存的密钥；“清除 AI 缓存”删除本机保存的 AI 回复", "No key means no connection; “Forget key” deletes the saved key; “Clear AI cache” deletes saved AI replies"]},
    {"key": "update", "modules": ["update_api"],
     "name": ["检查更新", "Update check"],
     "hosts": ["api.github.com"],
     "sends": ["一个只读请求，查询本软件在 GitHub 上的最新发布版本；不发送版本号、数据或任何个人信息（和任何联网一样，对方能看到你的网络地址）。",
               "A read-only request for the latest release of this software on GitHub; no version number, data or personal information is sent (like any connection, the server sees your network address)."],
     "when": ["第一次打开时先问你；同意后每天最多一次；或你在“帮助 → 检查更新”里手动点", "You are asked on first start; if you agree, at most once a day; or when you click Help → Check for updates"],
     "off": ["“检查更新”窗口里取消“自动检查更新”", "Untick “Check for updates automatically” in the update window"]},
    {"key": "litcheck", "modules": ["litcheck"],
     "name": ["联网查文献（论文页）", "Online literature check (paper page)"],
     "hosts": ["export.arxiv.org", "api.crossref.org", "api.openalex.org", "api.semanticscholar.org"],
     "sends": ["从你的方法描述里提取的检索词，或要核对的 DOI；检索词可能透露你的研究方向。",
               "Search terms extracted from your method description, or DOIs to verify; the search terms may reveal your research direction."],
     "when": ["默认关闭；只在你勾选并点按钮时", "Off by default; only when you enable it and click the button"],
     "off": ["不勾选“联网查文献”", "Leave “Online literature check” unticked"]},
    {"key": "datasets", "modules": ["samples", "datasets/download.py"],
     "name": ["下载公开数据集（数据页）", "Public dataset download (data page)"],
     "hosts": [["raw.githubusercontent.com 等数据集来源网站（每份数据的来源写在目录里）", "raw.githubusercontent.com and the other source sites listed in the catalogue"]],
     "sends": ["只下载文件，不上传任何内容。", "Files are only downloaded; nothing is uploaded."],
     "when": ["只在你点“下载”时", "Only when you click Download"],
     "off": ["不点下载；内置示例数据不需要联网", "Don't click Download; built-in sample data need no network"]},
    {"key": "zotero", "modules": ["refimport", "notebook"],
     "name": ["Zotero 文献导入", "Zotero import"],
     "hosts": [["本机 Zotero：127.0.0.1:23119（不离开这台电脑）", "Local Zotero: 127.0.0.1:23119 (stays on this computer)"],
               ["api.zotero.org（填了 Zotero 密钥时）", "api.zotero.org (when you enter a Zotero key)"]],
     "sends": ["本机 Zotero：只在这台电脑上读取；云端：你的 Zotero 密钥（请求头里）和文献库编号，用来读取条目和附件。",
               "Local Zotero: read on this computer only. Zotero web API: your Zotero key (in a request header) and library ID, to read items and attachments."],
     "when": ["只在你点导入或同步时", "Only when you click import or sync"],
     "off": ["不填 Zotero 密钥、不点导入", "Don't enter a Zotero key or click import"]},
]

NEVER = [
    ["没有使用统计、遥测或广告；没有账号系统，也没有云端同步。", "No usage statistics, telemetry or ads; no account system and no cloud sync."],
    ["控制台的网页服务只在本机 127.0.0.1 上运行，别的电脑连不进来。", "The console's web server runs only on this computer (127.0.0.1); other computers cannot connect."],
    ["项目文件、数据、插件和设置只存在这台电脑上，除非你自己导出或发送。", "Project files, data, plugins and settings stay on this computer unless you export or send them yourself."],
]


def privacy_api() -> Dict[str, Any]:
    from . import update_api
    st = update_api.settings_api({})
    return {"uses": USES, "never": NEVER, "update_auto": st["auto"], "update_asked": st["asked"]}


GET_ROUTES = {"/api/privacy": privacy_api}
