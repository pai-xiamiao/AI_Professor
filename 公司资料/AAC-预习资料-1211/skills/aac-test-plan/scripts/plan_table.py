#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把用例 JSON 渲染成 test.md 的表格。

只做两件事：挡住会让下游解析失败的形状问题（列数、字段类型、编号格式、
单元格里的 `|` 与换行），按模板渲染进权威区。判断（用例够不够、预期对不对）
不在这里，也不该在这里。

用法:
    python plan_table.py -t cases      -j qa/cases.json      -w test.md
    python plan_table.py -t regression -j qa/regression.json -w test.md

    去掉 -w 打印到标准输出（预览）；-o 输出到独立文件。

退出码: 0 成功；1 校验失败。
"""

import argparse
import io
import json
import re
import sys
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"

TEMPLATES = {
    "cases": "table-cases.md",
    "regression": "table-regression.md",
}

PRIORITIES = ("P0", "P1", "P2", "P3")
EVIDENCES = ("响应", "响应+库", "响应+库+日志")

REQUIRED = ("tc_id", "title", "test_steps", "expected", "data_prep")
OPTIONAL = ("endpoint", "ac", "priority", "evidence")

# 出处铁律的弱提示：命中任一标记即认为断言带了锚点
SRC_HINTS = ("AC-", "ac-", "§", "E-0", "spec", "Spec", "宪法", "constitution")

TC_ID_RE = re.compile(r"^TC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-\d{3,}$")

# test.md 首屏（「先读这一段」）的权威区标记。每次 -w 写表后按文档自身重算，
# 避免首屏数量与实际表格各说各话。
FRONT_BEGIN = "<!-- plan-front:start -->"
FRONT_END = "<!-- plan-front:end -->"


def die(msg):
    sys.stderr.write(msg.rstrip() + "\n")
    raise SystemExit(1)


def emit(text):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


# ---------------------------------------------------------------- 校验
def _bad_cell(value):
    return "|" in value or "\n" in value or "\r" in value


def check_cases(doc):
    cases = doc.get("cases") if isinstance(doc, dict) else doc
    if not isinstance(cases, list):
        die('JSON 顶层须为 {"cases": [...]} 或数组')
    if not cases:
        die("cases 为空：至少需要 1 条用例")

    problems, warnings = [], []
    seen = {}

    for idx, c in enumerate(cases):
        where = "cases[%d]" % idx
        if not isinstance(c, dict):
            problems.append("%s 不是对象" % where)
            continue

        label = "%s（%s）" % (where, c.get("tc_id") or "tc_id 缺失")

        allowed = set(REQUIRED) | set(OPTIONAL)
        for k in c:
            if k not in allowed:
                cand = [a for a in allowed if a.lower().startswith(str(k).lower()[:5])]
                hint = "，是否想写 %s" % cand[0] if cand else ""
                problems.append("%s 未识别字段 %s%s" % (label, k, hint))

        for k in REQUIRED:
            if k not in c:
                problems.append("%s 缺少必填字段 %s" % (label, k))
            elif not isinstance(c[k], str) or not c[k].strip():
                problems.append("%s 字段 %s 必须是非空字符串（实际 %r）" % (label, k, c[k]))

        for k in OPTIONAL:
            if k in c and c[k] is not None and not isinstance(c[k], str):
                problems.append("%s 字段 %s 必须是字符串（实际 %r）" % (label, k, c[k]))

        tid = c.get("tc_id")
        if not isinstance(tid, str) or not tid:
            continue

        if not TC_ID_RE.match(tid):
            problems.append("%s 字段 tc_id 格式不合法（实际 %r），期望 TC-模块[-子模块]-编号（末段至少 3 位数字），如 TC-ORD-001" % (label, tid))
        if tid in seen:
            problems.append("%s 字段 tc_id 重复（与 cases[%d] 相同）" % (label, seen[tid]))
        else:
            seen[tid] = idx

        pr = c.get("priority") or "P2"
        if pr not in PRIORITIES:
            problems.append("%s 字段 priority 取值非法（实际 %r），可选：%s" % (label, pr, " / ".join(PRIORITIES)))

        ev = c.get("evidence") or "响应"
        if ev not in EVIDENCES:
            problems.append("%s 字段 evidence 取值非法（实际 %r），可选：%s" % (label, ev, " / ".join(EVIDENCES)))

        for k, v in c.items():
            if isinstance(v, str) and _bad_cell(v):
                problems.append("%s 字段 %s 含 '|' 或换行，会破坏表格结构（改成中文顿号或空格）" % (label, k))

        exp = c.get("expected")
        if isinstance(exp, str) and exp and not any(h in exp for h in SRC_HINTS):
            warnings.append("%s 的 expected 未见出处锚点（AC- / § / E-0 / spec），确认不是凭经验写的" % tid)

    for c in cases:
        if isinstance(c, dict):
            c.setdefault("priority", "P2")
            c.setdefault("evidence", "响应")

    return cases, problems, warnings


def check_regression(doc):
    items = doc.get("regression") if isinstance(doc, dict) else doc
    if not isinstance(items, list):
        die('regression 顶层须为 {"regression": [...]}')
    problems = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            problems.append("regression[%d] 不是对象" % i)
            continue
        for k in ("tc_id", "source", "note"):
            if k not in it:
                problems.append("regression[%d] 缺少字段 %s" % (i, k))
            elif not isinstance(it[k], str):
                problems.append("regression[%d] 字段 %s 必须是字符串" % (i, k))
            elif _bad_cell(it[k]):
                problems.append("regression[%d] 字段 %s 含 '|' 或换行" % (i, k))
        tid = it.get("tc_id")
        if isinstance(tid, str) and not TC_ID_RE.match(tid):
            problems.append("regression[%d] tc_id 格式不合法（实际 %r）" % (i, tid))
    return items, problems, []


# ---------------------------------------------------------------- 渲染
def visible(lines):
    """剔掉 HTML 注释块与空行，只留会被渲染的行。"""
    out, in_comment = [], False
    for ln in lines:
        s = ln.strip()
        if in_comment:
            if "-->" in s:
                in_comment = False
            continue
        if s.startswith("<!--"):
            if "-->" not in s:
                in_comment = True
            continue
        if s == "":
            continue
        out.append(ln.rstrip())
    return out


def get_value(item, path):
    cur = item
    for seg in path.split("."):
        if not isinstance(cur, dict):
            return ""
        cur = cur.get(seg, "")
        if cur is None:
            return ""
    return str(cur)


def fill(template_line, item):
    return re.sub(r"\{\{\s*([\w.]+)\s*\}\}", lambda m: get_value(item, m.group(1)), template_line).rstrip()


def render(ttype, items, template_path):
    text = template_path.read_text(encoding="utf-8-sig")
    out = []
    for ln in visible(text.splitlines()):
        if "{{" in ln:
            out.extend(fill(ln, it) for it in items)
        else:
            out.append(ln.rstrip())
    return "\n".join(out).rstrip() + "\n"


def region(text, marker):
    begin = "<!-- plan-table:%s:start -->" % marker
    finish = "<!-- plan-table:%s:end -->" % marker
    if begin not in text or finish not in text:
        return ""
    return text.split(begin, 1)[1].split(finish, 1)[0]


def front_block(text):
    """按文档自身算首屏数字：不读 JSON，读的是「表里现在有什么」。

    这样首屏与表格永远同源；用 JSON 数会在「写过一次表、又改了 JSON 没重写」时
    出现两份数字，而读者只看得到其中一份。
    """
    ac_rows = [ln for ln in text.splitlines() if re.match(r"^\|\s*AC-\d", ln.strip())]
    # 按 TC 编号形状认行：表头是「TC-ID」，直接按「| TC-」前缀数会把表头算成一条用例。
    tc_row = re.compile(r"^\|\s*TC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-\d{3,}\s*\|")
    cases = [ln for ln in region(text, "cases").splitlines() if tc_row.match(ln.strip())]
    regs = [ln for ln in region(text, "regression").splitlines() if tc_row.match(ln.strip())]
    p0 = sum(1 for ln in cases if re.search(r"\|\s*P0\s*\|", ln))
    undecided = ""
    for ln in text.splitlines():
        if ln.strip().startswith("**未决与风险**"):
            undecided = ln.split("**未决与风险**", 1)[-1].lstrip("：: ").strip()
    if not undecided:
        pending = "没写「未决与风险」一行：模板要求写「无」，或写明待谁答复、何时答复"
    elif undecided in ("无", "无。"):
        pending = "无"
    else:
        pending = "有，见文末「未决与风险」（写明待谁答复、何时答复）"
    lines = [
        FRONT_BEGIN,
        "**这份计划验什么**：%d 条验收标准 → %d 条用例（P0 %d 条）· 待回归 %d 条"
        % (len(ac_rows), len(cases), p0, len(regs)),
        "",
        "**要你确认的三件事**：① 覆盖够不够（§2 追溯表：每条 AC 至少一条用例，"
        "反向也要看用例的「AC」列是否为空）② 预期对不对（§3.1：别把实现现状当成需求）"
        "③ 数据准备做不做得出来（§3 开头约定与每条用例的「数据准备」）",
        "",
        "**还没定的事**：%s" % pending,
        "",
        FRONT_END,
    ]
    return "\n".join(lines)


def refresh_front(doc_path):
    """写表后按文档重算首屏。返回要打印的一句说明；无标记时说明怎么补。"""
    text = doc_path.read_text(encoding="utf-8-sig")
    if FRONT_BEGIN not in text or FRONT_END not in text:
        return ("（未找到首屏标记 %s，跳过；按 templates/test-template.md 补「先读这一段」）"
                % FRONT_BEGIN)
    nl = "\r\n" if "\r\n" in text else "\n"
    head, rest = text.split(FRONT_BEGIN, 1)
    _, tail = rest.split(FRONT_END, 1)
    block = front_block(text).replace("\n", nl)
    with io.open(str(doc_path), "w", encoding="utf-8", newline="") as f:
        f.write(head + block + tail)
    return "（首屏已按表格重算）"


def write_into(doc_path, marker, table_md):
    text = doc_path.read_text(encoding="utf-8-sig")
    nl = "\r\n" if "\r\n" in text else "\n"
    begin = "<!-- plan-table:%s:start -->" % marker
    finish = "<!-- plan-table:%s:end -->" % marker
    if begin not in text or finish not in text:
        die("目标文档缺少权威区标记 %s / %s，请先按 templates/test-template.md 建立骨架" % (begin, finish))
    head, rest = text.split(begin, 1)
    _, tail = rest.split(finish, 1)
    body = table_md.replace("\r\n", "\n").replace("\n", nl)
    with io.open(str(doc_path), "w", encoding="utf-8", newline="") as f:
        f.write(head + begin + nl + body + finish + tail)


# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(description="用例 JSON → test.md 表格")
    ap.add_argument("-t", "--type", required=True, choices=list(TEMPLATES))
    ap.add_argument("-j", "--json", required=True, help="数据文件；- 表示标准输入")
    ap.add_argument("-w", "--write", default="", help="就地写入该文档的权威区（幂等）")
    ap.add_argument("-o", "--out", default="", help="输出到独立文件")
    args = ap.parse_args()

    raw = sys.stdin.read() if args.json == "-" else Path(args.json).read_text(encoding="utf-8-sig")
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        die("JSON 解析失败：第 %d 行第 %d 列 — %s" % (e.lineno, e.colno, e.msg))

    items, problems, warnings = (check_cases(doc) if args.type == "cases"
                                 else check_regression(doc))

    if problems:
        sys.stderr.write("%s 数据校验失败：共 %d 条记录，发现 %d 处问题。\n"
                         % (args.type, len(items), len(problems)))
        for p in problems:
            sys.stderr.write("  - %s\n" % p)
        if warnings:
            sys.stderr.write("另有 %d 条提示：\n" % len(warnings))
            for w in warnings:
                sys.stderr.write("  * %s\n" % w)
        sys.stderr.write("每条都写明了「哪条记录、哪个字段、期望什么」。"
                         "改 JSON 后重跑这一条命令即可。\n"
                         "不要手改 Markdown 表格——表格是脚本生成的，手改的地方下次会被覆盖。\n")
        raise SystemExit(1)

    table = render(args.type, items, TEMPLATE_DIR / TEMPLATES[args.type])

    if args.write:
        write_into(Path(args.write), args.type, table)
        note = refresh_front(Path(args.write))
        emit("已写入 %s 的 %s 区（%d 条）%s" % (args.write, args.type, len(items), note))
    elif args.out:
        Path(args.out).write_text(table, encoding="utf-8")
        emit("已输出 %s（%d 条）" % (args.out, len(items)))
    else:
        emit(table)

    if warnings:
        sys.stderr.write("[提示] %d 条断言未见出处锚点（不阻断）：\n" % len(warnings))
        for w in warnings:
            sys.stderr.write("  * %s\n" % w)


if __name__ == "__main__":
    main()
