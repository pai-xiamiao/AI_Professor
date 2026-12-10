#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验 spec.md 的锚点结构：只查下游要机械消费的那三处。

阻断项（退出码 1）只来自三处锚点——它们是后续技能的直接输入，形状不对就接不上：

  1. §2 端点清单 + 请求/响应 JSON
     impl_checklist.py 按它渲染落地清单；JSON 解析不了，实现时就无从声明传输结构与校验。
  2. §3 字段表（字段 / 类型两列）
     aac-impl-code 按它建存储结构与变更脚本；字段表缺失或列名不对，落地时就只能猜表结构。
  3. §5 AC 表（AC-ID / 验收标准 / 涉及接口）
     aac-test-plan 按它建 RTM，check_tc.py 按 TC-ID 对账；编号对不上就断链。

挡的是「写错了但看起来对」，不是「写得差」。下游读 spec 的地方都按关键词与表头认，
认不出就跳过、不报错：端点编号写成 E-1，落地清单里就少一行；字段表列名写成 Field，
整节字段读空。构建照样绿。内容深浅由五问判断，脚本不在这里插嘴——写文档的人不该为了
过检查而迁就解析器。

命名风格不内置：表名与字段名的风格取自目标工程 constitution-map.json 的
scanPolicies.ddl.namingCase。档案没声明就不判——风格由项目宪法决定，
不由本技能决定。

用法:
    python check_spec.py --spec .aac/{change_id}/spec.md
    python check_spec.py --spec .aac/{change_id}/spec.md --profile constitution-map.json
    python check_spec.py --spec .aac/{change_id}/spec.md --json out.json --out check.txt
    python check_spec.py --spec .aac/{change_id}/spec.md --write-front

--write-front 重算「先读这一段」首屏里的数量并写回（模板已留 spec-front 标记）。
首屏是给「不做实现、但要拍板」的读者看的：这次做什么、要有多少东西、现在能不能
往下走、要他拍哪几处。数字一律从正文算，不靠手抄。

--profile 缺省从 spec 所在目录向上找 constitution-map.json，找不到就不查命名。

退出码: 0 锚点完整；1 锚点有缺口。
"""

import argparse
import io
import json
import re
import sys
from pathlib import Path

AC_ID = re.compile(r"^AC-\d{3,}$")
E_ID = re.compile(r"^E-\d{2,}$")
SNAKE = re.compile(r"^[a-z][a-z0-9_]*$")
PASCAL = re.compile(r"^[A-Z][A-Za-z0-9]*$")

# 条款号。左边界防 AC-001 被当成 C-001 抓走。
CLAUSE = re.compile(r"(?<![A-Za-z])C-\d{3,}")

# 「§1.2 无偏差」的几种写法，去掉标点后比对
EMPTY_DEVIATION = ("无", "无偏差", "暂无", "暂无偏差")

# 档案 scanPolicies.ddl.namingCase 的已知取值。不在表里的风格视为未声明。
NAMING_PATTERNS = {
    "snake_case": SNAKE,
    "camelCase": re.compile(r"^[a-z][A-Za-z0-9]*$"),
    "PascalCase": PASCAL,
}

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")

# 影响下游解析的提示加此前缀，输出时单列一段，与命名提示分开
DOWNSTREAM = "[下游] "

# 首屏（「先读这一段」）的权威区标记。块内文字由 --write-front 生成，
# 手改会在下一次检查时被判定与正文不符。
FRONT_BEGIN = "<!-- spec-front:start -->"
FRONT_END = "<!-- spec-front:end -->"
FRONT = "[首屏] "


# ---------------------------------------------------------------- 人话翻译
#
# 阻断有两层读者：动手改的人看技术细节，拍板的人只看「发生了什么、我可以怎么选」。
# 所以每条阻断配一段解释：第一句不带编号，选项写明代价，原文压到最后一行。
# 这一段只影响打印——payload 里的 blocking 保持原文，下游原样消费。

ADVICE = (
    (r"未决.*条款|§1\.2.*§6",
     "有一条标注「必须」的规定，被写成了「还没定」",
     "审查只认偏差表。写在这一栏，它会当成「本次没有偏离」直接放行，"
     "这条规定此后就没人管了——包括上线前的最后一次审查。",
     "A. 这是主动接受的风险 → 搬到「与宪法的偏差」表，四列写全："
     "哪一条 / 偏在哪 / 为什么接受 / 影响谁；§6 那行改成「已登记于偏差表」\n"
     "     B. 确实还没定 → 把条款号从 §6 删掉，改成「等谁、等什么答复」，"
     "并确认这次版本不含这块功能"),
    (r"缺少「## (接口设计|库表设计|验收标准)」",
     "有一整节没写，后面的步骤会读不到",
     "测试计划、代码生成、验收对账都按固定小节取内容；小节缺了它们不会报错，"
     "只是把这一块当成不存在，做出来的东西少一半也没人发现。",
     "补上这一节。可以先放标题与表格骨架，内容随后填——但表头列名不要改。"),
    (r"端点清单.*没有表格|缺少「端点清单」小节",
     "接口清单没写成表格，后面生成不了「要做哪些接口」的清单",
     "开发拿到的是自然语言描述，得自己一条条猜；猜漏的接口不会有测试，"
     "也不会有验收标准。",
     "按「编号 / 方法 / 路径 / 用途」四列补一张表，编号用 E-01 这种补零写法。"),
    (r"端点清单.*表头缺少",
     "接口清单的表头列名不对，程序认不出来",
     "程序按列名取数，列名写成「接口编号」它就当这列不存在，整张表读空，"
     "而且不报错。",
     "把列名改成「编号 / 方法 / 路径」。"),
    (r"接口编号不合法|接口编号重复",
     "接口编号的写法不统一，或者有两个接口用了同一个号",
     "验收标准要靠这个号去指「验的是哪个接口」。号对不上，那条验收就悬空，"
     "上线前没人能确认它到底验过没有。",
     "统一成 E-01 / E-02（两位补零），不要写成 E-1 或接口1。"),
    (r"json 块含省略号|不是合法 JSON|json 块为空",
     "接口的请求或响应示例不是完整的 JSON",
     "前端会直接复制这段去联调，开发会按它定字段。带省略号的示例等于没写，"
     "双方各猜一版，联调时才发现字段名不一样。",
     "把示例写全：每个字段都给名字和类型占位，不要用「...」省略。"),
    (r"没有字段表|表头缺少「字段」",
     "有张表只写了名字，没写它有哪些字段",
     "建表语句、实体类、字段校验都从这里取。缺了只能由开发自己定，"
     "而开发定的和你想的通常不是一回事。",
     "给这张表补一张字段表，两列就够：「字段 / 类型」，其余列可选。"),
    (r"字段名为空",
     "字段表里有一行没填字段名",
     "这行会被建成一个空名字的列，或者被静默跳过——两种都要在联调时才暴露。",
     "补上字段名，或者删掉这一行。"),
    (r"验收标准.*没有表格|表头缺少.*AC-ID",
     "没有可执行的验收标准表",
     "没有它，测试用例无从生成，「做完了没有」只能靠感觉。这是整条链上"
     "最不能被省的一节。",
     "按「AC-ID / 验收标准 / 涉及接口 / 验证方式」四列补表，"
     "每条写成能被验证的具体取值（状态码 400、字段为 null、库里新增 1 行），"
     "不写「正常」「合理」。"),
    (r"编号不合法.*AC-001|AC 编号重复|缺少验收标准",
     "验收标准的编号或内容不完整",
     "编号是它和测试用例之间唯一的对应关系。重号或漏写，用例就会挂错需求，"
     "对账时看起来全绿，实际有需求没测。",
     "编号用 AC-001 两位以上补零且不重复；每条都要写清「怎么算通过」。"),
    (r"涉及接口 .* 不在端点清单",
     "有验收标准指着一个不存在的接口",
     "指向不存在的接口，等于这条验收标准没有验证对象——写着要验，实际没人验。",
     "二选一：把接口补进端点清单，或者改这条验收标准的「涉及接口」。"),
)


def explain(problem):
    """把一条阻断翻译成（标题, 为什么, 怎么办）。认不出的原样返回 None。"""
    for pat, title, why, choice in ADVICE:
        if re.search(pat, problem):
            return title, why, choice
    return None


def die(msg):
    sys.stderr.write(msg.rstrip() + "\n")
    raise SystemExit(1)


def split_sections(text, level):
    """按指定级别的标题切分，返回 [(标题, 正文)]，保持顺序。"""
    pat = re.compile(r"^#{%d}\s+(.+?)\s*$" % level)
    out, cur, buf = [], None, []
    for line in text.splitlines():
        m = pat.match(line)
        if m:
            if cur is not None:
                out.append((cur, "\n".join(buf)))
            cur, buf = m.group(1), []
        elif cur is not None:
            buf.append(line)
    if cur is not None:
        out.append((cur, "\n".join(buf)))
    return out


def find_section(sections, keyword):
    for title, body in sections:
        if keyword in title:
            return title, body
    return None, None


def pending_body(top):
    """取 §6 里的「未决」段。

    「不做」与「未决」都是段落标记而非子标题，所以按行定位：从以「未决」开头的
    行取到下一个 ### 子标题或小节末尾。只取未决段是有意的——「不做」里引用条款
    （"单批 ≤ 500，宪法 C-086"）是说明依据，不是登记偏离。
    """
    body = find_section(top, "不做与未决")[1] or ""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        if re.match(r"^\s*(#+\s*)?\**\s*未决", line):
            out = []
            for nxt in lines[i + 1:]:
                if nxt.strip().startswith("### "):
                    break
                out.append(nxt)
            return "\n".join(out)
    return ""


def check_deviation_registry(top, problems, warnings):
    """§1.2 与 §6 未决的分工：偏离条款记在 §1.2，未决只放还没定的事。

    两者混用的后果是决定被伪装成待定：§1.2 写「无」，而一条 MUST 的偏离躺在
    §6 里，读者按未决处理，审查按「无偏差」处理，两边都不动它。
    """
    # §1.2 是三级标题，在 §1 的正文里；§6 未决是二级标题
    rel = find_section(top, "与宪法的关系")[1] or ""
    dev = ""
    for title, body in split_sections(rel, 3):
        if "偏差" in title:
            dev = body
            break
    pend = pending_body(top)
    if not pend:
        return
    cited = sorted(set(CLAUSE.findall(pend)))
    if not cited:
        return
    flat = re.sub(r"[\s。.]", "", dev)
    if flat in EMPTY_DEVIATION:
        problems.append(
            "§1.2「与宪法的偏差」写着「%s」，但 §6 未决里出现了条款 %s："
            "偏离 MUST 属于 §1.2，不是未决。未决的语义是「还没决定」，"
            "把已决定接受的偏离写在这里，审查会按「无偏差」放行。"
            % (dev.strip() or "空", "、".join(cited)))
        return
    overlapped = [c for c in cited if c in dev]
    if overlapped:
        warnings.append(
            "条款 %s 同时出现在 §1.2 偏差与 §6 未决：一处说已登记，一处说待答复，"
            "留着两份说法，改的时候容易只改一处。" % "、".join(overlapped))


def meta_value(text, key):
    """取头部信息表里某一行的值（| 一句话目标 | … |）。取不到返回空串。"""
    pat = re.compile(r"^\|\s*%s\s*\|\s*(.+?)\s*\|\s*$" % re.escape(key))
    for line in text.splitlines():
        m = pat.match(line.strip())
        if m:
            return m.group(1).strip()
    return ""


def row_count(body):
    """数一段正文里的表行。空表（只有表头）返回 0。"""
    return sum(len(t["rows"]) for t in all_tables(body))


def pending_count(top):
    """数 §6 未决里真正填了问题的行——模板留的空行不算。"""
    n = 0
    for t in all_tables(pending_body(top)):
        for r in t["rows"]:
            vals = [clean_cell(v) for k, v in r.items() if "问题" in k or "编号" in k]
            if any(vals):
                n += 1
    return n


def front_block(text, stats, problems_n):
    """生成首屏正文。

    这一块面向「不做实现、但要拍板」的读者，所以只放四件事：这次做什么、
    要有多少东西、现在能不能往下走、要他拍哪几处。逐条细节留在正文，
    想深究的人按括号里的 §号 翻。
    """
    goal = meta_value(text, "一句话目标") or "（头部信息表没填「一句话目标」）"
    out_of = meta_value(text, "本次不含") or "未声明"
    p0 = stats["p0"]
    ac_note = "%d 条" % stats["acs"] + ("（P0 %d 条）" % p0 if p0 else "")
    verdict = ("可以进下一步（0 处阻断）" if problems_n == 0 else
               "还不能进下一步：%d 处必须先改，看本次检查输出" % problems_n)
    lines = [
        FRONT_BEGIN,
        "**这次做什么**：%s" % goal,
        "",
        "**这次不做什么**：%s" % out_of,
        "",
        "| 要有 | 数量 | 谁看 |",
        "|---|---|---|",
        "| 接口 | %d 个 | 前端对接、后端实现 |" % stats["endpoints"],
        "| 库表 | %d 张 / %d 个字段 | 后端实现、DBA |" % (stats["tables"], stats["fields"]),
        "| 验收标准 | %s | 测试编写 |" % ac_note,
        "| 偏离宪法 | %d 处 | 评审会签（§1.2） |" % stats["deviations"],
        "| 未决 | %d 条 | 需求方答复（§6） |" % stats["pending"],
        "",
        "**现在能不能往下走**：%s" % verdict,
        "",
        "**要你拍板的三处**：① 端点清单（§2.1）② 验收标准（§5）"
        "③ 偏离与未决（§1.2 / §6）。其余章节给实现与测试看，不必逐段读。",
        "",
        FRONT_END,
    ]
    return "\n".join(lines)


def replace_front(text, block):
    """把首屏块换成 block，保持原有换行风格。没有标记时返回 None。"""
    if FRONT_BEGIN not in text or FRONT_END not in text:
        return None
    nl = "\r\n" if "\r\n" in text else "\n"
    head, rest = text.split(FRONT_BEGIN, 1)
    _, tail = rest.split(FRONT_END, 1)
    return head + block.replace("\n", nl) + tail


def current_front(text):
    if FRONT_BEGIN not in text or FRONT_END not in text:
        return ""
    return text.split(FRONT_BEGIN, 1)[1].split(FRONT_END, 1)[0]


def all_tables(body):
    """解析正文里的全部 Markdown 表，返回 [{'header': [...], 'rows': [{...}]}]。"""
    tables, header, rows, in_table = [], None, [], False
    for line in body.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            if in_table:
                tables.append({"header": header, "rows": rows})
                header, rows, in_table = None, [], False
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if not in_table:
            header, in_table = cells, True
            continue
        if all(c and set(c) <= set("-: ") for c in cells):
            continue
        rows.append(dict(zip(header, cells)))
    if in_table:
        tables.append({"header": header, "rows": rows})
    return tables


def need_cols(where, table, cols, problems):
    header = table["header"] or []
    for c in cols:
        if not any(c in h for h in header):
            problems.append("%s 表头缺少「%s」列，实际表头：%s" % (where, c, " | ".join(header)))
            return False
    return True


def clean_cell(s):
    return (s or "").strip().strip("`").strip()


def cell(row, key):
    """按表头取值，与 need_cols 的包含匹配同宽。

    need_cols 认「接口编号」含「编号」，但直接 r.get("编号") 取不到值——表头一旦写成
    「接口编号」，整列读空，报出来的却是"每行编号不合法"，把人指向错误的地方。
    """
    if key in row:
        return clean_cell(row[key])
    for h, v in row.items():
        if h and key in h:
            return clean_cell(v)
    return ""


def strip_num(title):
    return re.sub(r"^\d+(\.\d+)*\.?\s*", "", title).strip()


def json_blocks(body):
    out, buf, inside = [], [], False
    for line in body.splitlines():
        if line.strip().startswith("```json") and not inside:
            inside, buf = True, []
            continue
        if inside and line.strip().startswith("```"):
            out.append("\n".join(buf))
            inside = False
            continue
        if inside:
            buf.append(line)
    return out


def check_json(where, body, problems):
    for i, block in enumerate(json_blocks(body), 1):
        raw = re.sub(r"^\s*//.*$", "", block, flags=re.M)
        raw = raw.strip()
        if not raw:
            problems.append("%s 第 %d 个 json 块为空" % (where, i))
            continue
        if "..." in raw:
            problems.append("%s 第 %d 个 json 块含省略号，需写全字段（record 按它生成）" % (where, i))
            continue
        try:
            json.loads(raw)
        except Exception as e:
            problems.append("%s 第 %d 个 json 块不是合法 JSON（%s），片段：%s"
                            % (where, i, e, raw.replace("\n", " ")[:60]))


def resolve_naming(spec_path, profile_arg):
    """从目标工程档案取 DDL 命名风格，返回 (风格名, 正则)。

    档案缺失、未声明 namingCase、或取值不在已知集合内，一律返回 ("", None)，
    调用方据此跳过命名检查——风格是项目宪法的事，技能不替它决定。
    """
    path = Path(profile_arg) if profile_arg else None
    if path is None:
        for base in [spec_path.parent] + list(spec_path.parents):
            cand = base / "constitution-map.json"
            if cand.exists():
                path = cand
                break
    if path is None or not path.exists():
        return "", None
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return "", None
    style = ((data.get("scanPolicies") or {}).get("ddl") or {}).get("namingCase") or ""
    rx = NAMING_PATTERNS.get(style)
    return (style, rx) if rx else ("", None)


def main():
    ap = argparse.ArgumentParser(description="spec.md 锚点结构校验（只查下游会机械消费的三处）")
    ap.add_argument("--spec", required=True)
    ap.add_argument("--profile", default="",
                    help="评审档案路径，缺省从 spec 目录向上找 constitution-map.json")
    ap.add_argument("--json", default="")
    ap.add_argument("--out", default="", help="把校验结果另存为 UTF-8 文本，避免管道中文乱码")
    ap.add_argument("--write-front", action="store_true",
                    help="把「先读这一段」首屏按正文重算并写回（需模板里的 spec-front 标记）")
    args = ap.parse_args()

    path = Path(args.spec)
    if not path.exists():
        die("找不到 spec 文件：%s" % args.spec)
    text = path.read_text(encoding="utf-8-sig")
    top = split_sections(text, 2)
    problems, warnings = [], []
    naming_style, naming_rx = resolve_naming(path, args.profile)

    # ---------------- 0. 三处锚点所在章节 ----------------
    for name in ("接口设计", "库表设计", "验收标准"):
        if not find_section(top, name)[1]:
            problems.append("缺少「## %s」一节：下游技能按这一节的表工作，缺了接不上" % name)

    # §1.1 本次涉及条款：审查阶段靠它决定先判哪些条款。缺了不影响落地，
    # 但 code-review 的待审清单会退回宪法章节顺序——最先审到的是最容易判的技术栈章，
    # 而本次真正改动的那几章排在最后。只提示，不阻断：设计没写清楚不等于不能开工。
    if args.profile:
        rel_body = find_section(top, "与宪法的关系")[1] or ""
        if not rel_body:
            warnings.append(DOWNSTREAM + "缺「## 1. 与宪法的关系」一节：审查阶段靠其中的"
                                         "「本次涉及条款」决定先判哪些，缺了只能按宪法章节顺序排")
        elif "本次涉及条款" not in rel_body:
            warnings.append(DOWNSTREAM + "「与宪法的关系」缺「本次涉及条款」小节："
                                         "审查时待审清单只能按宪法章节顺序排")
        check_deviation_registry(top, problems, warnings)

    # ---------------- 1. 锚点①：端点清单 + JSON ----------------
    endpoints = {}
    api_body = find_section(top, "接口设计")[1] or ""
    subs = split_sections(api_body, 3)
    list_body = ""
    for title, body in subs:
        if "清单" in title:
            list_body = body
    if list_body:
        tables = all_tables(list_body)
        if not tables:
            problems.append("「端点清单」下没有表格：它是落地清单与实现的第一手输入")
        else:
            t = tables[0]
            if need_cols("端点清单", t, ("编号", "方法", "路径"), problems):
                for r in t["rows"]:
                    eid = cell(r, "编号")
                    where = eid or "(编号为空的行)"
                    if not E_ID.match(eid):
                        problems.append("%s 接口编号不合法，应为 E-01 形式——AC 的「涉及接口」靠它对应" % where)
                        continue
                    if eid in endpoints:
                        problems.append("接口编号重复：%s" % eid)
                    method = cell(r, "方法").upper()
                    p = cell(r, "路径")
                    if method not in METHODS:
                        warnings.append(DOWNSTREAM + "%s 方法「%s」不是大写 HTTP 方法，"
                                                    "明细小节按「方法 路径」匹配会读不到" % (where, method))
                    if not p.startswith("/"):
                        warnings.append(DOWNSTREAM + "%s 路径「%s」没以 / 开头，"
                                                    "明细小节匹配不到，生成时会补" % (where, p))
                    endpoints[eid] = {"method": method, "path": p}
    elif api_body:
        problems.append("「接口设计」缺少「端点清单」小节：实现与落地清单都从这里取条目")

    detail_hits = set()
    error_codes = set()
    for title, body in subs:
        if "清单" in title or "约定" in title:
            continue
        m = re.search(r"E-\d{2,}", title)
        if not m:
            continue
        eid = m.group(0)
        detail_hits.add(eid)
        label = strip_num(title).replace(eid, "").strip(" -—·")
        where = ("%s %s" % (eid, label)).strip()
        if not json_blocks(body):
            warnings.append(DOWNSTREAM + "%s 没有 JSON 示例，前端无法据此对接，实现时也无从声明传输结构" % where)
        check_json(where, body, problems)
        for r in (all_tables(body) or []):
            hdr = r["header"] or []
            if any("reasonCode" in h for h in hdr):
                col = [h for h in hdr if "reasonCode" in h][0]
                for row in r["rows"]:
                    error_codes.add(clean_cell(row.get(col)))

    for eid in endpoints:
        if eid not in detail_hits:
            warnings.append(DOWNSTREAM + "%s 在清单里出现了，但没有请求/响应小节" % eid)
    for eid in detail_hits:
        if eid not in endpoints:
            warnings.append(DOWNSTREAM + "%s 有明细小节，但不在端点清单里" % eid)

    # ---------------- 2. 锚点②：字段表 ----------------
    db_body = find_section(top, "库表设计")[1] or ""
    db_subs = split_sections(db_body, 3)
    declared, detailed = [], []
    field_total = 0
    for title, body in db_subs:
        name = strip_num(title).strip("`").strip()
        if any(k in name for k in ("清单", "关系", "约束", "说明")):
            if "清单" in name:
                for t in all_tables(body)[:1]:
                    if need_cols("表清单", t, ("表名",), problems):
                        declared = [cell(r, "表名") for r in t["rows"]]
            continue
        if not name:
            continue
        detailed.append(name)
        where = "表 %s" % name
        if naming_rx and not naming_rx.match(name):
            warnings.append("%s 表名「%s」不符合档案声明的 %s" % (where, name, naming_style))
        tables = all_tables(body)
        if not tables:
            problems.append("%s 没有字段表：实体与建表 SQL 无法生成" % where)
            continue
        t = tables[0]
        if not need_cols(where, t, ("字段", "类型"), problems):
            continue
        field_total += len(t["rows"])
        for r in t["rows"]:
            f = cell(r, "字段")
            if not f:
                problems.append("%s 有字段名为空的行" % where)
                continue
            if naming_rx and not naming_rx.match(f):
                warnings.append("%s 字段「%s」不符合档案声明的 %s" % (where, f, naming_style))

    for name in declared:
        if name and name not in detailed:
            warnings.append(DOWNSTREAM + "表清单声明了 %s，但没有字段表" % name)
    for name in detailed:
        if declared and name not in declared:
            warnings.append(DOWNSTREAM + "表 %s 有字段表，但没登记在表清单里" % name)

    # ---------------- 3. 锚点③：AC 表 ----------------
    ac_body = find_section(top, "验收标准")[1] or ""
    acs, ac_prio = [], []
    if ac_body:
        tables = all_tables(ac_body)
        if not tables:
            problems.append("「验收标准」下没有表格：test-plan 无法建 RTM")
        else:
            t = tables[0]
            if need_cols("验收标准", t, ("AC-ID", "验收标准"), problems):
                for r in t["rows"]:
                    aid = cell(r, "AC-ID")
                    where = aid or "(AC-ID 为空的行)"
                    if not AC_ID.match(aid):
                        problems.append("%s 编号不合法，应为 AC-001 形式——RTM 与对账靠它对应" % where)
                        continue
                    acs.append(aid)
                    ac_prio.append(cell(r, "优先级"))
                    if not cell(r, "验收标准"):
                        problems.append("%s 缺少验收标准" % where)
                        continue
                    refs = re.findall(r"E-\d{2,}", cell(r, "涉及接口"))
                    for e in refs:
                        if e not in endpoints:
                            problems.append("%s 涉及接口 %s 不在端点清单里——引用断链" % (where, e))
                    kind = cell(r, "验证方式")
                    if kind == "接口断言" and not refs:
                        warnings.append(DOWNSTREAM + "%s 验证方式是接口断言，但没填涉及接口" % where)

                dup = {x for x in acs if acs.count(x) > 1}
                if dup:
                    problems.append("AC 编号重复：%s" % "、".join(sorted(dup)))

    # ---------------- 4. 覆盖（只提示） ----------------
    if endpoints and acs:
        cited = set(re.findall(r"E-\d{2,}", ac_body))
        for eid in endpoints:
            if eid not in cited:
                warnings.append(DOWNSTREAM + "%s 没有被任何 AC 引用——没有验收口径的接口，谁也不知道做对没有" % eid)

    downstream_hints = [w[len(DOWNSTREAM):] for w in warnings if w.startswith(DOWNSTREAM)]
    naming_hints = [w for w in warnings if not w.startswith(DOWNSTREAM)]

    # ---------------- 5. 首屏（先读这一段） ----------------
    # 这一块是验收人与评审唯一必读的部分，写的是「要验什么、要拍哪几处」。
    # 数字从正文算，不靠人抄：抄一遍就会有两份，改了一处另一处不跟着变。
    rel_body = find_section(top, "与宪法的关系")[1] or ""
    dev_body = ""
    for title, body in split_sections(rel_body, 3):
        if "偏差" in title:
            dev_body = body
            break
    stats = {
        "endpoints": len(endpoints), "tables": len(detailed), "fields": field_total,
        "acs": len(acs), "p0": sum(1 for p in ac_prio if p.upper() == "P0"),
        "deviations": row_count(dev_body), "pending": pending_count(top),
    }
    block = front_block(text, stats, len(problems))
    front_hints, front_status = [], ""
    has_marks = FRONT_BEGIN in text and FRONT_END in text
    if not has_marks:
        front_hints.append("缺「先读这一段」首屏（模板见 templates/spec-template.md）："
                           "现在读者要翻到 §5 才知道验什么、翻到 §1.2/§6 才知道要拍哪几处；"
                           "按模板补该节后跑 --write-front 生成")
    elif args.write_front:
        new_text = replace_front(text, block)
        if new_text is None:
            front_hints.append("首屏标记不完整（缺 start 或 end），未写回")
        else:
            with io.open(str(path), "w", encoding="utf-8", newline="") as f:
                f.write(new_text)
            front_status = ("首屏已按正文更新：%d 个接口 / %d 张表 / %d 条 AC / "
                            "%d 处偏离 / %d 条未决"
                            % (stats["endpoints"], stats["tables"], stats["acs"],
                               stats["deviations"], stats["pending"]))
    else:
        now = current_front(text).replace("\r\n", "\n").strip()
        if not now:
            front_hints.append("「先读这一段」是空的，跑 --write-front 生成首屏")
        elif now != block.split(FRONT_BEGIN, 1)[1].split(FRONT_END, 1)[0].strip():
            front_hints.append("首屏写的数量与正文对不上（正文：%d 个接口 / %d 张表 / "
                               "%d 条 AC / %d 处偏离 / %d 条未决），跑 --write-front 刷新"
                               % (stats["endpoints"], stats["tables"], stats["acs"],
                                  stats["deviations"], stats["pending"]))

    payload = {
        "spec": str(path),
        "endpoints": len(endpoints),
        "tables": len(detailed),
        "acs": len(acs),
        "errorCodes": sorted(error_codes - {""}),
        "blocking": problems,
        "hints": downstream_hints + front_hints + naming_hints,
        "hintsDownstream": downstream_hints,
        "hintsFront": front_hints,
        "hintsNaming": naming_hints,
        "front": stats,
    }
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    # 打印分两段：先给要拍板的人看「发生了什么、可以怎么选」，技术原文压到最后。
    # 只改措辞不改判据——阻断条数与退出码与 payload 完全一致。
    lines = ["spec 检查：%d 个接口 / %d 张表 / %d 条 AC" % (len(endpoints), len(detailed), len(acs))]
    if front_status:
        lines.append(front_status)
    hint_total = len(warnings) + len(front_hints)
    if problems:
        lines.append("结论：有 %d 处必须先改，改完才能进下一步%s。"
                     % (len(problems),
                        "（另有 %d 条提示，不影响开工）" % hint_total if hint_total else ""))
        lines.append("")
        lines.append("── 必须先改（%d 处）%s" % (len(problems), "─" * 30))
        for n, p in enumerate(problems, 1):
            adv = explain(p)
            if not adv:
                lines.append("%d. %s" % (n, p))
                continue
            title, why, choice = adv
            lines.append("%d. %s" % (n, title))
            lines.append("   为什么不行：%s" % why)
            lines.append("   你可以怎么选：%s" % choice)
            lines.append("   技术细节：%s" % p)
        lines.append("")
        lines.append("改完重跑本命令；全部消掉才可以交给 aac-test-plan。")
    else:
        lines.append("结论：三处关键内容都在，可以交给 aac-test-plan。")
    if hint_total:
        lines.append("")
        lines.append("── 提示（%d 条，不阻断，可以先往下走）%s" % (hint_total, "─" * 20))
        lines += ["  · [首屏] " + w for w in front_hints]
        lines += ["  · [下游] " + w for w in downstream_hints]
        lines += ["  · [命名] " + w for w in naming_hints]
    print("\n".join(lines))

    # Windows 下管道输出中文会被按本地码页重解码成乱码，需要落盘时用 --out。
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
    raise SystemExit(1 if problems else 0)


if __name__ == "__main__":
    main()
