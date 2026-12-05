---
name: submission-gate
description: 对学生提交的专家/专家团安装包做结构层门禁预检（plugin.json 合规、头像可达、知识库提炼判据、安全红线扫描、挂载能力加分项），产出真实 PASS/FAIL/WARN/BONUS 清单。触发词：预检、门禁、结构检查、submission gate。
description_zh: 学生提交包结构层门禁预检，含挂载能力加分项检查。
description_en: Structural pre-check gate for student expert packages, with capability-bundling bonus checks.
display_name: 提交包结构门禁
display_name_en: Submission Gate
category: 10-ProjectQuality
version: 1.1.0
author: GenAI Course Teaching Team
---

# 提交包结构门禁（submission-gate）

对学生提交的专家/专家团安装包执行**结构层预检**，产出真实清单（每条 PASS/FAIL/WARN/BONUS + 证据），绝不只打印"已完成"。

## 使用方法

```bash
# 对单个包（目录或 zip）做预检
python3 scripts/gate_preflight.py <包路径>

# 变异自证（证明门禁能真绿、能真红）
python3 scripts/gate_preflight.py --self-test
```

## 检查项

**合规项（FAIL 影响裁定）**：plugin.json 存在且可解析、必填字段、expertType 合法、displayDescription.zh 40–50 字、tags/quickPrompts 各 3 个、defaultInitPrompt==quickPrompts[0]、categoryId 属 15 类枚举、plugin==name、agent 定义可达、avatar 可达、专家团 teamInfo/members、安全红线（硬编码凭证→FAIL；静默删文件/路径穿越/混淆执行→低置信 WARN 待人工确认）。

**判据项（WARN = 待人工确认）**：知识库存在、有索引/README、有提炼痕迹（启发式，未命中仅 WARN 不 FAIL）、有来源标注（启发式，识别 `来源:/出处:/参考:/摘自:/source:/源自:/官方:/实测:/经验:/教训:` 等形态，未命中仅 WARN 不 FAIL）。

**加分项（BONUS，不FAIL、只加分）**：
- `plugin.json.skills` 声明且技能目录真实存在、SKILL.md frontmatter 合法（经解析校验须含 name/description/version/author，缺字段降为 WARN）；
- `plugin.json.dependencies` 含 `mcpServers`/`connectors` 或包根存在 `.mcp.json` 且为合法 JSON。

## 纪律

- 结论全部由实际文件推导，不硬编码。
- `--self-test` 必须先跑：合规包须 PASS、注入缺陷包须 FAIL 且抓到红线，否则门禁视为失效（防假绿/假红）。
