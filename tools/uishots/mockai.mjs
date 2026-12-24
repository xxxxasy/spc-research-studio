// 本机的假模型服务（OpenAI 兼容格式），只给截图和验收用：不联网、不花钱。
// 第一次提问让控制台真的去算（control_chart / request_delete_datasets），拿到工具结果后写一段固定格式的回答，数字取自工具结果。
import { createServer } from "node:http";
const port = +process.argv[2];
const text = (m) => (typeof m.content === "string" ? m.content : Array.isArray(m.content) ? m.content.map(x => x.text || "").join("") : "");
function answer(messages) {
  const ui = messages.map(m => m.role).lastIndexOf("user"), q = text(messages[ui] || {}), after = messages.slice(ui + 1), tools = after.filter(m => m.role === "tool");
  const call = (name, args) => ({ role: "assistant", content: null, tool_calls: [{ id: "c" + Date.now() + tools.length, type: "function", function: { name, arguments: JSON.stringify(args) } }] });
  const id = (q.match(/\bd\d+\b/) || [])[0] || "d1";
  if (/删/.test(q)) {
    if (!tools.length) return call("request_delete_datasets", { datasets: [id], reason: "这份示例数据已经用不到了" });
    return { role: "assistant", content: "我已提出删除请求，还没有删除任何数据。请在下面的确认框里核对名称和行列数，再决定要不要删。" };
  }
  if (!tools.length) return call("list_datasets", {});
  if (tools.length === 1) return call("control_chart", { dataset: id, chart: "xbar_r", column: "diameter", by: "subgroup" });
  let head = ""; try { const r = JSON.parse(text(tools[1])); head = (r.interpretation && (r.interpretation.headline || (r.interpretation.zh || {}).headline)) || ""; } catch (e) { head = ""; }
  return { role: "assistant", content: (head ? "控制台算出的结论：" + head + "\n\n" : "控制图已经画好。\n\n") + "这是第一阶段的回顾性分析，控制限由全部 25 个子组估计。先查第 20 组前后换料、换班的记录；确认原因后排除这些子组，再重新估计控制限。" };
}
createServer((req, res) => {
  let b = ""; req.on("data", d => { b += d; }); req.on("end", () => {
    res.setHeader("Content-Type", "application/json");
    if (/\/models$/.test(req.url)) { res.end(JSON.stringify({ object: "list", data: [{ id: "mock-model", object: "model" }] })); return; }
    let m; try { m = answer(JSON.parse(b).messages); } catch (e) { m = { role: "assistant", content: "收到。" }; }
    res.end(JSON.stringify({ id: "m", object: "chat.completion", created: 0, model: "mock-model", choices: [{ index: 0, message: m, finish_reason: m.tool_calls ? "tool_calls" : "stop" }], usage: { prompt_tokens: 100, completion_tokens: 40, total_tokens: 140 } }));
  });
}).listen(port, "127.0.0.1", () => console.log("假模型服务", port));
