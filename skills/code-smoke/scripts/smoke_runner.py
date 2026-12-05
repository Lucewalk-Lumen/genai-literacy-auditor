#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smoke_runner.py — 学生脚本沙箱模拟运行验证（code-smoke 技能）

协议（逐脚本，五步）：
  1. COMPILE  — py_compile 语法门
  2. NETCHECK — import 网络模块 → 标 ONLINE，不执行主体（仅允许 --help）
  3. HELP     — --help 入口冒烟（30s 超时）
  4. SELFTEST — 名含 verify/gates/selftest/test 且非 ONLINE → 隔离沙箱副本执行（120s）
  5. EDGE     — 自测类脚本补测四类标准边界输入（空串/不存在路径/空文件/非法内容）

纪律：每条结果带 exit code 与输出首行；永不删除学生文件（沙箱用临时副本）；
      结论只报告事实，判读归测评 agent。
用法：
  python3 smoke_runner.py <包目录>            # 自动发现包内 Python 脚本
  python3 smoke_runner.py --single <脚本路径>  # 只测指定脚本
"""
import json
import os
import py_compile
import re
import shutil
import subprocess
import sys
import tempfile

NET_MODULES = ("requests", "urllib", "http.client", "httpx", "aiohttp", "socket")
SELFTEST_HINTS = re.compile(r"(verify|gates|selftest|self_test|test_|_test|check)", re.I)
MAX_SCRIPTS = 40          # 单包脚本数上限（超出取优先级最高的前 40 个）
HELP_TIMEOUT = 30
SELFTEST_TIMEOUT = 120
PRIORITY_HINTS = re.compile(r"(verify|gates|selftest|self_test|test|main|run)", re.I)


def _is_online(text):
    for m in NET_MODULES:
        if re.search(rf"^\s*(import|from)\s+{re.escape(m)}\b", text, re.M):
            return True
    return False


def run(cmd, cwd, timeout):
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        return r.returncode, (r.stdout or ""), (r.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""
    except OSError as e:
        # FileNotFoundError 等：脚本根本没启动——必须显式暴露，不得静默当 SMOKED（真实测评教训）
        return "LAUNCH_FAIL", "", f"{type(e).__name__}: {e}"


def head(s, n=3, w=200):
    lines = [l.strip() for l in s.splitlines() if l.strip()]
    return " | ".join(lines[:n])[:w]


def smoke_one(path, sandbox_root):
    """对单个脚本执行五步协议，返回结果 dict。
    路径一律转绝对路径——相对路径与 cwd 重复拼接会让脚本根本没启动（真实测评教训）。"""
    path = os.path.abspath(path)
    rel = os.path.basename(path)
    res = {"script": rel, "steps": {}}
    # 1. COMPILE
    try:
        py_compile.compile(path, cfile=os.path.join(tempfile.gettempdir(), "smoke_c.pyc"),
                           doraise=True)
        res["steps"]["compile"] = {"status": "OK"}
    except py_compile.PyCompileError as e:
        res["steps"]["compile"] = {"status": "FAIL", "detail": head(str(e), 2)}
        res["verdict"] = "BROKEN"
        return res
    except OSError as e:
        res["steps"]["compile"] = {"status": "FAIL", "detail": str(e)[:200]}
        res["verdict"] = "BROKEN"
        return res
    text = open(path, encoding="utf-8", errors="replace").read()
    # 2. NETCHECK
    online = _is_online(text)
    res["steps"]["netcheck"] = {"status": "ONLINE" if online else "LOCAL"}
    if online:
        # 仅 --help 允许
        code, out, err = run([sys.executable, path, "--help"], os.path.dirname(path), HELP_TIMEOUT)
        res["steps"]["help"] = {"status": "OK" if code == 0 else f"EXIT_{code}",
                                "detail": head(out or err)}
        res["verdict"] = "ONLINE_ONLY_HELP"
        return res
    # 3. HELP
    code, out, err = run([sys.executable, path, "--help"], os.path.dirname(path), HELP_TIMEOUT)
    res["steps"]["help"] = {"status": "OK" if code == 0 else f"EXIT_{code}",
                            "detail": head(out or err)}
    # 4. SELFTEST
    if SELFTEST_HINTS.search(rel):
        # 包级门禁/自测脚本（verify/gates/coach_gates/selftest）依赖包内相对上下文
        # （读包内文件、校验包结构）——在沙箱副本里跑必假红（真实测评案例：coach_gates
        # 包根全过、副本必失败）。处置：这类脚本在真实包根原位运行，其余仍用副本。
        code, out, err = run([sys.executable, path], os.path.dirname(path), SELFTEST_TIMEOUT)
        ok = (code == 0)
        res["steps"]["selftest"] = {
            "status": "OK" if ok else f"EXIT_{code}",
            "detail": head(out or err),
            "sandboxed": False,
            "note": "package-root run（门禁类脚本依赖包内上下文，副本会假红）",
        }
        # 非零退出（含 Traceback）必须降级，不得判 SMOKED（真实测评教训：曾致假绿）
        res["verdict"] = "SMOKED" if ok else "SELFTEST_FAIL"
        # 5. EDGE 边界输入实测（自测类脚本专属，包根原位）：入口可达≠功能正确（复测反馈6）
        edge_results = _edge_battery(path, os.path.dirname(path))
        res["steps"]["edge"] = edge_results
        n_bad = sum(1 for e in edge_results if e["status"] not in ("OK", "EXIT_2"))
        res["edge_failures"] = n_bad
        if n_bad and res["verdict"] == "SMOKED":
            res["verdict"] = "EDGE_WARN"   # 入口正常但边界输入下异常，交测评 agent 结合证据判读
        return res
    # 无自测步骤：HELP 崩溃/超时/没启动 = 实测不通过证据，不得静默 SMOKED（真实测评教训：曾致三脚本假绿）
    if res["steps"]["help"]["status"] != "OK":
        res["verdict"] = "HELP_FAIL"
    else:
        res["verdict"] = "SMOKED"
    return res


def _edge_battery(path, cwd):
    """四类标准边界输入（记录事实，不裁定）：空串参数 / 不存在路径 / 空文件 / 非法内容文件。
    EXIT_2 视为 argparse 正确拒绝（算 OK）；其余非零/超时记为边界异常。"""
    edge_dir = tempfile.mkdtemp(prefix="edge_in_")
    results = []
    try:
        empty_file = os.path.join(edge_dir, "empty.txt")
        open(empty_file, "w", encoding="utf-8").close()
        bad_file = os.path.join(edge_dir, "garbage.bin")
        open(bad_file, "wb").write(bytes(range(256)) * 4)
        cases = [
            ("空串参数", [sys.executable, path, ""]),
            ("不存在路径", [sys.executable, path, "__edge_no_such_file__"]),
            ("空文件输入", [sys.executable, path, empty_file]),
            ("非法内容文件", [sys.executable, path, bad_file]),
        ]
        for name, cmd in cases:
            code, out, err = run(cmd, cwd, HELP_TIMEOUT)
            status = "OK" if (code == 0 or code == 2) else f"EXIT_{code}"
            results.append({"case": name, "status": status, "detail": head(out or err, 2)})
    finally:
        shutil.rmtree(edge_dir, ignore_errors=True)
    return results


def discover_scripts(pkg_dir):
    """发现包内候选脚本：优先 verify/gates/selftest/test 类，其次全部 .py。"""
    all_py = []
    for base, _, files in os.walk(pkg_dir):
        if "__MACOSX" in base or "__pycache__" in base:
            continue
        for f in files:
            if f.endswith(".py"):
                all_py.append(os.path.join(base, f))
    prio = [p for p in all_py if PRIORITY_HINTS.search(os.path.basename(p))]
    rest = [p for p in all_py if p not in prio]
    return (prio + rest)[:MAX_SCRIPTS], len(all_py)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if "--help" in sys.argv or "-h" in sys.argv:
        print("用法：")
        print("  python smoke_runner.py <包目录>                对整个包跑沙箱实测")
        print("  python smoke_runner.py --single <脚本路径>     只测指定脚本")
        print("  python smoke_runner.py --json                  输出 JSON 汇总")
        sys.exit(0)
    args = [a for a in sys.argv[1:] if a not in ("--json",)]
    as_json = "--json" in sys.argv
    if "--single" in args:
        i = args.index("--single")
        targets = [args[i + 1]] if len(args) > i + 1 else []
        pkg_dir = os.path.dirname(targets[0]) if targets else os.getcwd()
        total = 1
    else:
        if not args:
            print("用法: python3 smoke_runner.py <包目录> [--json] | --single <脚本路径>")
            return 2
        pkg_dir = args[0]
        if not os.path.isdir(pkg_dir):
            print(f"ERROR: 目录不存在 {pkg_dir}")
            return 2
        targets, total = discover_scripts(pkg_dir)
    sandbox_root = tempfile.mkdtemp(prefix="smoke_root_")
    results = []
    try:
        for t in targets:
            results.append(smoke_one(t, sandbox_root))
            r = results[-1]
            parts = []
            for k, v in r["steps"].items():
                if isinstance(v, list):  # edge 边界电池：汇总为 通过/总数
                    n_ok = sum(1 for e in v if e["status"] in ("OK", "EXIT_2"))
                    parts.append(f"[{k}:{n_ok}/{len(v)}]")
                else:
                    parts.append(f"[{k}:{v['status']}]")
            steps = " ".join(parts)
            print(f"{r.get('verdict','?'):16} {steps:52} {r['script']}")
            for k, v in r["steps"].items():
                if isinstance(v, list):
                    continue  # edge 明细已在汇总行列出
                if v.get("detail"):
                    print(f"    └ {k}: {v['detail']}")
    finally:
        shutil.rmtree(sandbox_root, ignore_errors=True)
    counts = {}
    for r in results:
        counts[r.get("verdict", "?")] = counts.get(r.get("verdict", "?"), 0) + 1
    summary = {
        "package": pkg_dir,
        "discovered": total,
        "tested": len(results),
        "counts": counts,
        "results": results,
    }
    if as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"\n===== 沙箱实测汇总：发现 {total} / 实测 {len(results)} / 分类 {counts} =====")
        print("说明：BROKEN=编译失败  SELFTEST_FAIL=自测非零退出/超时  HELP_FAIL=入口崩溃或未启动")
        print("      EDGE_WARN=边界输入下异常（入口可达但健壮性存疑）  SMOKED=完成实测且退出码为 0")
        print("      ONLINE_ONLY_HELP=联网脚本仅冒烟  SMOKED=完成实测且退出码为 0")
        print("      本工具只报告事实；是否扣分由测评 agent 结合证据上下文判定。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
