#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 test.md 的 TC-ID 核对一次测试执行：计划说的和实际跑的是不是一回事。

做四件事：
  1. 从 test.md §3.1 / §3.2 读出计划用例（TC-ID、优先级、证据要求）；
  2. 从目标工程的测试报告（默认 target/failsafe-reports/*.xml）读出实际结果；
  3. 双向对账 + 证据落盘校验，列出计划未执行、计划外执行、无法归属、证据缺口；
  4. 与上一轮比对：--out 指向的 run.json 若已存在，按稳定 ID 算「已消除 / 仍存在 / 新增」。
     每条阻断项有固定 ID（如 `missing:TC-ORD-003`），改措辞或排序不会被算成修好了。

不做的事：不判断言对不对、不判代码质量、不改任何文件（--out / --report 除外）。

用法:
    python check_tc.py --test-md .aac/{change_id}/test.md
    python check_tc.py --test-md .aac/{change_id}/test.md \
        --out .aac/{change_id}/qa/run.json --report .aac/{change_id}/qa/run.md

退出码: 0 无偏差且无 P0/P1 失败；1 存在偏差或失败；2 输入缺失（没跑成，不是通过）。
"""

import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

TC_RE = re.compile(r"(?:^|_)TC[_-]([A-Za-z0-9]+)[_-](\d{3,})$", re.I)
TC_ID_RE = re.compile(r"^TC-[A-Za-z0-9]+(?:-[A-Za-z0-9]+)*-\d{3,}$")

EVIDENCE_FILES = {
    # 名称候选 → 满足方式。库证据必须成对：只有 before 没有 after 等于没有基线。
    "response": (("response.json", "response.txt", "response.http"), "any"),
    "database": (("before.json", "after.json"), "all"),
    "log": (("app.log", "test.log"), "any"),
}

CASES_BEGIN, CASES_END = "<!-- plan-table:cases:start -->", "<!-- plan-table:cases:end -->"
REG_BEGIN, REG_END = "<!-- plan-table:regression:start -->", "<!-- plan-table:regression:end -->"

MANUAL_NAME = "manual-review.json"
SAMPLE_MIN, SAMPLE_MAX = 3, 5


def die(msg, code=2):
    sys.stderr.write(msg.rstrip() + "\n")
    raise SystemExit(code)


def emit(text):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    sys.stdout.write(text if text.endswith("\n") else text + "\n")


# ---------------------------------------------------------------- 计划侧
def _table_rows(md_text, begin, end):
    """从权威区里取出表格行，按表头列名映射。"""
    if begin not in md_text or end not in md_text:
        return []
    block = md_text.split(begin, 1)[1].split(end, 1)[0]
    rows, header = [], None
    for raw in block.splitlines():
        line = raw.strip()
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if all(c and set(c) <= set("-: ") for c in cells):
            continue
        if len(cells) != len(header):
            die("表格列数不一致（表头 %d 列，数据 %d 列）：%s" % (len(header), len(cells), line[:60]))
        rows.append(dict(zip(header, cells)))
    return rows


def parse_evidence(cell):
    """`响应+库` 这类枚举 → 三列布尔。空值按默认「响应」处理。"""
    text = (cell or "").strip()
    if not text:
        return {"response": True, "database": False, "log": False}
    alias = {
        "响应": "response", "response": "response",
        "库": "database", "数据库": "database", "database": "database",
        "日志": "log", "log": "log",
    }
    ev = {"response": False, "database": False, "log": False}
    for p in [x for x in re.split(r"[+＋、,，/\s]+", text) if x]:
        key = alias.get(p.lower() if p.isascii() else p)
        if key:
            ev[key] = True
    return ev


def parse_plan(test_md):
    """读出 §3.1 新增用例与 §3.2 回归用例。两者都要执行，都要对账。"""
    text = Path(test_md).read_text(encoding="utf-8-sig")
    if CASES_BEGIN not in text or CASES_END not in text:
        die("test.md 缺少 cases 权威区标记，无法对账。先按 aac-test-plan 技能渲染用例表。")

    cases = []
    for row in _table_rows(text, CASES_BEGIN, CASES_END):
        tid = row.get("TC-ID", "")
        if not TC_ID_RE.match(tid):
            die("test.md 存在不合法的 TC-ID：%r。请改 JSON 后重跑 plan_table.py。" % tid)
        pr = (row.get("优先级", "") or "").strip()
        cases.append({
            "tc_id": tid,
            "kind": "new",
            "title": row.get("场景", ""),
            "priority": pr if pr in ("P0", "P1", "P2", "P3") else "P2",
            "evidence": parse_evidence(row.get("证据", "")),
        })

    # 回归用例：存量已验证，必须一起跑；不要求重新取证（证据属于其原始计划）
    seen = {c["tc_id"] for c in cases}
    for row in _table_rows(text, REG_BEGIN, REG_END):
        tid = row.get("TC-ID", "")
        if not TC_ID_RE.match(tid) or tid in seen:
            continue
        cases.append({
            "tc_id": tid,
            "kind": "regression",
            "title": row.get("说明", "") or row.get("来源", ""),
            "priority": "P1",
            "evidence": {"response": False, "database": False, "log": False},
        })
        seen.add(tid)

    if not cases:
        die("test.md 用例表为空，没有可对账的用例。")
    return cases


# ---------------------------------------------------------------- 执行侧
def parse_reports(reports_dir):
    files = sorted(Path(reports_dir).glob("*.xml"))
    if not files:
        die("找不到测试报告：%s 下没有 XML。先确认 mvn verify 真的跑了集成测试。" % reports_dir)

    results, dup = [], {}
    for f in files:
        try:
            root = ET.parse(str(f)).getroot()
        except ET.ParseError as e:
            die("报告解析失败 %s：%s" % (f.name, e))
        suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
        for ts in suites:
            for tc in ts.findall("testcase"):
                name, cls = tc.get("name", ""), tc.get("classname", "")
                m = TC_RE.search(name) or TC_RE.search(cls)
                tid = "TC-%s-%s" % (m.group(1).upper(), m.group(2)) if m else ""
                status, detail = "PASS", ""
                for tag, st in (("failure", "FAIL"), ("error", "ERROR"), ("skipped", "SKIP")):
                    node = tc.find(tag)
                    if node is not None:
                        status = st
                        detail = (node.get("message") or (node.text or "")).strip()
                        break
                key = tid or ("%s#%s" % (cls, name))
                dup[key] = dup.get(key, 0) + 1
                results.append({"tc_id": tid, "class": cls, "method": name, "status": status,
                                "seconds": float(tc.get("time") or 0), "detail": detail[:1500]})
    return results, {k: v for k, v in dup.items() if v > 1}


def build_blockers(missing, extra, bad, gaps, untagged, extra_probs=()):
    """每条偏差一个稳定 ID，跨轮可比。

    ID 只由「偏差类型 + 主体」构成，不含措辞与数量：同一条问题在下一轮仍是同一个 ID，
    才能算出「已消除 / 仍存在 / 新增」。改措辞、改排序都不会让它看起来像修好了。
    """
    out = []
    for tid in missing:
        out.append({"id": "missing:" + tid, "kind": "missing", "text": "计划用例未执行 %s" % tid})
    for tid in extra:
        out.append({"id": "extra:" + tid, "kind": "extra", "text": "执行了计划外用例 %s" % tid})
    for tid in bad:
        out.append({"id": "fail:" + tid, "kind": "fail", "text": "%s 未通过" % tid})
    for g in gaps:
        out.append({"id": "evidence:" + g["tc_id"], "kind": "evidence",
                    "text": "%s 证据缺 %s" % (g["tc_id"], ",".join(g["missing"]))})
    for r in untagged:
        out.append({"id": "untagged:%s#%s" % (r["class"], r["method"]), "kind": "untagged",
                    "text": "方法名未带 TC-ID：%s#%s" % (r["class"].split(".")[-1], r["method"])})
    out.extend(extra_probs)
    return out


def load_previous(out_path):
    """读上一轮 run.json（同一个 --out 路径）。不存在即首轮。"""
    if not out_path:
        return None
    p = Path(out_path)
    if not p.exists():
        return None
    try:
        # utf-8-sig：Windows 侧工具（PowerShell 5.1、记事本）常带 BOM，
        # 用 utf-8 读会解析失败，销项被静默当成首轮。
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as e:
        sys.stderr.write("警告：上一轮 run.json 无法解析（%s），本轮销项按首轮计。\n" % e)
        return None
    has_detail = isinstance(data.get("blockers"), list)
    ids = {b["id"] for b in data.get("blockers", []) if isinstance(b, dict) and b.get("id")}
    return {"round": data.get("round") or 0, "verdict": data.get("verdict"),
            "ids": ids if has_detail else None, "counts": data.get("counts") or {}}


def compare(prev, cur_ids):
    """已消除 / 仍存在 / 新增。上一轮没有逐条明细时返回 None，不假装比过。"""
    if not prev or prev["ids"] is None:
        return None
    return {"resolved": sorted(prev["ids"] - cur_ids),
            "still": sorted(prev["ids"] & cur_ids),
            "new": sorted(cur_ids - prev["ids"])}



def check_evidence(evidence_root, planned):
    """按计划的证据列核文件存在性。不核内容——内容对不对要人打开看。

    `响应` / `日志` 任一同族文件存在即可；`库` 的 before 与 after 必须都在，
    少一个就没有可比基线（见 integration-test.md 第六节）。
    """
    root = Path(evidence_root)
    gaps = []
    for c in planned:
        d = root / c["tc_id"]
        missing = []
        for kind in ("response", "database", "log"):
            if not c["evidence"].get(kind):
                continue
            names, mode = EVIDENCE_FILES[kind]
            hit = {n: (d / n).exists() and (d / n).stat().st_size > 0 for n in names}
            if mode == "all":
                lacking = [n for n in names if not hit[n]]
            else:
                lacking = [] if any(hit.values()) else ["/".join(names)]
            missing.extend(lacking)
        c["evidenceMissing"] = missing
        if missing:
            gaps.append({"tc_id": c["tc_id"], "missing": missing})
    return gaps


def load_manual(change_dir, planned_ids, manual_path=""):
    """读 qa/manual-review.json：抽样与反证是否留痕、记录是否合规。

    脚本判不了「抽样的结论对不对」——那要人打开断言与证据看。但记录本身有硬要求：
    抽了几条、是不是计划内的用例、反证红了没有、代码恢复了没有。这四件事不满足，
    说明这一步根本没做，或者做了没留痕，两种都不能算 PASS。

    留痕的意义不在于多一个文件，而在于报告的最后一份产物能自己回答
    「这批测试可信吗」——否则答案只存在于当时那段对话里。
    """
    path = Path(manual_path) if manual_path else Path(change_dir) / "qa" / MANUAL_NAME
    if not path.exists():
        return None, [{"id": "manual:missing", "kind": "manual",
                       "text": "缺 qa/manual-review.json：抽样与反证未留痕，"
                               "PASS 不成立（见 SKILL 第二节、第三节）"}]
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except Exception as e:  # noqa: BLE001
        return None, [{"id": "manual:unreadable", "kind": "manual",
                       "text": "qa/manual-review.json 无法解析：%s" % e}]

    probs = []
    samples = data.get("samples")
    if not isinstance(samples, list):
        probs.append({"id": "manual:samples", "kind": "manual",
                      "text": "manual-review.json 缺 samples 数组"})
        samples = []
    if samples and not (SAMPLE_MIN <= len(samples) <= SAMPLE_MAX):
        probs.append({"id": "manual:samples-count", "kind": "manual",
                      "text": "抽样 %d 条，应为 %d~%d 条" % (len(samples), SAMPLE_MIN, SAMPLE_MAX)})
    for s in samples:
        tid = (s or {}).get("tc") or ""
        if tid not in planned_ids:
            probs.append({"id": "manual:sample:%s" % (tid or "?"), "kind": "manual",
                          "text": "抽样引用了计划外的用例 %s" % (tid or "(空)")})
            continue
        if not (s.get("assertOk") and s.get("evidenceOk")):
            probs.append({"id": "manual:sample:%s" % tid, "kind": "manual",
                          "text": "%s 抽样未通过：断言对不上预期或证据无法复算" % tid})

    cp = data.get("counterProof") or {}
    if not isinstance(cp, dict) or not cp.get("tc"):
        probs.append({"id": "manual:counterproof", "kind": "manual",
                      "text": "manual-review.json 缺 counterProof（反证一条是必做项）"})
    else:
        if cp.get("tc") not in planned_ids:
            probs.append({"id": "manual:counterproof-plan", "kind": "manual",
                          "text": "反证对象 %s 不在计划用例里" % cp.get("tc")})
        if not str(cp.get("changed") or "").strip():
            probs.append({"id": "manual:counterproof-changed", "kind": "manual",
                          "text": "反证未写改坏了哪里（changed）"})
        if cp.get("red") is not True:
            probs.append({"id": "manual:counterproof:red", "kind": "manual",
                          "text": "反证未变红：%s 是假绿，这条用例证明不了任何东西" % cp.get("tc")})
        if cp.get("red") is True and cp.get("restored") is not True:
            probs.append({"id": "manual:counterproof:restored", "kind": "manual",
                          "text": "反证后未恢复代码：%s 的结论建立在改坏的工程上" % cp.get("tc")})
    return data, probs


def verify_evidence(evidence_root, planned):
    """打开证据文件，核「可复算」与「取数时点」。只判机器能判的，判不了的留给抽样。

    三类问题都能从文件本身读出来，不需要人：
      占位符不符 —— SQL 里 `?` 的个数与 args 的长度不等，复核者照着重放会报参数越界；
      时序可疑   —— before 与 after 的 `at` 完全相同，说明两个快照是同一次查询取的，
                    文件存在但证明不了「Act 之前」与「Act 之后」；
      无 SQL     —— 只有 result 没有 sql，值来自字面量而非查询，无法复算。

    这三类恰好是「文件都在、存在性校验全过」的假证据。只判存在性的话，
    它们只能靠抽样碰上——13 条抽 5 条，剩下 8 条没人看。
    """
    root = Path(evidence_root)
    probs = []
    for c in planned:
        d = root / c["tc_id"]
        if not d.is_dir():
            continue
        snaps = {}
        for phase in ("before", "after"):
            f = d / (phase + ".json")
            if not f.exists():
                continue
            try:
                obj = json.loads(f.read_text(encoding="utf-8-sig"))
            except Exception as e:  # noqa: BLE001
                probs.append({"id": "evcheck:%s:%s" % (c["tc_id"], phase), "kind": "evidenceContent",
                              "text": "%s 的 %s.json 无法解析：%s" % (c["tc_id"], phase, e)})
                continue
            if isinstance(obj, dict):
                snaps[phase] = obj
                for key, node in obj.items():
                    if not isinstance(node, dict):
                        continue
                    pid = "evcheck:%s:%s:%s" % (c["tc_id"], phase, key)
                    sql = str(node.get("sql") or "").strip()
                    args = node.get("args")
                    if not sql:
                        probs.append({"id": pid, "kind": "evidenceContent",
                                      "text": "%s 的 %s.%s 没有 sql，值不可复算" % (c["tc_id"], phase, key)})
                    elif args is None:
                        probs.append({"id": pid, "kind": "evidenceContent",
                                      "text": "%s 的 %s.%s 缺 args 字段" % (c["tc_id"], phase, key)})
                    elif sql.count("?") != len(args):
                        probs.append({"id": pid, "kind": "evidenceContent",
                                      "text": "%s 的 %s.%s：SQL 有 %d 个占位符，args 有 %d 个"
                                              % (c["tc_id"], phase, key, sql.count("?"), len(args))})
        b, a = snaps.get("before") or {}, snaps.get("after") or {}
        for key in b:
            if key not in a:
                probs.append({"id": "evcheck:%s:pair:%s" % (c["tc_id"], key), "kind": "evidenceContent",
                              "text": "%s 的 %s 只有 before 没有 after，没有可比基线" % (c["tc_id"], key)})
                continue
            tb = str((b[key] or {}).get("at") or "")
            ta = str((a.get(key) or {}).get("at") or "")
            if tb and ta and tb == ta:
                probs.append({"id": "evcheck:%s:timestamp:%s" % (c["tc_id"], key),
                              "kind": "evidenceContent",
                              "text": "%s 的 %s 前后快照时间戳相同（%s），不是 Act 前后各取一次"
                                      % (c["tc_id"], key, tb)})
    return probs


# ---------------------------------------------------------------- 输出
def round_line(payload):
    """第一行要能回答「这是第几次、比上次好了没有」。"""
    rnd, prev, cmp = payload.get("round") or 1, payload.get("previous"), payload.get("comparison")
    if not prev:
        return "第 %d 轮" % rnd
    tail = "上一轮 %s" % (prev.get("verdict") or "?")
    if prev.get("blockers") is not None:
        tail += "，偏差 %d → %d" % (prev["blockers"], len(payload.get("blockers") or []))
    return "第 %d 轮（%s）" % (rnd, tail)


def settle_line(payload):
    cmp = payload.get("comparison")
    if cmp is None:
        return "上一轮无逐条明细，本轮不计销项" if payload.get("previous") else ""
    return "已消除 %d · 仍存在 %d · 新增 %d" % (
        len(cmp["resolved"]), len(cmp["still"]), len(cmp["new"]))


def render_manual(data):
    """抽样与反证的人读版。没有它就写明没有——空白会被读成「都没问题」。"""
    L = ["## 抽样与反证", ""]
    if not data:
        L += ["> **未留痕**：本轮没有 `qa/manual-review.json`，抽样与反证没有可核的记录。",
              "> 对账只证明「跑过的和计划的是同一批」，证明不了断言写得对，也证明不了断言会红。",
              "> 缺这一节时，`PASS` 只覆盖对账部分。", ""]
        return L

    samples = data.get("samples") or []
    L.append("抽样 %d 条：%s" % (len(samples),
                                "、".join(str(s.get("tc") or "?") for s in samples) or "无"))
    L.append("")
    if samples:
        L += ["| TC-ID | 断言对预期 | 证据可复算 | 说明 |", "|---|---|---|---|"]
        for s in samples:
            L.append("| %s | %s | %s | %s |" % (
                s.get("tc") or "?",
                "是" if s.get("assertOk") else "**否**",
                "是" if s.get("evidenceOk") else "**否**",
                str(s.get("note") or "").replace("|", "\\|")))
        L.append("")

    cp = data.get("counterProof") or {}
    if cp:
        L.append("反证：%s · 改坏 %s · %s · %s" % (
            cp.get("tc") or "?",
            cp.get("changed") or "(未写改坏了哪里)",
            "**已变红**" if cp.get("red") is True else "**未变红，属假绿**",
            "已恢复" if cp.get("restored") is True else "**未恢复**"))
        if cp.get("message"):
            L.append("")
            L.append("> 失败信息：%s" % str(cp["message"]).replace("\n", " ")[:300])
        L.append("")
    return L


# ---------------------------------------------------------------- 人话翻译
#
# 结论要能被不写代码的人读懂：他只需要知道「哪类事没做成、为什么不能算通过、
# 该让谁去补」。TC-ID 与文件名保留，但排在后面——先给判断，再给定位。

BLOCKER_ADVICE = {
    "missing": ("有 {n} 条计划好的测试没跑",
                "没跑等于空白：既不算通过，也不算失败。上线时要证明的事情里，"
                "这几条没有任何证据。",
                "让开发补跑。如果本来就不该做，从计划里删掉并写明原因——"
                "不要留着不跑。"),
    "extra": ("有 {n} 条测试不在计划里",
              "计划外的测试没人核过它的预期，可能断错了东西；也让「每条需求都被验过」"
              "这句话算不清。",
              "要么补进计划（写清对应哪条验收标准），要么删掉。"),
    "fail": ("有 {n} 条核心测试没通过",
             "这些是主流程或关键错误路径。没过，说明当前代码在这几件事上是错的。",
             "看测试输出里的「期望 / 实际」：改代码，不要改断言。"
             "改断言等于把缺陷记成需求。"),
    "evidence": ("有 {n} 条测试跑过了，但证据没存下来",
                 "没有证据就无法复核：现在说通过，过两周没人能证明它当时真的通过。",
                 "让开发确认证据保存目录（qa.evidence.dir）配好后重跑。"),
    "untagged": ("有 {n} 个测试方法没标编号，不知道对应哪条用例",
                 "对不上号，就分不清哪条需求被验过、哪条没有。",
                 "按 TC-xxx 规则改测试方法名。方法名里的编号是对账的唯一依据。"),
    "manual": ("抽样复核与反证不合格（{n} 项）",
               "反证是故意把代码改坏，看测试会不会报错。不报错就说明这条测试是假绿的："
               "它永远通过，也永远证明不了任何事。",
               "补做：抽 2~3 条复核 + 反证 1 条，记录「改坏了哪里、确实报错了、已恢复」。"),
    "evidenceContent": ("有 {n} 处证据内容对不上",
                        "存下来的 SQL 和参数对不上，或者前后快照是同一时刻——"
                        "这样的证据没法复算。",
                        "让开发重跑这几条用例，确保存的是操作前后的真实查询。"),
}

FALLBACK_ADVICE = ("有 {n} 项核对没通过", "这一步不通过，结论不能算数。", "按下面列出的条目逐条处理。")


def blocker_ids(items, limit=6):
    """只展示能定位的编号。`manual:missing` 这类内部 id 对读者没有意义，不显示。"""
    ids = []
    for b in items:
        raw = b["id"].split(":", 1)[-1] if ":" in b["id"] else b["id"]
        if re.search(r"^TC[-_]", raw) or "#" in raw or re.search(r"\.[a-z]+$", raw):
            ids.append(raw)
    if not ids:
        return ""
    return "、".join(ids[:limit]) + ("…" if len(ids) > limit else "")


def gap_cell(gaps, limit=5):
    """证据缺口一行里塞 34 条会把表撑爆，读的人也看不出多严重。列前几条 + 总数。"""
    if not gaps:
        return ""
    head = "、".join("%s(缺 %s)" % (g["tc_id"], ",".join(g["missing"])) for g in gaps[:limit])
    return head + ("；等共 %d 条" % len(gaps) if len(gaps) > limit else "")


def group_blockers(blockers):
    """按类型归组，保持首次出现的顺序。逐条罗列会刷屏，且同类问题处理方式一样。"""
    groups = {}
    for b in blockers:
        groups.setdefault(b.get("kind") or "other", []).append(b)
    return groups


def advice_of(kind, n):
    title, why, todo = BLOCKER_ADVICE.get(kind, FALLBACK_ADVICE)
    return title.format(n=n), why, todo


def render_md(payload):
    c = payload["counts"]
    L = ["# 集成测试执行核对", "",
         "| 项 | 内容 |", "|---|---|",
         "| 结论 | **%s** |" % payload["verdict"],
         "| 轮次 | %s |" % round_line(payload),
         "| 用例 | %d（新增 %d / 回归 %d） |" % (payload["total"], payload["newTotal"], payload["regressionTotal"]),
         "| 通过 / 失败 / 错误 / 跳过 / 未执行 | %d / %d / %d / %d / %d |" % (
             c.get("PASS", 0), c.get("FAIL", 0), c.get("ERROR", 0), c.get("SKIP", 0), c.get("NOT_RUN", 0)),
         "| 计划未执行 | %s |" % (", ".join(payload["missing"]) or "无"),
         "| 计划外执行 | %s |" % (", ".join(payload["extra"]) or "无"),
         "| 无法归属 | %s |" % (", ".join("%s#%s" % (u["class"].split(".")[-1], u["method"])
                                          for u in payload["untagged"]) or "无"),
         "| 证据缺口 | %s |" % (gap_cell(payload["evidenceGaps"]) or "无"),
         "| 销项 | %s |" % (settle_line(payload) or "无"),
         ""]
    if not payload.get("evidenceContentChecked", True):
        L.append("> **证据内容未校验**（`--no-evidence-content`）：本表只判了文件是否落盘，"
                 "没有核 SQL 占位符、取数时点与 args。这份结论不覆盖「证据能否复算」。\n")
    cmp = payload.get("comparison")
    if payload["blockers"]:
        L += ["## 你现在要做什么", "",
              "**这不是代码风格问题，是有测试没做成或证据不成立。** 逐类处理完重跑：", ""]
        for i, (kind, bs) in enumerate(group_blockers(payload["blockers"]).items(), 1):
            title, why, todo = advice_of(kind, len(bs))
            locs = blocker_ids(bs)
            L.append("%d. **%s**%s  " % (i, title, "（%s）" % locs if locs else ""))
            L.append("   为什么不行：%s  " % why)
            L.append("   怎么办：%s" % todo)
        L.append("")
    elif payload["verdict"] == "PASS":
        L += ["## 结论说明", "",
              "计划内的用例全部执行、断言与预期一致、证据可复算，抽样与反证也已留痕。"
              "这份结论只覆盖「测试验过的范围」——测试没覆盖到的需求不在其中。", ""]
    # 逐轮对比下沉到「要做什么」之后：它回答「比上轮好了多少」，是查证用的，
    # 不决定现在要不要动手。放前面会把「先看结论、再看要做什么」的路径挡开。
    if cmp:
        L += ["## 与上一轮对比", ""]
        for key, label in (("resolved", "已消除"), ("still", "仍存在"), ("new", "新增")):
            ids = cmp[key]
            show = "、".join(ids[:5]) + ("… 等 %d 条" % len(ids) if len(ids) > 5 else "")
            L.append("- **%s**（%d）：%s" % (label, len(ids), show or "无"))
        L.append("")
    L += render_manual(payload.get("manual"))
    L += ["## 逐用例", "", "| TC-ID | 类型 | 优先级 | 结果 | 证据 |", "|---|---|---|---|---|"]
    for case in payload["cases"]:
        ev = "缺 " + ",".join(case["evidenceMissing"]) if case.get("evidenceMissing") else (
            ",".join(k for k, v in case["evidence"].items() if v) or "—")
        kind = "回归" if case.get("kind") == "regression" else "新增"
        L.append("| %s | %s | %s | %s | %s |" % (case["tc_id"], kind, case["priority"], case["status"], ev))
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="按 TC-ID 核对测试执行结果")
    ap.add_argument("--target", default=".", help="工程根，用于推断报告目录")
    ap.add_argument("--test-md", required=True, help="计划文档 test.md，其所在目录即变更目录")
    ap.add_argument("--reports", default="", help="报告目录，默认 <target>/target/failsafe-reports")
    ap.add_argument("--evidence", default="", help="证据目录，默认 <test.md 所在目录>/qa/evidence")
    ap.add_argument("--manual", default="",
                    help="抽样与反证记录，默认 <变更目录>/qa/manual-review.json")
    ap.add_argument("--no-evidence-content", action="store_true",
                    help="跳过证据内容校验（只判文件是否存在）。证据若不由本工具链产出时使用，"
                         "报告中会写明未校验内容")
    ap.add_argument("--out", default="", help="输出 JSON，建议 <变更目录>/qa/run.json")
    ap.add_argument("--report", default="", help="输出 Markdown，建议 <变更目录>/qa/run.md")
    args = ap.parse_args()

    root = Path(args.target).resolve()
    change_dir = Path(args.test_md).resolve().parent
    reports = Path(args.reports) if args.reports else root / "target" / "failsafe-reports"
    evidence = Path(args.evidence) if args.evidence else change_dir / "qa" / "evidence"

    planned = parse_plan(args.test_md)
    actual, dups = parse_reports(reports)
    gaps = check_evidence(evidence, planned)

    by_tid = {}
    for r in actual:
        if r["tc_id"]:
            by_tid.setdefault(r["tc_id"], []).append(r)
    planned_ids, actual_ids = {c["tc_id"] for c in planned}, set(by_tid)
    missing = sorted(planned_ids - actual_ids)
    extra = sorted(actual_ids - planned_ids)
    untagged = [r for r in actual if not r["tc_id"]]

    manual, manual_probs = load_manual(change_dir, planned_ids, args.manual)
    ev_probs = [] if args.no_evidence_content else verify_evidence(evidence, planned)

    rank = {"PASS": 0, "SKIP": 1, "FAIL": 2, "ERROR": 3}
    for c in planned:
        rs = by_tid.get(c["tc_id"], [])
        if not rs:
            c["status"] = "NOT_RUN"
        else:
            worst = max(rs, key=lambda r: rank.get(r["status"], 0))
            c["status"], c["detail"] = worst["status"], worst["detail"]

    counts = {}
    for c in planned:
        counts[c["status"]] = counts.get(c["status"], 0) + 1

    bad = [c["tc_id"] for c in planned if c["priority"] in ("P0", "P1") and c["status"] in ("FAIL", "ERROR")]
    blocking = []
    if missing:
        blocking.append("计划用例未执行 %d 条：%s" % (len(missing), ", ".join(missing[:8])))
    if extra:
        blocking.append("执行了计划外用例 %d 条：%s" % (len(extra), ", ".join(extra[:8])))
    if gaps:
        blocking.append("证据未落盘 %d 条：%s" % (len(gaps),
                        ", ".join("%s(缺 %s)" % (g["tc_id"], ",".join(g["missing"])) for g in gaps[:6])))
    if bad:
        blocking.append("P0/P1 失败 %d 条：%s" % (len(bad), ", ".join(bad[:8])))
    if untagged:
        blocking.append("有 %d 条方法名未带 TC-ID，无法归属：%s" % (
            len(untagged), ", ".join("%s#%s" % (r["class"].split(".")[-1], r["method"]) for r in untagged[:5])))
    if manual_probs:
        blocking.append("抽样与反证留痕不合规 %d 项：%s" % (
            len(manual_probs), "；".join(p["text"] for p in manual_probs[:3])))
    if ev_probs:
        blocking.append("证据内容有问题 %d 处：%s" % (
            len(ev_probs), "；".join(p["text"] for p in ev_probs[:3])))

    blockers = build_blockers(missing, extra, bad, gaps, untagged, manual_probs + ev_probs)
    cur_ids = {b["id"] for b in blockers}
    prev = load_previous(args.out)
    cmp = compare(prev, cur_ids)

    payload = {
        "verdict": "FAIL" if blocking else "PASS",
        "round": (prev["round"] + 1) if prev else 1,
        "previous": None if not prev else {
            "round": prev["round"], "verdict": prev["verdict"],
            "blockers": None if prev["ids"] is None else len(prev["ids"])},
        "comparison": cmp,
        "counts": counts, "total": len(planned),
        "newTotal": sum(1 for c in planned if c.get("kind") != "regression"),
        "regressionTotal": sum(1 for c in planned if c.get("kind") == "regression"),
        "missing": missing, "extra": extra, "duplicates": dups,
        "untagged": [{"class": r["class"], "method": r["method"]} for r in untagged],
        "evidenceGaps": gaps, "blocking": blocking, "blockers": blockers, "cases": planned,
        "manual": manual,
        "evidenceContentChecked": not args.no_evidence_content,
    }

    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.report:
        Path(args.report).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report).write_text(render_md(payload), encoding="utf-8")
        emit("报告已写入 %s" % args.report)

    verdict_line = ("结论：通过 —— 计划内的测试都跑了，预期与实际一致，证据可以复算。"
                    if payload["verdict"] == "PASS" else
                    "结论：不通过 —— 有测试没做成，或证据不足以证明它通过。")
    lines = [verdict_line + "（%s）" % round_line(payload),
             "用例：%d 条（通过 %d / 失败 %d / 错误 %d / 跳过 %d / 未执行 %d）" % (
                 len(planned), counts.get("PASS", 0), counts.get("FAIL", 0),
                 counts.get("ERROR", 0), counts.get("SKIP", 0), counts.get("NOT_RUN", 0))]
    settle = settle_line(payload)
    if settle:
        lines.append("销项：" + settle)
    if manual:
        cp = manual.get("counterProof") or {}
        lines.append("抽样 %d 条 · 反证 %s（%s）" % (
            len(manual.get("samples") or []), cp.get("tc") or "未记",
            "已变红" if cp.get("red") is True else "未变红"))
    else:
        lines.append("抽样与反证：未留痕")
    if blockers:
        lines.append("")
        lines.append("── 必须先处理（%d 类，共 %d 条）%s"
                     % (len(group_blockers(blockers)), len(blockers), "─" * 24))
        for i, (kind, bs) in enumerate(group_blockers(blockers).items(), 1):
            title, why, todo = advice_of(kind, len(bs))
            locs = blocker_ids(bs)
            lines.append("%d. %s%s" % (i, title, "（%s）" % locs if locs else ""))
            lines.append("   为什么不行：%s" % why)
            lines.append("   怎么办：%s" % todo)
        lines.append("")
        lines.append("处理完重跑本命令；修复涉及业务逻辑时先重跑测试。")
    emit("\n".join(lines))
    raise SystemExit(0 if payload["verdict"] == "PASS" else 1)


if __name__ == "__main__":
    main()
