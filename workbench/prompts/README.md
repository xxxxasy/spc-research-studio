# 研究模板与提示文本

当前发布版为无需 API 的本地模板模式，没有模型系统提示词或 API 密钥。运行时模板与界面提示均包含在源码中。

- `../src/research.js`：通用 SPC 与因果效应模板的研究问题、设计、理论草稿、假设、实证、评价和限制。
- `../src/research-protocol.js`：规范检查、字段标签和逐次记录审计规则。
- `../src/research-ui.js`：主题分类、表单提示、外部任务格式和 API 预留窗口。
- `../src/research-rules/spec.json`：结构化研究规格模板。
- `../src/research-rules/provenance.json`：应用采用的规则版本与来源哈希。
- `research-rules-source/`：上述来源清单中可取得的本地规则原文，供追溯和修改参考，不属于运行依赖；不包含其引用的论文全文或其他未使用资源。
- `source-verification.json`：来源原文与站点记录的哈希比对。

其他界面文案保留在 src 下的页面及脚本原文件中。API 窗口仅记录连接偏好，不调用服务。未发布的 API 草稿不属于本次发布源码。
