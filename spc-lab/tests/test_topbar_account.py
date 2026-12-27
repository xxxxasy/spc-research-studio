"""顶栏精简与左下角账号入口（第 4 轮反馈：顶栏太挤、账号放左下角、“推荐下一步”打开后中间一列被挤窄）。"""
import re
import unittest
from pathlib import Path

STATIC = Path(__file__).resolve().parents[1] / "spc_lab" / "studio" / "static"


def read(name):
    return (STATIC / name).read_text(encoding="utf-8")


class TopbarTests(unittest.TestCase):
    def test_topbar_groups_project_actions_in_one_menu(self):
        html = read("index.html")
        top = html[html.index('<header class="topbar">'):html.index("</header>")]
        self.assertIn('id="projMenuBtn"', top)
        menu = top[top.index('id="projMenu"'):]
        menu = menu[:menu.index("</span>")]
        self.assertIn('id="topProjSave"', menu)
        self.assertIn('id="topProjOpen"', menu)
        # 顶栏里直接露出的按钮：项目文件、帮助、语言、推荐下一步（图表样式由 figstyle.js 插在语言按钮前）
        visible = re.findall(r'<button id="(\w+)" class="btn-small', top)
        self.assertEqual(visible, ["projMenuBtn", "helpMenuBtn", "langBtn", "nextBtn"])

    def test_topbar_stays_on_one_line(self):
        css = read("console.css")
        self.assertRegex(css, r"\.crumb \{[^}]*white-space:nowrap[^}]*text-overflow:ellipsis")
        self.assertRegex(css, r"\.topactions \{[^}]*flex-wrap:nowrap")
        self.assertRegex(read("projectx.js"), r"\.topactions\{[^}]*flex-wrap:nowrap")

    def test_next_panel_only_pushes_content_on_wide_windows(self):
        css, js = read("console.css"), read("common.js")
        wide = re.search(r"@media \(min-width:(\d+)px\) \{\s*body\.nextopen \.shell", css)
        narrow = re.search(r"@media \(max-width:(\d+)px\) \{\s*\.nextpanel", css)
        self.assertTrue(wide and narrow)
        lo, hi = int(narrow.group(1)), int(wide.group(1))
        self.assertEqual(lo + 1, hi)
        # 并排时中间一列至少约 960 像素：窗口宽 − 左侧栏 232 − 推荐栏 280
        self.assertGreaterEqual(hi - 232 - 280, 960)
        self.assertEqual(js.count(f"(max-width: {lo}px)"), 2)

    def test_tour_points_at_project_menu(self):
        self.assertIn('target: ["#projMenuBtn"]', read("tour.js"))


class AccountCornerTests(unittest.TestCase):
    def test_account_lives_in_sidebar_footer_not_topbar(self):
        js = read("account.js")
        self.assertIn('document.querySelector(".sidefoot")', js)
        self.assertNotIn("bar.insertBefore(wrap", js)
        for need in ('"acctBtn"', "acctmenu", "账号与安全", "退出登录", "密码锁", '"lockState"'):
            self.assertIn(need, js)
        for old in ("数据只在这台电脑，不会上传", "本机使用"):      # 点了没反应的说明文字已经换成“密码锁”按钮
            self.assertNotIn(old, js)
        css = read("console.css")
        self.assertIn(".acctmenu {", css)
        self.assertRegex(css, r"\.acctmenu \{[^}]*bottom:")   # 菜单向上弹出，不会出屏幕

    def test_lock_button_goes_to_the_form(self):
        """点“密码锁”：打开“我的偏好”，滚到密码锁这一块，并且页面里真有放它的位置"""
        js = read("account.js")
        fn = js[js.index("  function openSettings() {"):js.index("  async function logout() {")]
        self.assertIn('goPage("profile")', fn)
        self.assertIn('getElementById("accountBox")', fn)
        self.assertIn("window.scrollTo(", fn)
        self.assertIn('id: "accountBox"', js)
        html = read("index.html")
        self.assertIn('id="lockHost"', html[html.index('id="tab-profile"'):])

    def test_manual_points_to_corner(self):
        doc = (STATIC.parents[3] / "docs" / "使用手册.md").read_text(encoding="utf-8")
        self.assertNotIn("点右上角的“账号与安全”按钮", doc)
        self.assertNotIn("左下角的账号入口", doc)
        self.assertIn("点左下角的“密码锁”", doc)


if __name__ == "__main__":
    unittest.main()
