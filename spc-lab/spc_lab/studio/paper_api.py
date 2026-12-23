"""“论文导出”页的网页接口（都只在本机运行；只有文献核查和 DOI 核对会联网，且默认关闭/可关）。

POST /api/paper/list      {}                       → {papers: [{id, title, updated, created, blocks, lang}], chapters}
POST /api/paper/get       {id}                     → {paper, numbering}
POST /api/paper/save      {paper: {id?, title, author, lang, chapters, provenance}}
                                                   → {paper, numbering, notes}；不给 id 时新建（chapters 可省略，自动生成 8 章）
POST /api/paper/delete    {id}                     → {deleted: bool}
POST /api/paper/preview   {paper}                  → {numbering, notes}（不保存；给“编号预览”用）
POST /api/paper/autofill  {source, lang?, ran_at?, …}
      source = "sweep"    {result: ARL 扫描结果, svg?: ARL 曲线 SVG}
             = "method"   {id: 自定义统计量编号, calibration?: {h, arl0, arl0_se, target, n_runs, seed}}
             = "builtin"  {chart: 控制图库里的方法键，例如 ewma}
             = "health"   {result: 数据体检结果} 或 {dataset, columns?, …}（重新体检）
             = "analysis" {results: [{title, interpretation?, table?: {headers, rows}, config?}]}
             = "repro"    {compare: 论文复现的对照结果, plan?, result?: {config: {seed}}, meta?: 论文题录}
                                                   → {chapter, blocks, provenance}（不保存：网页把块插进章节、
                                                      把 provenance 加进 paper.provenance 后再保存）
POST /api/paper/export    {id | paper, format: "latex"|"markdown"|"docx"|"preview", rasters?: {图键: {png?, jpeg?}}, dpi?}
                                                   latex：Overleaf 可直接上传的压缩包（main.tex、refs.bib、figures/、latexmkrc、README.md）
                                                   markdown：Pandoc 风格压缩包；docx：Word（原生公式）；preview：打印预览 HTML（不是交付稿）
                                                   → {filename, mime, base64, bytes, warnings, cited?, text?, bib?, files?, html?}
POST /api/paper/litcheck  {enabled: true, description?, keywords?, sources?, max_results?, top?, ai?}
                                                   → {keywords, query, sources: {名: {ok, count|error}}, results, privacy_note, ai_summary?}
POST /api/paper/intro     {outline, card_ids?, vault?, folder?, use_ai?, verify_doi?, lang?}
                                                   → mode="skeleton": {skeleton}；mode="ai": {paragraphs, markdown, latex, bib, cited, dropped, …}
"""
from __future__ import annotations

from typing import Any, Callable, Dict

from . import intro, litcheck, paper
from .api import InputError, bad_request


def _lang(req: Dict[str, Any]) -> str:
    return "en" if req.get("lang") == "en" else "zh"


def list_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return {"papers": paper.list_papers(),
            "chapters": [{"key": k, "zh": zh, "en": en} for k, zh, en in paper.CHAPTERS]}


def get_api(req: Dict[str, Any]) -> Dict[str, Any]:
    p = paper.get_paper(req.get("id"))
    return {"paper": p, "numbering": paper.numbering(p)}


def save_api(req: Dict[str, Any]) -> Dict[str, Any]:
    d = req.get("paper")
    if not isinstance(d, dict):
        raise InputError("缺少论文内容，请刷新页面后再试")
    p, notes = paper.save_paper(d)
    return {"paper": p, "numbering": paper.numbering(p), "notes": notes}


def delete_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return {"deleted": paper.delete_paper(req.get("id"))}


def preview_api(req: Dict[str, Any]) -> Dict[str, Any]:
    p, notes = paper.clean_paper(req.get("paper"))
    return {"numbering": paper.numbering(p), "notes": notes}


def autofill_api(req: Dict[str, Any]) -> Dict[str, Any]:
    src = req.get("source")
    lang = _lang(req)
    ran_at = str(req.get("ran_at") or "")[:40]
    if src == "sweep":
        return paper.autofill_sweep(req.get("result"), req.get("svg"), lang, ran_at)
    if src == "method":
        return paper.autofill_method(mid=req.get("id"), calibration=req.get("calibration"), lang=lang)
    if src == "builtin":
        if not isinstance(req.get("chart"), str) or not req.get("chart"):
            raise InputError("请选择一个内置控制图", field="chart")
        return paper.autofill_method(chart=req.get("chart"), lang=lang)
    if src == "health":
        return paper.autofill_health(req.get("result"), req, lang, ran_at)
    if src == "analysis":
        return paper.autofill_analysis(req.get("results"), lang, ran_at)
    if src == "repro":
        return paper.autofill_repro(req.get("compare"), req.get("plan"), req.get("result"), req.get("meta"), lang, ran_at)
    raise bad_request("要填入的结果来源")


def export_api(req: Dict[str, Any]) -> Dict[str, Any]:
    p = req.get("paper") if isinstance(req.get("paper"), dict) else paper.get_paper(req.get("id"))
    return paper.export(p, req.get("format"), req.get("rasters"), req.get("dpi", 300))


def litcheck_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return litcheck.litcheck(req)


def intro_api(req: Dict[str, Any]) -> Dict[str, Any]:
    return intro.write_intro(req)


ROUTES: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "/api/paper/list": list_api,
    "/api/paper/get": get_api,
    "/api/paper/save": save_api,
    "/api/paper/delete": delete_api,
    "/api/paper/preview": preview_api,
    "/api/paper/autofill": autofill_api,
    "/api/paper/export": export_api,
    "/api/paper/litcheck": litcheck_api,
    "/api/paper/intro": intro_api,
}
# 带 SVG 图和位图的请求较大（仍只在本机传输）；server.py 并入 BIG_BODY
BIG_BODY = {"/api/paper/save": 30 * 1024 * 1024, "/api/paper/preview": 30 * 1024 * 1024,
            "/api/paper/autofill": 30 * 1024 * 1024, "/api/paper/export": 30 * 1024 * 1024,
            "/api/paper/litcheck": 256 * 1024, "/api/paper/intro": 256 * 1024}
