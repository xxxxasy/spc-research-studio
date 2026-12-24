"""“论文复现”页的网页接口（都在本机运行；只有“AI 读论文”会把筛选后的论文片段发给你自己配置的 AI 接口）。

POST /api/repro/extract_text  {pdf_base64?: PDF 文件的 base64（可带 data: 前缀）, filename?, engine?: "auto"|"stdlib",
                               text?: 粘贴的文字}
      → {pages: [每页文字], n_pages, chars, engine, warnings, preview, sections: [{title, kind, page, chars}]}
POST /api/repro/extract       {pages: [...] | text, mode: "preview"|"rules"|"ai", budget?: 发给 AI 的字数上限,
                               prompt?: 本次使用的阅读提示（缺省用保存的提示）, use_cache?: true}
      mode = "preview" → {sections, skipped, text, chars, est_tokens_in, est_tokens_out, total_chars, budget, system}
                         （不调用 AI：先给你看会发出去哪些章节、大约多少 token）
      mode = "rules"   → {extraction, source: "rules", notice}
      mode = "ai"      → {extraction, source: "ai"|"rules", cached, sent: {...}, ai_error?, raw?, notice}
POST /api/repro/prompts_get   {}                     → {default, current, custom, guard, path}
POST /api/repro/prompts_save  {prompt} | {reset: true} → 同上
POST /api/repro/plan          {extraction, options?: {precision: fast|std|fine|paper, seed, tolerance_pct,
                               limit_modes: {图序号: paper|calibrate}, custom_methods: {图序号: custom_xxx},
                               h_overrides: {图序号: h}, shift_unit: sigma|sigma_xbar, tau}}
      → {plan}（含 assumptions、estimate、custom_requests：对不上的统计量可直接发到 /api/method/ai_draft）
POST /api/repro/run           {plan, extraction?, tolerance_pct?}
      → {result, compare?}（给了 extraction 时顺便对照）。工作量超过上限时报错，先看 plan.estimate。
POST /api/repro/compare       {extraction, plan, result, tolerance_pct?} → {compare}
POST /api/repro/export        {extraction, plan, result, compare?, save?: true}
      → {csv: {filename, text}, json: {filename, text}, saved: 记录保存路径}
POST /api/repro/card          {extraction, plan?, compare?, markdown?: 你改过的卡片文字, save?: false, overwrite?: false}
      → {id, filename, markdown, saved, exists, path, dir}
"""
from __future__ import annotations

import base64
import binascii
import re
from typing import Any, Callable, Dict, List

from . import pdftext, repro
from .api import InputError, bad_request

MAX_B64 = int(pdftext.MAX_BYTES * 4 / 3) + 1024
MAX_PAGES_IN = pdftext.MAX_PAGES
MAX_TEXT_IN = pdftext.MAX_TEXT_CHARS


def _pages(req: Dict[str, Any]) -> List[str]:
    pages = req.get("pages")
    if isinstance(pages, list) and pages:
        if len(pages) > MAX_PAGES_IN:
            raise InputError(f"最多 {MAX_PAGES_IN} 页")
        out = [str(p or "") for p in pages]
        if sum(len(p) for p in out) > MAX_TEXT_IN:
            raise InputError(f"文字太长（超过 {MAX_TEXT_IN:,} 个字符）")
        return out
    text = req.get("text")
    if isinstance(text, str) and text.strip():
        try:
            return pdftext.text_from_paste(text)["pages"]
        except pdftext.PdfTextError as e:
            raise InputError(str(e))
    raise InputError("还没有论文文字：请先在 ① 上传 PDF 或粘贴文字")


def _summary(pages: List[str]) -> List[Dict[str, Any]]:
    return [{k: s[k] for k in ("title", "kind", "page", "chars")} for s in repro.segment(pages)]


def extract_text_api(req: Dict[str, Any]) -> Dict[str, Any]:
    b64 = req.get("pdf_base64")
    if isinstance(b64, str) and b64.strip():
        b64 = b64.strip()
        if b64.startswith("data:"):
            b64 = b64.split(",", 1)[-1]
        if len(b64) > MAX_B64:
            raise InputError(f"PDF 太大（上限 {pdftext.MAX_BYTES // 1048576} MB）。" + pdftext.PASTE_HINT)
        try:
            data = base64.b64decode(re.sub(r"\s", "", b64), validate=True)
        except (binascii.Error, ValueError):
            raise InputError("上传的文件内容不对（base64 解码失败），请重新选择文件")
        engine = req.get("engine") if req.get("engine") in ("auto", "stdlib") else "auto"
        try:
            res = pdftext.extract_pdf_text(data, engine)
        except pdftext.PdfTextError as e:
            raise InputError(str(e))
    else:
        text = req.get("text")
        if not isinstance(text, str) or not text.strip():
            raise InputError("请上传 PDF 文件，或把论文文字粘贴进来")
        try:
            res = pdftext.text_from_paste(text)
        except pdftext.PdfTextError as e:
            raise InputError(str(e))
    pages = res["pages"]
    return {"pages": pages, "n_pages": res["n_pages"], "chars": res["chars"], "engine": res["engine"],
            "warnings": res.get("warnings", []), "preview": res["text"][:1500],
            "filename": str(req.get("filename") or "")[:200], "sections": _summary(pages)}


RULES_NOTICE = "这是按规则自动找到的部分结果：请逐项核对、补全（尤其是表格的列名、偏移量和各图的参数）。"
AI_NOTICE = "以下由 AI 按论文片段抽取，并用规则结果补了空缺：请对照原文逐项核对（每项旁边有出处）。"


def extract_api(req: Dict[str, Any]) -> Dict[str, Any]:
    pages = _pages(req)
    mode = req.get("mode", "rules")
    budget = repro.TEXT_BUDGET
    if req.get("budget") not in (None, ""):     # 填了就要在范围内：以前 100、1e9 都被悄悄换成上下限或默认值
        b = repro._f(req.get("budget"), 2000, repro.TEXT_BUDGET_MAX)
        if b is None:
            raise InputError(f"最多发送的字数须在 2000–{repro.TEXT_BUDGET_MAX} 之间", field="budget")
        budget = int(b)
    prompt = req.get("prompt") if isinstance(req.get("prompt"), str) else None
    if prompt is not None and len(prompt) > 20000:
        raise InputError("阅读提示太长（最多 20000 字）")
    if mode == "preview":
        m = repro.ai_messages(pages, budget, prompt)
        return {k: m[k] for k in ("sections", "skipped", "text", "chars", "est_tokens", "est_tokens_in",
                                  "est_tokens_out", "total_chars", "budget", "system")}
    if mode == "rules":
        return {"extraction": repro.extract_rules(pages), "source": "rules", "notice": RULES_NOTICE}
    if mode == "ai":
        r = repro.extract_ai(pages, budget, prompt, use_cache=req.get("use_cache", True) is not False)
        r["notice"] = AI_NOTICE if r["source"] == "ai" else RULES_NOTICE
        return r
    raise bad_request("复现方式")


def prompts_get_api(req: Dict[str, Any] = None) -> Dict[str, Any]:
    return repro.get_prompts()


def prompts_save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return repro.save_prompt(req.get("prompt"), bool(req.get("reset")))


def _ext(req: Dict[str, Any]) -> Dict[str, Any]:
    ext = req.get("extraction")
    if not isinstance(ext, dict):
        raise InputError("缺少抽取结果：请先完成 ② 和 ③")
    return ext


def plan_api(req: Dict[str, Any]) -> Dict[str, Any]:
    opts = req.get("options") if isinstance(req.get("options"), dict) else {}
    return {"plan": repro.build_plan(_ext(req), opts)}


def run_api(req: Dict[str, Any]) -> Dict[str, Any]:
    plan = req.get("plan")
    if not isinstance(plan, dict):
        raise InputError("缺少复现方案：请先在 ④ 生成方案")
    repro.tolerance_arg(req.get("tolerance_pct"))     # 容差填错先报，不用等复现跑完
    res = repro.run_plan(plan)
    out: Dict[str, Any] = {"result": res}
    if isinstance(req.get("extraction"), dict):
        out["compare"] = repro.compare(req["extraction"], plan, res, req.get("tolerance_pct"))
    return out


def compare_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return {"compare": repro.compare(_ext(req), req.get("plan") or {}, req.get("result"), req.get("tolerance_pct"))}


def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    res = req.get("result")
    if not isinstance(res, dict):
        raise InputError("缺少运行结果：请先在 ⑤ 运行复现")
    cmp = req.get("compare") if isinstance(req.get("compare"), dict) else None
    return repro.export_record(_ext(req), req.get("plan") or {}, res, cmp, save=req.get("save", True) is not False)


def card_api(req: Dict[str, Any]) -> Dict[str, Any]:
    md = req.get("markdown")
    if isinstance(md, str) and md.strip():
        fm = repro.parse_front_matter(md)
        card = {"id": fm.get("id") or "", "filename": f"{fm.get('id') or 'card'}.md", "markdown": md}
    else:
        card = repro.card_markdown(_ext(req), req.get("plan") if isinstance(req.get("plan"), dict) else None,
                                   req.get("compare") if isinstance(req.get("compare"), dict) else None)
    out = {**card, "saved": False, "exists": (repro.cards_dir() / card["filename"]).exists() if card["id"] else False,
           "path": None, "dir": str(repro.cards_dir())}
    if req.get("save"):
        r = repro.save_card(card["markdown"], None, bool(req.get("overwrite")))
        out.update({k: r[k] for k in ("saved", "exists", "path", "id")})
        out["filename"] = f"{r['id']}.md"
        if r.get("note"):
            out["note"] = r["note"]
    return out


ROUTES: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "/api/repro/extract_text": extract_text_api,
    "/api/repro/extract": extract_api,
    "/api/repro/prompts_get": prompts_get_api,
    "/api/repro/prompts_save": prompts_save_api,
    "/api/repro/plan": plan_api,
    "/api/repro/run": run_api,
    "/api/repro/compare": compare_api,
    "/api/repro/export": export_api,
    "/api/repro/card": card_api,
}
# 由 server.py 并入 BIG_BODY（PDF 以 base64 上传，30 MB 的文件约 40 MB）
BIG_BODY = {"/api/repro/extract_text": 42 * 1024 * 1024, "/api/repro/extract": 8 * 1024 * 1024,
            "/api/repro/prompts_save": 256 * 1024, "/api/repro/plan": 2 * 1024 * 1024,
            "/api/repro/run": 2 * 1024 * 1024, "/api/repro/compare": 8 * 1024 * 1024,
            "/api/repro/export": 16 * 1024 * 1024, "/api/repro/card": 4 * 1024 * 1024}
