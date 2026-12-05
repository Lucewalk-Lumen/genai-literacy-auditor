---
name: code-smoke
description: 对学生提交包内的脚本执行沙箱模拟运行验证：语法编译→网络依赖检测→--help 冒烟→自测脚本隔离执行。产出逐脚本状态清单（exit code + 输出首行），供 D1 任务完成度取证。触发词：沙箱、smoke、模拟运行、跑一遍、实测脚本。
description_zh: 学生脚本沙箱模拟运行验证（编译/网络检测/冒烟/自测）。
description_en: Sandbox smoke-run validation for student scripts (compile, netcheck, help smoke, selftest).
display_name: 脚本沙箱实测
display_name_en: Code Smoke
category: 10-ProjectQuality
version: 1.1.0
author: GenAI Course Teaching Team
---

# 脚本沙箱实测（code-smoke）

> 教学场景硬要求（真实测评确立）：**审学生代码必须沙箱模拟运行验证，不能仅静态分析下结论**——静态推导与实际运行可能相反，只做静态分析会得出不准确结论。

## 协议（五步，逐脚本）

1. **compile 语法门**：`py_compile` 编译，失败即记 FAIL（该项脚本不可用）。
2. **NETCHECK 网络检测**：脚本 import 了网络模块（requests/urllib/http.client/httpx/aiohttp/socket）→ 标记 ONLINE，**不执行主体**（仅允许 --help）——避免测评环境误发外部请求。
3. **HELP 冒烟**：`--help` 入口冒烟（30s 超时），验证 argparse 入口可用；
4. **SELFTEST 自测**：文件名含 verify/gates/selftest/test → **在真实包根原位执行**（120s 超时）；
5. **EDGE 边界输入**：自测类脚本补测四类标准边界（空串参数/不存在路径/空文件/非法内容文件），EXIT_2 视为正确拒绝，其余异常记 EDGE_WARN——回应「SMOKED≠功能正确」的能力边界。

## 判定（六类 verdict，脚本与文档同源）

| verdict | 含义 | 测评联动 |
|---------|------|----------|
| `BROKEN` | 编译失败 | D1 实测扣分证据 |
| `SELFTEST_FAIL` | 自测/门禁脚本非零退出、超时或未启动 | D1 实测扣分证据 |
| `HELP_FAIL` | 无自测类脚本的 `--help` 崩溃/超时/未启动 | D1 实测扣分证据 |
| `ONLINE_ONLY_HELP` | 联网脚本仅完成冒烟（主体不执行） | 不扣分，注明环境限制 |
| `SMOKED` | 实测完成且退出码为 0 | D1 实测加分证据 |
| `EDGE_WARN` | 入口正常但边界输入（空串/不存在路径/空文件/非法内容）下异常 | D1 健壮性存疑证据，交测评 agent 结合证据判读 |

> **能力边界（重要）**：`SMOKED` 只代表**入口可达**（能编译、能启动、退出码为 0），**不等于功能正确**——边界输入下的行为缺陷（如非法时间值写入输出文件）本协议测不出。功能正确性须由测评 agent 针对关键脚本**补充边界输入测试**（正常值/非法值/空值），结论计入 D1/D3 证据。

## 纪律

- 每条结果必须记录 exit code + stdout/stderr 首行，**禁止只打印"已完成"**。
- **永不删除学生文件**；沙箱副本用完即清；包根原位运行仅限门禁/自测类脚本（它们本身是只读自检器）。
- ONLINE 标记不是扣分——很多正当脚本需要连接器/网络，仅表示本环境不执行。
- 脚本崩溃/超时 → 如实记录，不做推测性解释；结论归 agent 结合上下文判定。

## 用法

```bash
# 对整个提交包（目录，已解压）跑沙箱实测
python3 scripts/smoke_runner.py <包目录>

# 只测指定脚本
python3 scripts/smoke_runner.py --single <脚本路径>
```

输出：逐脚本六类 verdict + JSON 汇总（counts 字段），供测评报告 D1 证据引用。
