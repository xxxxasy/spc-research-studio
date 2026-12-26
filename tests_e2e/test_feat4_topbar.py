"""顶栏和英文字体：页面路径（面包屑）里的当前页名在各种窗口宽度下都完整显示；英文界面里的弯引号用拉丁字体（不出现半个字宽的空白）。

逐个宽度（1920、1600、1440、1280、1000、700、480 像素）、中英文各一遍，把 28 个页面挨个打开，量：
- 当前页名有没有被截断（要的宽度 > 给的宽度）；
- 顶栏右侧按钮有没有顶出窗口；
- 是否已切成“只留图标”的紧凑顶栏（只记录）。
每个宽度截一张顶栏图（页名最长的那页），再截一张整窗图。
"""
from __future__ import annotations

import json
import time

import pytest

from conftest import OUT, SHOTS

WIDTHS = [1920, 1600, 1440, 1280, 1000, 700, 480]

MEASURE_JS = r"""(key) => new Promise(res => {
  showTab(key);
  requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => {
    const bar = document.querySelector('.topbar'), c = bar.querySelector('.crumb'), b = document.getElementById('crumb'), a = document.getElementById('crumbHome');
    const acts = bar.querySelector('.topactions'), r = acts.getBoundingClientRect();
    res({ key, text: b.textContent.trim(), need: b.scrollWidth, have: b.clientWidth, cut: b.scrollWidth > b.clientWidth + 1 || b.scrollHeight > b.clientHeight + 1, wrap: bar.classList.contains('tb-wrap'),
          homeCut: a.offsetParent === null || a.scrollWidth > a.clientWidth + 1, homeW: a.clientWidth, compact: bar.classList.contains('tb-compact'),
          actsRight: Math.round(r.right), actsBottom: Math.round(r.bottom), barBottom: Math.round(bar.getBoundingClientRect().bottom),
          vw: window.innerWidth, title: c.getAttribute('title') || '' });
  })));
})"""

QUOTE_JS = r"""() => {
  const host = document.querySelector('main section.tab:not(.hidden)') || document.body;
  const mk = t => { const s = document.createElement('span'); s.textContent = t; s.style.whiteSpace = 'pre'; host.appendChild(s); const w = s.getBoundingClientRect().width; s.remove(); return w; };
  const fs = parseFloat(getComputedStyle(host).fontSize);
  return { fs, open: mk('\u201c'), close: mk('\u201d'), dash: mk('\u2014'), straight: mk('"'), ff: getComputedStyle(host).fontFamily };
}"""


@pytest.mark.parametrize("lang", ["zh", "en"], indirect=True)
def test_feat4_topbar_fit(ui, lang):
    """各窗口宽度下当前页名完整显示，顶栏按钮不顶出窗口"""
    page = ui.page
    keys = page.evaluate("() => Object.keys(PAGE_TITLES)")
    rows = []
    for w in WIDTHS:
        page.set_viewport_size({"width": w, "height": 900})
        time.sleep(0.3)
        res = [page.evaluate(MEASURE_JS, k) for k in keys]
        rows += [dict(r, width=w) for r in res]
        cut = [r for r in res if r["cut"]]
        out = [r for r in res if r["actsRight"] > r["vw"] + 1]
        ui.note(f"{w} 像素：{len(keys)} 页里页名被截断 {len(cut)} 页，按钮顶出窗口 {len(out)} 页，紧凑顶栏 {sum(r['compact'] for r in res)} 页，"
                f"“SPC 科研控制台”被缩短或不显示 {sum(r['homeCut'] for r in res)} 页，页名折行 {sum(r['wrap'] for r in res)} 页")
        ui.check(not cut, f"{w} 像素宽时当前页名被截断：" + "；".join(f"{r['text']}（要 {r['need']}，给 {r['have']}）" for r in cut[:8]))
        ui.check(not out, f"{w} 像素宽时顶栏按钮顶出窗口：" + "；".join(f"{r['text']}（右边到 {r['actsRight']}）" for r in out[:5]))
        longest = max(res, key=lambda r: r["need"])["key"]
        page.evaluate(MEASURE_JS, longest)
        bar = page.locator("header.topbar").bounding_box()
        name = f"{ui.name}--顶栏-{w}px-{longest}.png"
        page.screenshot(path=str(SHOTS / name), clip={"x": 0, "y": 0, "width": w, "height": min(900, bar["y"] + bar["height"] + 8)})
        ui.shots.append(name)
        if w in (1600, 1000, 480):
            ui.shot(f"整窗-{w}px-{longest}")
    page.set_viewport_size({"width": 1600, "height": 1000})
    if lang == "en":
        q = page.evaluate(QUOTE_JS)
        ui.note(f"英文界面字号 {q['fs']} 像素：左弯引号宽 {q['open']:.1f}、右弯引号宽 {q['close']:.1f}、长破折号宽 {q['dash']:.1f}、直引号宽 {q['straight']:.1f}；字体 {q['ff'][:80]}")
        ui.check(q["open"] < 0.6 * q["fs"] and q["close"] < 0.6 * q["fs"],
                 f"英文界面里弯引号是全角字形（宽 {q['open']:.1f} / {q['close']:.1f} 像素，字号 {q['fs']}），两边会空出半个字宽")
    d = OUT / "feat4_topbar"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{lang}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
