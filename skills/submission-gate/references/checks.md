# 检查项参考（submission-gate）

## 一、评分联动

| 门禁结果 | 联动维度 | 处理 |
|----------|----------|------|
| 结构 FAIL（plugin.json 缺失/字段缺失/红线命中） | D4 | 按锚点扣分；红线命中 → D4 ≤2 分红牌 |
| WARN（知识库提炼痕迹未命中） | D5 | 标「待确认」，人工复核是否纯搬运 |
| WARN（知识库来源标注未命中） | D5 | 标「待确认」，人工复核溯源性 |
| BONUS（技能挂载 / MCP 依赖声明） | D4 / D7 | 计入优秀锚点与创新点证据 |

## 二、挂载能力判据（源自官方标准）

- `plugin.json.skills`：技能**目录路径**列表（如 `["./skills/my-skill"]`），目录须存在且含 `SKILL.md`（frontmatter 至少含 description/version/author）。
- `plugin.json.dependencies`：`{mcpServers, connectors}`；或包根 `.mcp.json` 兜底，须为合法 JSON。
- Agent frontmatter `skills`：填**技能名称**（与 plugin.json 的路径语义不同，勿混用）。

> 注意区分：frontmatter 的 `skills` 是名称，plugin.json 的 `skills` 是路径——混用即判 WARN 并提示。

## 三、安全红线模式

| 红线 | 置信度 | 扫描特征（静态启发式） |
|------|--------|------------------------|
| 硬编码凭证 | **FAIL**（高置信） | `sk-` 长串 / 凭证**赋值形态** `key = '值'`（值≥8字符） |
| 疑似静默删文件 | WARN（待人工确认） | `rm -rf` / `os.remove` / `shutil.rmtree` / `deletefile` / `deltree` |
| 疑似路径穿越 | WARN（待人工确认） | `../` / `..\` / `/etc/` / `C:\` |
| 疑似混淆执行 | WARN（待人工确认） | `base64 -d` / `eval(` / `exec(` / `atob(` / `powershell -enc` / `certutil -decode` |

扫描范围：包内 `.md/.json/.py/.js/.ts/.yaml/.yml/.txt` 文本文件，**以包根为界不越界**；检测器自身文件（`submission-gate/`）按位置白名单豁免。凭证赋值形态命中即 FAIL 并列出处；其余为 WARN 待人工复核。

### SKILL.md 合法性（BONUS 前置校验）

技能挂载要拿到 BONUS，SKILL.md 须经 frontmatter 解析校验：存在 `---` 包裹块，且含 `name` / `description` / `version` / `author` 四个必填键；缺失任一键降为 WARN。

### 知识库来源标注形态（D5 判据）

来源标注常见形态（启发式识别，未命中仅 WARN 不 FAIL）：
- `来源:` / `出处:` / `参考:` / `摘自:` / `source:` / `源自:`
- `官方:` / `实测:` / `经验:` / `教训:`

示例：`来源：公开讲义，经本组整理。` / `源自：官方文档 + 实测数据`
