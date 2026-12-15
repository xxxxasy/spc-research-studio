// SPC 科研控制台 · 在线演示的后台计算线程（模块 Worker）。
// 载入 Pyodide 和 numpy，把控制台的 Python 包解压到浏览器的内存文件系统，然后按网址调用接口。
// 只接受来自本页面 demo-shim.js 的消息；不访问除 Pyodide 下载地址和本站文件以外的任何网络地址。

let py = null;
let readyResolve, readyReject;
const ready = new Promise((res, rej) => { readyResolve = res; readyReject = rej; });
ready.catch(() => {});

const progress = (text) => postMessage({ type: "progress", text });

async function boot(pyodideURL, bundleURL) {
  if (!pyodideURL || !/^https:\/\//.test(pyodideURL)) throw new Error("缺少 Pyodide 下载地址");
  progress("正在下载 Python 运行环境（Pyodide）…");
  const { loadPyodide } = await import(pyodideURL + "pyodide.mjs");
  py = await loadPyodide({ indexURL: pyodideURL });
  progress("正在载入 numpy…");
  await py.loadPackage("numpy");
  progress("正在载入控制台程序和示例数据…");
  const r = await fetch(bundleURL);
  if (!r.ok) throw new Error("下载控制台程序失败（" + r.status + "）");
  const buf = await r.arrayBuffer();
  py.unpackArchive(buf, "zip", { extractDir: "/home/pyodide/spc" });
  py.runPython(`
import os, sys
os.environ["SPC_LAB_DEMO"] = "1"
os.environ["SPC_LAB_HOME"] = "/home/pyodide/.spc-lab"
os.environ["SPC_LAB_RESOURCES"] = "/home/pyodide/spc"
os.environ["SPC_LAB_KNOWLEDGE"] = "/home/pyodide/spc/docs/knowledge/papers"
sys.path.insert(0, "/home/pyodide/spc/spc-lab")
from spc_lab.studio import demo as _spc_demo
_spc_boot = _spc_demo.boot()

def _spc_call(method, path, body, filename):
    if hasattr(body, "to_py"):
        body = body.to_py()
    if isinstance(body, memoryview):
        body = bytes(body)
    code, text = _spc_demo.dispatch(method, path, body, filename)
    return f"{code}\\n{text}"
`);
  readyResolve();
  postMessage({ type: "ready" });
}

async function handle(m) {
  await ready;
  let out;
  try {
    const fn = py.globals.get("_spc_call");
    out = fn(m.method, m.path, m.body === undefined ? null : m.body, m.filename || "");
    fn.destroy();
  } catch (e) {
    out = "500\n" + JSON.stringify({ error: "计算出错：" + (e && e.message ? e.message.split("\n").slice(-3).join(" ") : e) });
  }
  const i = out.indexOf("\n");
  postMessage({ id: m.id, status: Number(out.slice(0, i)), text: out.slice(i + 1) });
}

// 一次只算一个请求（Python 只有一个线程），按到达顺序排队
let queue = Promise.resolve();
onmessage = (ev) => {
  const m = ev.data || {};
  if (m.type === "init") {
    boot(m.pyodide, m.bundle).catch((e) => {
      readyReject(e);
      postMessage({ type: "fatal", text: String(e && e.message ? e.message : e) });
    });
    return;
  }
  if (typeof m.id !== "number") return;
  queue = queue.then(() => handle(m)).catch(() => {
    postMessage({ id: m.id, status: 503, text: JSON.stringify({ error: "在线演示的计算引擎没能启动，请刷新页面重试" }) });
  });
};
