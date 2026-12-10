#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从 spec 渲染落地清单：把 spec 里「该有的东西」列成勾选表。

只读 spec，不读代码，因此与语言、框架、目录结构都无关。本脚本不判断代码写成什么样，
只保证「该勾的项一条不少」——spec 有 5 个端点，清单就是 5 行；勾了 4 行，空的那行看得见。

清单由人勾。行为对不对由 test.md 的用例判，不由本清单判。

用法:
    python impl_checklist.py --spec .aac/{change_id}/spec.md
    python impl_checklist.py --spec .aac/{change_id}/spec.md \
        --out .aac/{change_id}/qa/impl-checklist.md

退出码: 0 已生成；2 输入不足（spec 不存在或无接口定义）。
"""

import argparse
import re
import sys
from pathlib import Path

import specparse as sp

DASH = "—"
# 正文里反引号包住的全大写串也收进来。前缀可能只有两个字母（`KB_NAME_DUPLICATED`），
# 下限取 {1,}：{2,} 会从第三个字母起匹配，把 KB_NAME_DUPLICATED 截成 NAME_DUPLICATED，
# 清单里就多出一条现实中不存在的错码。
CODE_RE = re.compile(r"`([A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+)`")


def cell(value, dash=DASH):
    s = (value or "").strip()
    return s if s else dash


def box(checked, key):
    return "[x]" if checked.get((key or "").strip("`")) else "[ ]"


def checked_state(old_text):
    """从旧文件里取已勾选项。

    重新渲染是为了「spec 加了东西，清单跟着长」，不是为了把人的进度清零。
    键取每行第二列（编号 / 字段名 / reasonCode / 类名），这几类在同一份清单里
    不会重名，够用；新增的项自然还是空框。
    """
    out = {}
    for ln in old_text.splitlines():
        s = ln.strip()
        if not s.startswith("|") or "[x]" not in s:
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) >= 3:
            out[cells[1].strip("`")] = True
    return out


def extra_codes(spec, spec_path):
    """正文里反引号包住的全大写串也收进来。

    `specparse` 只从 §2 错误表与 §4 异常分支取错误码，而 §3.3 的关系约束表常在这里
    声明一个错误码（如「唯一标题 … 返回 409 `TITLE_DUPLICATED`」）。漏掉它，清单就少了
    一行待勾项，人也就不会去实现它。
    """
    have = {c["code"] for c in spec["reasonCodes"]}
    try:
        text = Path(spec_path).read_text(encoding="utf-8-sig")
    except OSError:
        return []
    out = []
    for code in CODE_RE.findall(text):
        if code in have:
            continue
        have.add(code)
        out.append({"code": code, "http": "", "endpoint": "",
                    "cond": "spec 正文声明，未进 §2 错误表"})
    return out


def render(spec, checked=None):
    checked = checked or {}
    eps = spec["endpoints"]
    tables = spec["tables"]
    codes = spec["reasonCodes"]
    classes = spec["classes"]
    field_total = sum(len(t["fields"]) for t in tables)

    out = []
    out.append("# 落地清单：%s" % (cell(spec["module"], "未命名模块")))
    out.append("")
    out.append("> **先读这一段**")
    out.append(">")
    out.append("> 这份清单只回答一件事：**spec 里写的东西都落地了没有**。行为对不对，"
               "由 `test.md` 的用例判，不由这里判。")
    out.append(">")
    out.append("> 用法：逐行勾「已实现」，每节末尾把勾选数填进小计——数字对不上就是有漏，"
               "别带着漏项往下走。")
    out.append(">")
    out.append("> 勾不上怎么办：不要空着交付。要么回 spec 删掉这一项，要么补进代码；"
               "拿不准时先补代码，回头在交接说明里写清为什么。")
    out.append(">")
    out.append("> 本次与 spec 不一致的地方写在文末「交接说明」。评审和下一阶段先读那一节，"
               "不然会按 spec 的样子去读代码，误判成写错了。")
    out.append(">")
    out.append("> 本文件由 `impl_checklist.py` 从 spec 渲染：重新渲染会保留已勾选项与文末"
               "「交接说明」，spec 新增的项自动多出一行空框。")
    out.append("")
    out.append("| 项 | 数量 |")
    out.append("|---|---|")
    out.append("| 接口 | %d |" % len(eps))
    out.append("| 库表 | %d |" % len(tables))
    out.append("| 字段 | %d |" % field_total)
    out.append("| 错误码 | %d |" % len(codes))
    if classes:
        out.append("| 类 | %d |" % len(classes))
    out.append("")

    # ---- 接口
    out.append("## 一、接口（%d 个）" % len(eps))
    out.append("")
    out.append("| # | 编号 | 方法与路径 | 用途 | 已实现 |")
    out.append("|---|---|---|---|---|")
    for i, ep in enumerate(eps, 1):
        call = "%s %s" % (cell(ep.get("method"), ""), cell(ep.get("path"), ""))
        out.append("| %d | %s | `%s` | %s | %s |"
                   % (i, cell(ep.get("id")), call.strip() or "未解析到",
                      cell(ep.get("purpose")), box(checked, ep.get("id"))))
    out.append("| 小计 | | | | __ / %d |" % len(eps))
    out.append("")

    # ---- 库表与字段
    out.append("## 二、库表字段（%d 张表 / %d 个字段）" % (len(tables), field_total))
    out.append("")
    if not tables:
        out.append("spec 没有库表设计。若本次不涉及建表，此处留空；涉及则回 spec 补 §3。")
        out.append("")
    for t in tables:
        out.append("### `%s`%s" % (t["name"], ("　" + cell(t.get("purpose"), ""))
                                  if t.get("purpose") else ""))
        out.append("")
        out.append("| # | 字段 | 类型 | 约束 | 已建 |")
        out.append("|---|---|---|---|---|")
        for i, f in enumerate(t["fields"], 1):
            cons = []
            cons.append("非空" if not f.get("nullable") else "可空")
            if f.get("default") and f["default"] not in ("-", DASH):
                cons.append("默认 " + f["default"])
            out.append("| %d | `%s` | %s | %s | %s |"
                       % (i, f["name"], cell(f.get("type")), "，".join(cons),
                          box(checked, f["name"])))
        out.append("| 小计 | | | | __ / %d |" % len(t["fields"]))
        out.append("")
        if t.get("indexes"):
            out.append("索引：" + "、".join(
                "`%s` %s" % (x["name"], cell(x.get("expr"), "")) for x in t["indexes"]))
            out.append("")

    # ---- 错误码
    out.append("## 三、错误码（%d 个）" % len(codes))
    out.append("")
    if not codes:
        out.append("spec 没有声明错误码。若本次不涉及失败分支，此处留空。")
        out.append("")
    else:
        out.append("| # | reasonCode | HTTP | 端点 | 触发条件 | 已定义 |")
        out.append("|---|---|---|---|---|---|")
        for i, c in enumerate(codes, 1):
            out.append("| %d | `%s` | %s | %s | %s | %s |"
                       % (i, c["code"], cell(c.get("http")), cell(c.get("endpoint")),
                          cell(c.get("cond")), box(checked, c["code"])))
        out.append("| 小计 | | | | | __ / %d |" % len(codes))
        out.append("")

    # ---- 类清单（spec 写了才有）
    if classes:
        out.append("## 四、类清单（%d 个）" % len(classes))
        out.append("")
        out.append("| # | 类 | 所在包 | 职责 | 已建 |")
        out.append("|---|---|---|---|---|")
        for i, c in enumerate(classes, 1):
            out.append("| %d | `%s` | `%s` | %s | %s |"
                       % (i, c["name"], cell(c.get("package")), cell(c.get("duty")),
                          box(checked, c["name"])))
        out.append("| 小计 | | | | __ / %d |" % len(classes))
        out.append("")

    if spec.get("warnings"):
        out.append("## spec 里解析不到的部分")
        out.append("")
        out.extend("- " + w for w in spec["warnings"])
        out.append("")

    return "\n".join(out)


# 「交接前」以下是人写的地方（勾选状态 + 偏离说明），重新渲染时整体保留原文，
# 不被模板重置——否则每跑一次脚本，人勾过的项和写下的偏离说明都会消失。
DEFAULT_TAIL = """## 交接前

- [ ] 各节都勾满，每节勾选数等于小计
- [ ] 勾不上的项，要么回 spec 删掉，要么补进代码——不留空着交付
- [ ] 偏离 spec 的地方已写进交接说明；预期不跟着代码改
- [ ] `test.md` 的 P0 用例都跑过，结果随交接一起交出去
"""


def main():
    ap = argparse.ArgumentParser(description="从 spec 渲染落地清单（只读 spec，语言无关）")
    ap.add_argument("--spec", required=True, help="spec.md 路径")
    ap.add_argument("--out", default="", help="输出路径；缺省打印到 stdout")
    args = ap.parse_args()

    if not Path(args.spec).exists():
        sys.stderr.write("spec 不存在：%s\n" % args.spec)
        return 2

    spec = sp.parse_spec(args.spec)
    if not spec["endpoints"]:
        sys.stderr.write("spec 里没有接口定义，先按 spec 模板补 §2 再生成清单。\n")
        return 2
    spec["reasonCodes"] = spec["reasonCodes"] + extra_codes(spec, args.spec)

    target = Path(args.out) if args.out else None
    old = ""
    if target and target.exists():
        try:
            old = target.read_text(encoding="utf-8-sig")
        except OSError:
            old = ""

    text = render(spec, checked_state(old))
    tail = ("## 交接前" + old.split("## 交接前", 1)[1]) if "## 交接前" in old else DEFAULT_TAIL
    text = text.rstrip("\n") + "\n\n" + tail.strip("\n") + "\n"

    if target:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        kept = sum(1 for v in checked_state(old).values() if v)
        print("落地清单：%s（%d 个接口 / %d 张表 / %d 个字段 / %d 个错误码）%s"
              % (args.out, len(spec["endpoints"]), len(spec["tables"]),
                 sum(len(t["fields"]) for t in spec["tables"]), len(spec["reasonCodes"]),
                 "，沿用已勾 %d 项与文末交接说明" % kept if old else ""))
    else:
        print(text)
    return 0

if __name__ == "__main__":
    sys.exit(main())
