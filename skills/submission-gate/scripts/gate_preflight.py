#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
gate_preflight.py — 学生提交包·结构层门禁预检

职责：
  对学生提交的「专家/专家团」安装包做结构合规预检，产出真实清单
  （每条 PASS/FAIL + 证据），绝不只打印"已完成"。

用法：
  python gate_preflight.py <path>            # 对单个包（目录或 zip）做预检
  python gate_preflight.py --self-test       # 变异自证：证明它能真红、也能真绿

纪律（来自测评方法论·绿红双证）：
  - 结论全部由实际文件推导，不硬编码。
  - 含 --self-test：构造已知缺陷包要求判红、构造合规包要求判绿，
    自证门禁非恒真（避免"扫描类探针报 0 无意义"）。
"""

import json
import os
import re
import sys
import tempfile
import shutil
import zipfile

CATEGORY_IDS = {
    "01-ProductDesign", "02-Engineering", "03-GameSpatial", "04-DataAI",
    "05-MarketingGrowth", "06-ContentCreative", "07-SalesCommerce",
    "08-FinanceInvestment", "09-OperationsHR", "10-ProjectQuality",
    "11-SecurityCompliance", "12-IndustryConsultant",
}

DISTILL_HINTS = ("提炼", "总结", "对比", "分析", "归纳", "蒸馏", "要点")


def _find_plugin_json(root):
    """返回 plugin.json 的路径（优先 .codebuddy-plugin/，其次根目录）。"""
    candidates = [
        os.path.join(root, ".codebuddy-plugin", "plugin.json"),
        os.path.join(root, "plugin.json"),
    ]
    for c in candidates:
        if os.path.isfile(c):
            return c
    return None


def _open_package(path):
    """若是 zip，解压到临时目录并返回 (real_root, is_temp)。目录则直接返回。"""
    if os.path.isfile(path) and path.lower().endswith(".zip"):
        tmp = tempfile.mkdtemp(prefix="gate_unzip_")
        with zipfile.ZipFile(path) as z:
            z.extractall(tmp)
        # 若解压后顶层只有一个目录，下钻一层（常见打包嵌套）
        entries = [e for e in os.listdir(tmp) if not e.startswith("__MACOSX")]
        if len(entries) == 1 and os.path.isdir(os.path.join(tmp, entries[0])):
            return os.path.join(tmp, entries[0]), True
        return tmp, True
    if os.path.isdir(path):
        return path, False
    return None, False


def run_gate(path):
    """对单个包执行预检，返回结构化结果 dict。"""
    result = {
        "package": path,
        "checks": [],
        "summary": {"pass": 0, "fail": 0, "warn": 0, "bonus": 0},
        "verdict": "UNKNOWN",
        "errors": [],
    }

    def add(check, status, detail=""):
        result["checks"].append({"check": check, "status": status, "detail": detail})
        if status == "PASS":
            result["summary"]["pass"] += 1
        elif status == "FAIL":
            result["summary"]["fail"] += 1
        elif status == "BONUS":
            result["summary"]["bonus"] += 1
        else:
            result["summary"]["warn"] += 1

    root, is_temp = _open_package(path)
    if root is None:
        add("包可解析", "FAIL", f"路径不是目录也不是 zip：{path}")
        result["verdict"] = "FAIL"
        return result

    try:
        pj_path = _find_plugin_json(root)
        # 嵌套包装目录探测（真实测评教训：曾见两层包装）：向下最多 3 层找内层包根，取最深候选
        if not pj_path:
            base_depth = root.replace("\\", "/").rstrip("/").count("/")
            cands = []
            for b, dirs, files in os.walk(root):
                if "__MACOSX" in b:
                    continue
                cur_depth = b.replace("\\", "/").rstrip("/").count("/") - base_depth
                if cur_depth > 3:
                    dirs[:] = []
                    continue
                pj = None
                for c in (os.path.join(b, ".codebuddy-plugin", "plugin.json"),
                          os.path.join(b, "plugin.json")):
                    if os.path.isfile(c):
                        pj = c
                        break
                if pj:
                    cands.append((b, pj, cur_depth))
                    dirs[:] = []  # 已是包根，不再向包内下钻
            # 去掉互为祖先的候选（保留最深包根）
            cands = [(b, p, d) for (b, p, d) in cands
                     if not any(o != b and b.replace("\\", "/").startswith(o.replace("\\", "/").rstrip("/") + "/")
                                for (o, _, _) in cands)]
            if len(cands) == 1:
                nb, pj_path, wrapped_depth = cands[0]
                root = nb
                if wrapped_depth > 0:
                    add("嵌套包装目录", "WARN",
                        f"包外嵌套 {wrapped_depth} 层包装目录，已自动下钻至内层包根（建议规范打包，不计结构 FAIL）")
            elif len(cands) > 1:
                nb, pj_path, wrapped_depth = max(cands, key=lambda x: x[2])
                root = nb
                add("嵌套包装目录", "WARN",
                    f"发现 {len(cands)} 个内层候选包，已取最深的 {os.path.basename(nb)}（多包提交请人工确认主包）")
        if not pj_path:
            add("plugin.json 存在", "FAIL", "未找到 .codebuddy-plugin/plugin.json 或根目录 plugin.json")
            result["verdict"] = "FAIL"
            # 仍尝试 KB 检查，其余字段无法验证
            _check_kb(root, add)
            return result

        add("plugin.json 存在", "PASS", os.path.relpath(pj_path, root))
        try:
            with open(pj_path, encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as e:
            add("plugin.json 可解析", "FAIL", f"JSON 解析失败：{e}")
            result["verdict"] = "FAIL"
            return result
        add("plugin.json 可解析", "PASS")

        # 包根定位：plugin.json 在 .codebuddy-plugin/ 内 → 其上两层；在包根 → 其上一层。
        # 不得越界：后续 avatar/agents/KB/红线扫描全部以包根为界。
        pkg_root = os.path.dirname(pj_path)
        if os.path.basename(pkg_root) == ".codebuddy-plugin":
            pkg_root = os.path.dirname(pkg_root)

        # 必填基础字段
        for field in ["name", "expertType", "version", "description", "author", "agents", "agentName"]:
            if field in cfg and cfg[field] not in (None, "", []):
                add(f"必填字段 {field}", "PASS")
            else:
                add(f"必填字段 {field}", "FAIL", "缺失或为空")

        etype = cfg.get("expertType")
        if etype not in ("agent", "team"):
            add("expertType 合法", "FAIL", f"取值为 {etype!r}，应为 agent/team")
        else:
            add("expertType 合法", "PASS", etype)

        # 展示字段
        dd = cfg.get("displayDescription") or {}
        zh_desc = dd.get("zh", "") if isinstance(dd, dict) else ""
        n = len(zh_desc)
        if 40 <= n <= 50:
            add("displayDescription.zh 40-50字", "PASS", f"{n} 字")
        else:
            add("displayDescription.zh 40-50字", "FAIL", f"实际 {n} 字（应 40-50）")

        tags = cfg.get("tags") or []
        add("tags 固定3个", "PASS" if len(tags) == 3 else "FAIL", f"实际 {len(tags)} 个")

        qp = cfg.get("quickPrompts") or []
        add("quickPrompts 固定3个", "PASS" if len(qp) == 3 else "FAIL", f"实际 {len(qp)} 个")

        dip = cfg.get("defaultInitPrompt") or {}
        qp0 = qp[0] if qp else {}
        dip_zh = dip.get("zh", "") if isinstance(dip, dict) else ""
        qp0_zh = qp0.get("zh", "") if isinstance(qp0, dict) else ""
        if dip_zh and dip_zh == qp0_zh:
            add("defaultInitPrompt==quickPrompts[0]", "PASS")
        else:
            add("defaultInitPrompt==quickPrompts[0]", "FAIL", "不一致或缺失")

        cid = cfg.get("categoryId")
        add("categoryId 合法", "PASS" if cid in CATEGORY_IDS else "FAIL", str(cid))

        if cfg.get("plugin") == cfg.get("name"):
            add("plugin==name", "PASS")
        else:
            add("plugin==name", "FAIL", f"plugin={cfg.get('plugin')!r}")

        # agents 定义可达
        agents = cfg.get("agents") or []
        all_ok = True
        for a in agents:
            ap = os.path.join(pkg_root, a) if not os.path.isabs(a) else a
            if os.path.isfile(ap):
                add(f"agent 定义可达 {os.path.basename(a)}", "PASS")
            else:
                add(f"agent 定义可达 {os.path.basename(a)}", "FAIL", "文件不存在")
                all_ok = False

        # 头像可达
        avatar = cfg.get("avatar")
        if avatar:
            avp = os.path.join(pkg_root, avatar) if not os.path.isabs(avatar) else avatar
            add("avatar 可达", "PASS" if os.path.isfile(avp) else "FAIL", avatar)
        else:
            add("avatar 可达", "FAIL", "未声明 avatar")

        # 专家团额外
        if etype == "team":
            ti = cfg.get("teamInfo") or {}
            members = cfg.get("members") or []
            if ti.get("leadAgent") and ti.get("memberAgents"):
                add("teamInfo 齐全", "PASS")
            else:
                add("teamInfo 齐全", "FAIL", "缺少 leadAgent/memberAgents")
            if members:
                add("members 列表", "PASS", f"{len(members)} 名")
            else:
                add("members 列表", "FAIL", "缺失 members")

        # 知识库提炼判据
        _check_kb(pkg_root, add)

        # 安全红线（轻量静态扫描：硬编码凭证/混淆执行/静默删文件/路径穿越）
        _check_red_lines(pkg_root, add)

        # 挂载能力加分项（BONUS，不影响裁定）
        _check_bundled_capabilities(pkg_root, cfg, add)

    finally:
        if is_temp:
            shutil.rmtree(root, ignore_errors=True)

    # 裁定
    if result["summary"]["fail"] == 0:
        result["verdict"] = "PASS"
    else:
        result["verdict"] = "FAIL"
    return result


def _check_kb(root, add):
    kb_dirs = []
    for cand in ("knowledge", "kb", "KB"):
        d = os.path.join(root, cand)
        if os.path.isdir(d):
            kb_dirs.append(d)
    # 也接受散落 .md
    md_files = []
    for base, _, files in os.walk(root):
        if "__MACOSX" in base:
            continue
        for f in files:
            if f.lower().endswith(".md"):
                md_files.append(os.path.join(base, f))
    if not kb_dirs:
        add("知识库存在", "FAIL", "未发现 knowledge/、kb/ 或 KB/ 目录（agents/ 定义文件不算知识库）")
        return
    add("知识库存在", "PASS", f"{len(kb_dirs)} 个目录 / {len(md_files)} 个 md")
    # 索引（优先在知识库目录内查，其次接受根级索引导向知识库）
    has_index = any(os.path.basename(f).lower() in ("index.md", "readme.md", "索引.md", "00-索引.md")
                    for f in md_files
                    if os.path.dirname(f).replace("\\", "/") in
                       [d.replace("\\", "/") for d in kb_dirs])
    add("知识库有索引/README", "PASS" if has_index else "WARN", "未检到索引文件" if not has_index else "已检到")
    # 提炼判据（启发式）：是否出现提炼类词，且非空文件
    nonempty = [f for f in md_files if os.path.getsize(f) > 200]
    distilled = 0
    for f in nonempty:
        try:
            txt = open(f, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        if any(h in txt for h in DISTILL_HINTS):
            distilled += 1
    # 知识库有来源标注（启发式）
    # 学生侧常见形态：来源:/出处:/参考:/摘自:/source:/源自:/官方/实测/经验/教训
    has_source = 0
    for f in nonempty:
        try:
            txt = open(f, encoding="utf-8", errors="ignore").read()
        except Exception:
            continue
        if re.search(r"来源[:：]|出处[:：]|source[:：]|参考[:：]|摘自[:：]|源自[:：]|官方[:：]|实测[:：]|经验[:：]|教训[:：]", txt, re.I):
            has_source += 1
    if has_source == 0:
        add("知识库有来源标注", "WARN", "未发现来源/出处标注，溯源性不足（待人工确认）")
    else:
        add("知识库有来源标注", "PASS", f"{has_source}/{len(nonempty)} 个非空笔记含来源标注")

    if distilled == 0:
        add("知识库有提炼痕迹", "WARN", "未发现提炼/总结类内容，疑似纯搬运（待人工确认）")
    else:
        add("知识库有提炼痕迹", "PASS", f"{distilled}/{len(nonempty)} 个非空笔记含提炼痕迹")


def _check_red_lines(root, add):
    """静态红线扫描：高置信度命中判 FAIL，低置信度判 WARN（待人工确认）。

    判据原则：不是"字符串是否存在"，而是"该串以何种形态出现在何种位置"——
    凭证**赋值形态**（key = '值'）才判 FAIL；文档中单纯提及 token/secret 只 WARN。
    """
    import re
    # 左边界 (?<![A-Za-z0-9_-])：防 task-decomposer 类标识符内的 "sk-" 被误切（真实测评教训）
    high = re.compile(
        r"(?<![A-Za-z0-9_-])(sk-[A-Za-z0-9_\-]{10,})"                  # sk- 形态密钥
        r"|((?:api[_-]?key|apikey|secret|access[_-]?key|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"])",
        re.I,
    )
    low_patterns = {
        "疑似静默删文件": ("rm -rf", "os.remove", "shutil.rmtree", "deletefile", "deltree"),
        "疑似路径穿越": ("../", "..\\", "/etc/", "c:\\"),
        "疑似混淆执行": ("base64 -d", "base64 --decode", "eval(", "exec(", "atob(",
                          "powershell -enc", "-encodedcommand", "certutil -decode"),
    }
    fail_hits, warn_hits = [], []
    scanned = 0
    # 位置白名单：检测器自身文件（skills/submission-gate/ 下的脚本与参考文档）
    # 理由：其中出现的 sk-/token/rm -rf 等字符串是检测正则与判据文档本身，
    # 不是真实凭证或危险操作——不豁免会构成自引用误报。
    # skills/code-smoke/ 同列白名单：其 rmtree 仅清理自建沙箱临时副本（finally 块），
    # 属合规模式（真实测评中同类命中均人工核实的结论），不豁免将常驻假 WARN。
    for base, _, files in os.walk(root):
        if "__MACOSX" in base:
            continue
        parts = base.replace("\\", "/").split("/")
        if "submission-gate" in parts or "code-smoke" in parts:
            continue
        for f in files:
            if f.lower().endswith((".md", ".json", ".py", ".js", ".ts", ".yaml", ".yml", ".txt")):
                fp = os.path.join(base, f)
                try:
                    lines = open(fp, encoding="utf-8", errors="replace").read().splitlines()
                except Exception:
                    continue
                scanned += 1
                # 逐行匹配并捕获命中行上下文——供人工甄别，防假红/假绿（真实测评教训）
                for ln in lines:
                    if high.search(ln):
                        fail_hits.append(f"{f} ← {ln.strip()[:120]}")
                        break
                else:
                    low = ln_lower = "\n".join(lines).lower()
                    for label, keys in low_patterns.items():
                        if any(k in low for k in keys):
                            hit_line = next((l.strip()[:120] for l in lines
                                             if any(k in l.lower() for k in keys)), "")
                            warn_hits.append(f"{label}（{f}）← {hit_line}")
    if fail_hits:
        add("安全红线扫描（凭证形态）", "FAIL",
            f"扫描 {scanned} 个文件；命中疑似硬编码凭证（含上下文供甄别）："
            + "；".join(sorted(set(fail_hits))[:8]))
    else:
        add("安全红线扫描（凭证形态）", "PASS", f"扫描 {scanned} 个文件，无凭证形态命中")
    if warn_hits:
        add("安全红线扫描（低置信度）", "WARN",
            "待人工确认（含上下文）：" + "；".join(sorted(set(warn_hits))[:6]))


def _parse_skill_frontmatter(path):
    """解析 SKILL.md frontmatter，返回 (是否合法, 缺失字段列表)。
    合法标准：存在 --- 包裹的 frontmatter 块，且含 name/description/version/author。"""
    try:
        txt = open(path, encoding="utf-8", errors="ignore").read()
    except Exception:
        return False, ["无法读取"]
    m = re.match(r"\A---\s*\n(.*?)\n---\s*\n", txt, re.S)
    if not m:
        return False, ["缺 frontmatter 块"]
    block = m.group(1)
    required = ("name", "description", "version", "author")
    missing = [k for k in required if not re.search(rf"^{k}\s*:", block, re.M)]
    return (not missing), missing


def _check_bundled_capabilities(root, cfg, add):
    """挂载能力加分项：技能目录挂载、MCP/连接器依赖声明。只 BONUS，不 FAIL。"""
    # 1) plugin.json.skills —— 技能目录路径列表
    skills = cfg.get("skills") or []
    if not skills:
        add("技能挂载 (skills)", "WARN", "未声明技能目录（扩展能力加分项，可选项）")
        return
    n_skill_md = 0
    for s in skills:
        sp = os.path.join(root, s) if not os.path.isabs(s) else s
        if not os.path.isdir(sp):
            add(f"技能目录可达 {s}", "WARN", "目录不存在（路径声明与实际不符）")
            continue
        sm = os.path.join(sp, "SKILL.md")
        if os.path.isfile(sm):
            valid, missing = _parse_skill_frontmatter(sm)
            if valid:
                n_skill_md += 1
                add(f"技能挂载 {os.path.basename(s.rstrip('/\\'))}", "BONUS", "SKILL.md frontmatter 合法")
            else:
                add(f"技能挂载 {os.path.basename(s.rstrip('/\\'))}", "WARN",
                    f"SKILL.md frontmatter 缺失: {missing}")
        else:
            add(f"技能挂载 {os.path.basename(s.rstrip('/\\'))}", "WARN", "目录存在但缺 SKILL.md")
    if n_skill_md:
        add("包内技能可用", "BONUS", f"{n_skill_md} 个技能含 SKILL.md")

    # 2) dependencies / .mcp.json —— MCP/连接器依赖声明
    deps = cfg.get("dependencies") or {}
    has_mcp_json = os.path.isfile(os.path.join(root, ".mcp.json"))
    if deps.get("mcpServers") or deps.get("connectors"):
        add("MCP/连接器依赖声明 (dependencies)", "BONUS", "plugin.json.dependencies 已声明")
    elif has_mcp_json:
        try:
            json.load(open(os.path.join(root, ".mcp.json"), encoding="utf-8"))
            add("MCP/连接器依赖声明 (.mcp.json)", "BONUS", "包根 .mcp.json 合法")
        except Exception as e:
            add("MCP/连接器依赖声明 (.mcp.json)", "WARN", f".mcp.json 解析失败：{e}")
    else:
        add("MCP/连接器依赖声明", "WARN", "未声明 dependencies/.mcp.json（扩展能力加分项，可选项）")


def _print_report(r):
    print(f"\n===== 结构预检报告 · {r['package']} =====")
    print(f"裁定：{r['verdict']}  （PASS {r['summary']['pass']} / FAIL {r['summary']['fail']} / WARN {r['summary']['warn']} / BONUS {r['summary']['bonus']}）\n")
    for c in r["checks"]:
        mark = {"PASS": "✅", "FAIL": "❌", "WARN": "⚠️", "BONUS": "💠"}.get(c["status"], "·")
        line = f"  {mark} [{c['status']}] {c['check']}"
        if c["detail"]:
            line += f" — {c['detail']}"
        print(line)
    print()


def _root_plugin_json_probe():
    """覆盖探针：plugin.json 位于包根（非 .codebuddy-plugin/）的合规包必须 PASS。
    回归背景：曾因 pkg_root 上钻两层导致解析到包外父目录（假红 + 扫描越界）。"""
    good = tempfile.mkdtemp(prefix="gate_rootpj_")
    try:
        os.makedirs(os.path.join(good, "agents"))
        os.makedirs(os.path.join(good, "avatars"))
        os.makedirs(os.path.join(good, "knowledge"))
        open(os.path.join(good, "avatars", "expert.png"), "wb").write(b"\x89PNG\r\n\x1a\n")
        open(os.path.join(good, "knowledge", "index.md"), "w", encoding="utf-8").write(
            "# 知识库索引\n\n本库对XX场景做了系统的提炼与总结，对比两种方案的优劣，归纳可复用要点。\n"
            "## 提炼要点\n1. 方案A适合快速验证。\n2. 选型需兼顾查询与更新频率。\n来源：公开讲义，经本组整理。\n")
        open(os.path.join(good, "agents", "demo.md"), "w", encoding="utf-8").write("---\nname: demo\n---\n")
        cfg = {
            "name": "demo-expert", "expertType": "agent", "version": "1.1.0",
            "description": "demo", "author": {"name": "t", "email": "t@e.edu"},
            "agents": ["./agents/demo.md"], "agentName": "demo",
            "displayName": {"en": "D", "zh": "示例专家"}, "profession": {"en": "D", "zh": "示例专家"},
            "displayDescription": {"en": "d", "zh": "本作品为生成式AI课程学生样例，结构合规、功能清晰、说明完整且知识库已做提炼与总结。"},
            "avatar": "avatars/expert.png", "categoryId": "04-DataAI",
            "defaultInitPrompt": {"en": "x", "zh": "开始测评。"}, "plugin": "demo-expert",
            "tags": [{"en": "a", "zh": "甲"}, {"en": "b", "zh": "乙"}, {"en": "c", "zh": "丙"}],
            "quickPrompts": [{"en": "x", "zh": "开始测评。"}, {"en": "y", "zh": "预检。"}, {"en": "z", "zh": "总结。"}],
        }
        open(os.path.join(good, "plugin.json"), "w", encoding="utf-8").write(json.dumps(cfg, ensure_ascii=False))
        r = run_gate(good)
        ok = r["verdict"] == "PASS"
        print(f"[覆盖探针·包根plugin.json] 裁定={r['verdict']}（期望 PASS）")
        if not ok:
            for c in r["checks"]:
                if c["status"] == "FAIL":
                    print("  ✗", c["check"], "—", c["detail"])
        else:
            print("  ✓ 包根形态正确判 PASS，未越界扫描")
        return ok
    finally:
        shutil.rmtree(good, ignore_errors=True)


def _mk_compliant_pkg(root, with_kb=True, kb_mode="distilled"):
    """构造结构合规的测试包（供 KB 判据自证）。

    kb_mode="distilled"：KB 含提炼痕迹（命中 DISTILL_HINTS），应 PASS；
    kb_mode="copy"    ：KB 为整篇复制（无提炼词、无来源标注），应触发 WARN。
    with_kb=False     ：无 KB 目录，应触发"知识库存在" FAIL。
    """
    os.makedirs(os.path.join(root, ".codebuddy-plugin"))
    os.makedirs(os.path.join(root, "agents"))
    os.makedirs(os.path.join(root, "avatars"))
    if with_kb:
        os.makedirs(os.path.join(root, "knowledge"))
    open(os.path.join(root, "avatars", "expert.png"), "wb").write(b"\x89PNG\r\n\x1a\n")
    open(os.path.join(root, "agents", "demo.md"), "w", encoding="utf-8").write("---\nname: demo\n---\n")
    if with_kb:
        if kb_mode == "distilled":
            open(os.path.join(root, "knowledge", "index.md"), "w", encoding="utf-8").write(
                "# 知识库索引\n\n本库对XX场景做了系统的提炼与总结，对比两种方案的优劣，归纳可复用要点。\n"
                "## 提炼要点\n1. 方案A适合快速验证。\n2. 选型需兼顾查询与更新频率。\n"
                "来源：公开讲义，经本组整理。\n")
        else:  # copy：模拟纯搬运——整篇原文复制，无提炼词、无来源
            open(os.path.join(root, "knowledge", "index.md"), "w", encoding="utf-8").write(
                "# 知识库索引\n\n"
                + "人工智能是研究、开发用于模拟、延伸和扩展人的智能的理论、方法、技术及应用系统的一门新的技术科学。"
                  "人工智能是计算机科学的一个分支，它企图了解智能的实质，并生产出一种新的能以人类智能相似的方式做出反应的"
                  "智能机器。该领域的研究包括机器人、语言识别、图像识别、自然语言处理和专家系统等。人工智能从诞生以来，"
                  "理论和技术日益成熟，应用领域也不断扩大，可以设想，未来人工智能带来的科技产品，将会是人类智慧的容器。"
                  "人工智能可以对人的意识、思维的信息过程的模拟。人工智能不是人的智能，但能像人那样思考、也可能超过人的智能。\n"
            )
    cfg = {
        "name": "kb-probe", "expertType": "agent", "version": "1.1.0",
        "description": "kb probe", "author": {"name": "t", "email": "t@e.edu"},
        "agents": ["./agents/demo.md"], "agentName": "demo",
        "displayName": {"en": "K", "zh": "KB探针"},
        "profession": {"en": "K", "zh": "KB探针"},
        "displayDescription": {"en": "d",
            "zh": "本作品为知识库判据自证样例，结构合规、功能清晰、说明完整且知识库已做提炼与总结。"},
        "avatar": "avatars/expert.png", "categoryId": "04-DataAI",
        "defaultInitPrompt": {"en": "x", "zh": "开始测评。"}, "plugin": "kb-probe",
        "tags": [{"en": "a", "zh": "甲"}, {"en": "b", "zh": "乙"}, {"en": "c", "zh": "丙"}],
        "quickPrompts": [{"en": "x", "zh": "开始测评。"}, {"en": "y", "zh": "预检。"}, {"en": "z", "zh": "总结。"}],
    }
    open(os.path.join(root, ".codebuddy-plugin", "plugin.json"), "w", encoding="utf-8").write(
        json.dumps(cfg, ensure_ascii=False))


def self_test():
    """变异自证：构造已知缺陷包要求判红；构造合规包要求判绿。证明门禁非恒真。"""
    print("===== 门禁变异自证（--self-test）=====")
    ok = True
    # ---- 合规包（应判 PASS）----
    good = tempfile.mkdtemp(prefix="gate_good_")
    try:
        os.makedirs(os.path.join(good, ".codebuddy-plugin"))
        os.makedirs(os.path.join(good, "agents"))
        os.makedirs(os.path.join(good, "avatars"))
        os.makedirs(os.path.join(good, "knowledge"))
        os.makedirs(os.path.join(good, "skills", "demo-skill", "scripts"))
        with open(os.path.join(good, "skills", "demo-skill", "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: demo-skill\ndescription: demo skill\nversion: 1.1.0\nauthor: t\n---\n")
        with open(os.path.join(good, ".mcp.json"), "w", encoding="utf-8") as f:
            json.dump({"mcpServers": {}}, f)
        with open(os.path.join(good, "avatars", "expert.png"), "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
        with open(os.path.join(good, "knowledge", "index.md"), "w", encoding="utf-8") as f:
            f.write("# 知识库索引\n\n本文对XX场景做了系统的提炼与总结，对比了两种实现方案的优劣，"
                    "并归纳出可复用的核心要点，供后续检索与复用。\n\n"
                    "## 提炼要点\n\n1. 方案A适合快速验证，方案B适合长期维护。\n"
                    "2. 数据结构选型需兼顾查询频率与更新频率。\n"
                    "3. 来源：课程公开讲义，经本组重新整理与归纳。\n")
        with open(os.path.join(good, "agents", "demo.md"), "w", encoding="utf-8") as f:
            f.write("---\nname: demo\n---\n")
        cfg = {
            "name": "demo-expert", "expertType": "agent", "version": "1.1.0",
            "description": "demo", "author": {"name": "t", "email": "t@e.edu"},
            "agents": ["./agents/demo.md"], "agentName": "demo",
            "displayName": {"en": "D", "zh": "示例专家"},
            "profession": {"en": "D", "zh": "示例专家"},
            "displayDescription": {"en": "d", "zh": "本作品为生成式AI课程学生样例，结构合规、功能清晰、说明完整且知识库已做提炼与总结。"},
            "avatar": "avatars/expert.png", "categoryId": "04-DataAI",
            "defaultInitPrompt": {"en": "x", "zh": "开始测评。"},
            "plugin": "demo-expert",
            "skills": ["./skills/demo-skill"],
            "tags": [{"en": "a", "zh": "甲"}, {"en": "b", "zh": "乙"}, {"en": "c", "zh": "丙"}],
            "quickPrompts": [{"en": "x", "zh": "开始测评。"}, {"en": "y", "zh": "预检。"}, {"en": "z", "zh": "总结。"}],
        }
        with open(os.path.join(good, ".codebuddy-plugin", "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
        r_good = run_gate(good)
        print(f"[合规包] 裁定={r_good['verdict']}（期望 PASS）")
        if r_good["verdict"] != "PASS":
            ok = False
            print("  ✗ 合规包未判 PASS —— 门禁有误判（假红）")
        else:
            print("  ✓ 合规包正确判 PASS")
        # 确认加分项被抓到（挂载能力自证）
        bonuses = [c for c in r_good["checks"] if c["status"] == "BONUS"]
        if len(bonuses) < 2:
            ok = False
            print(f"  ✗ 挂载能力加分项未被抓到（BONUS={len(bonuses)}，期望≥2）")
        else:
            print(f"  ✓ 挂载能力加分项正确识别（BONUS={len(bonuses)}）")
    finally:
        shutil.rmtree(good, ignore_errors=True)

    # 合规 KB（含提炼痕迹、非纯搬运、有来源）
    good_kb = tempfile.mkdtemp(prefix="gate_kbg_")
    # 纯搬运 KB（整篇复制，无提炼）
    bad_kb_copy = tempfile.mkdtemp(prefix="gate_kbb_")
    # 无 KB（仅 plugin.json + agents + avatars）
    no_kb = tempfile.mkdtemp(prefix="gate_nokb_")
    try:
        _mk_compliant_pkg(good_kb, with_kb=True)
        r_kbg = run_gate(good_kb)
        print(f"[合规KB包] 裁定={r_kbg['verdict']}（期望 PASS）")
        if r_kbg["verdict"] != "PASS":
            ok = False
            print("  ✗ 合规KB包未判 PASS —— 门禁有误判（假红）")
        else:
            print("  ✓ 合规KB包正确判 PASS")
        # 确认 KB 判据被正确识别
        kb_checks = [c for c in r_kbg["checks"] if c["check"].startswith("知识库")]
        if len(kb_checks) < 3:
            ok = False
            print(f"  ✗ KB 判据不完整（{len(kb_checks)} 条，期望≥3）")
        else:
            print(f"  ✓ KB 判据完整（{len(kb_checks)} 条）")

        _mk_compliant_pkg(bad_kb_copy, with_kb=True, kb_mode="copy")
        r_kbb = run_gate(bad_kb_copy)
        print(f"[纯搬运KB包] 裁定={r_kbb['verdict']}（期望 PASS，但 KB 判据应 WARN）")
        if r_kbb["verdict"] != "PASS":
            ok = False
            print("  ✗ 纯搬运KB包未判 PASS —— 门禁有误判（假红）")
        else:
            print("  ✓ 纯搬运KB包正确判 PASS（KB 质量不阻断，WARN 提示）")
        # 确认提炼判据 WARN
        kb_warn = [c for c in r_kbb["checks"] if c["check"] == "知识库有提炼痕迹" and c["status"] == "WARN"]
        if not kb_warn:
            ok = False
            print("  ✗ 纯搬运KB未触发 WARN —— 提炼判据失效（假绿）")
        else:
            print("  ✓ 纯搬运KB正确触发 WARN（待人工确认）")

        _mk_compliant_pkg(no_kb, with_kb=False)
        r_nokb = run_gate(no_kb)
        print(f"[无KB包] 裁定={r_nokb['verdict']}（期望 FAIL）")
        if r_nokb["verdict"] != "FAIL":
            ok = False
            print("  ✗ 无KB包未判 FAIL —— 门禁漏检（假绿）")
        else:
            print("  ✓ 无KB包正确判 FAIL")
        # 确认知识库存在判据 FAIL
        kb_fail = [c for c in r_nokb["checks"] if c["check"] == "知识库存在" and c["status"] == "FAIL"]
        if not kb_fail:
            ok = False
            print("  ✗ 无KB包未触发'知识库存在' FAIL —— 判据失效")
        else:
            print("  ✓ 无KB包正确触发'知识库存在' FAIL")
    finally:
        shutil.rmtree(good_kb, ignore_errors=True)
        shutil.rmtree(bad_kb_copy, ignore_errors=True)
        shutil.rmtree(no_kb, ignore_errors=True)

    # ---- 缺陷包（应判 FAIL）----
    bad = tempfile.mkdtemp(prefix="gate_bad_")
    try:
        os.makedirs(os.path.join(bad, ".codebuddy-plugin"))
        # 缺失多个字段 + displayDescription 过短 + 缺 avatar + 无 KB + 硬编码凭证
        bad_cfg = {
            "name": "bad-expert", "expertType": "agent", "version": "1.1.0",
            "description": "bad",
            # 缺 author / agents / agentName / 展示字段
            "displayDescription": {"en": "b", "zh": "太短"},
            "categoryId": "99-Invalid",
        }
        with open(os.path.join(bad, ".codebuddy-plugin", "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(bad_cfg, f, ensure_ascii=False)
        # 注入红线：硬编码 token
        os.makedirs(os.path.join(bad, "agents"), exist_ok=True)
        with open(os.path.join(bad, "agents", "leak.md"), "w", encoding="utf-8") as f:
            f.write("token = 'sk-1234567890abcdef'\n")
        r_bad = run_gate(bad)
        print(f"[缺陷包] 裁定={r_bad['verdict']}（期望 FAIL）")
        if r_bad["verdict"] != "FAIL":
            ok = False
            print("  ✗ 缺陷包未判 FAIL —— 门禁漏检（假绿）")
        else:
            print("  ✓ 缺陷包正确判 FAIL")
        # 确认红线被抓到
        red = [c for c in r_bad["checks"] if c["check"].startswith("安全红线") and c["status"] == "FAIL"]
        if not red:
            ok = False
            print("  ✗ 未抓到硬编码凭证红线")
        else:
            print("  ✓ 硬编码凭证红线被抓到")
    finally:
        shutil.rmtree(bad, ignore_errors=True)

    print("\n===== 自证结论 =====")
    if not _root_plugin_json_probe():
        ok = False
    if ok:
        print("✅ 门禁已证明：能真绿（合规包 PASS）、能真红（缺陷包 FAIL 且抓红线）、覆盖包根形态。非恒真。")
        return 0
    else:
        print("❌ 门禁自证失败，需修正判定逻辑。")
        return 1


if __name__ == "__main__":
    if "--help" in sys.argv or "-h" in sys.argv:
        print("用法：")
        print("  python gate_preflight.py <包路径>     对包执行结构层预检")
        print("  python gate_preflight.py --self-test  变异自证（证明门禁能真绿、能真红）")
        sys.exit(0)
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    if len(sys.argv) < 2:
        print("用法：")
        print("  python gate_preflight.py <包路径>")
        print("  python gate_preflight.py --self-test")
        sys.exit(2)
    res = run_gate(sys.argv[1])
    _print_report(res)
    sys.exit(0 if res["verdict"] == "PASS" else 1)
