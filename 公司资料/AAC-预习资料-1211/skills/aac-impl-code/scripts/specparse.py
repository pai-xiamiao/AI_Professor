#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 spec.md 解析成渲染落地清单所需的结构：接口、库表字段、错误码、类清单。

只认 templates/spec-template.md 的结构。结构不对时返回 warnings 而不是猜，调用方据此
拒绝执行——少一行待勾项会被发现，多一份建立在误读上的清单不会。

本模块只做 Markdown 结构解析，不解释 Java 语义：类型、约束、包路径都原样带出，
由人按工程实际解读。
"""

import re
from pathlib import Path


# ---------------------------------------------------------------- 文本切分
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


def first_table(body):
    tables = all_tables(body)
    return tables[0] if tables else None


def clean_cell(s):
    return (s or "").strip().strip("`").strip()


def strip_num(title):
    return re.sub(r"^\d+(\.\d+)*\.?\s*", "", title).strip()


def _col(header, *keywords):
    """按关键词取列名，取不到返回 None。"""
    for h in header or []:
        if any(k in h for k in keywords):
            return h
    return None


# ---------------------------------------------------------------- 主体解析
def _endpoint_detail(title, body):
    label = strip_num(title)
    m = re.search(r"E-\d{2,}", label)
    purpose = label.replace(m.group(0), "").strip(" -—·") if m else label

    call = re.search(r"`([A-Z]+)\s+(/[^`]*?)`", body)
    method = call.group(1) if call else ""
    path = call.group(2).strip() if call else ""

    errors = []
    for t in all_tables(body):
        hdr = t["header"] or []
        code_col = _col(hdr, "reasonCode")
        if not code_col:
            continue
        http_col = next((h for h in hdr if h.strip().upper() == "HTTP"), None)
        cond_col = _col(hdr, "触发")
        for r in t["rows"]:
            errors.append({
                "http": clean_cell(r.get(http_col)) if http_col else "",
                "code": clean_cell(r.get(code_col)),
                "cond": clean_cell(r.get(cond_col)) if cond_col else "",
            })
    return {"purpose": purpose, "method": method, "path": path, "errors": errors}


def _read_tables(db_body, warnings):
    """§3 库表设计 → [{name, purpose, fields, indexes}]。"""
    subs = split_sections(db_body, 3)

    purposes = {}
    for sub_title, sub_body in subs:
        if "清单" not in strip_num(sub_title):
            continue
        ft = first_table(sub_body)
        if not ft:
            continue
        name_col, use_col = _col(ft["header"], "表名"), _col(ft["header"], "用途")
        if name_col and use_col:
            for r in ft["rows"]:
                purposes[clean_cell(r.get(name_col))] = clean_cell(r.get(use_col))

    tables = []
    for sub_title, sub_body in subs:
        name = strip_num(sub_title).strip("`").strip()
        if not name or any(k in name for k in ("清单", "关系", "约束", "说明")):
            continue
        ft = first_table(sub_body)
        if not ft:
            warnings.append("表 %s 没有字段表" % name)
            continue
        hdr = ft["header"] or []
        name_col, type_col = _col(hdr, "字段"), _col(hdr, "类型")
        null_col, def_col = _col(hdr, "空"), _col(hdr, "默认")
        fields = []
        for r in ft["rows"]:
            fname = clean_cell(r.get(name_col)) if name_col else ""
            if not fname:
                continue
            fields.append({
                "name": fname,
                "type": clean_cell(r.get(type_col)) if type_col else "",
                "nullable": clean_cell(r.get(null_col)) != "否" if null_col else False,
                "default": clean_cell(r.get(def_col)) if def_col else "",
            })

        indexes = []
        for t2 in all_tables(sub_body):
            hdr2 = t2["header"] or []
            iname_col, expr_col = _col(hdr2, "索引"), _col(hdr2, "字段")
            if not iname_col or not expr_col:
                continue
            for r in t2["rows"]:
                iname = clean_cell(r.get(iname_col))
                if not iname:
                    continue
                indexes.append({"name": iname, "expr": clean_cell(r.get(expr_col))})

        tables.append({"name": name, "purpose": purposes.get(name, ""),
                       "fields": fields, "indexes": indexes})
    return tables


def _read_classes(code_body):
    """§4 类清单 → [{name, package, duty}]。"""
    classes = []
    for sub_title, sub_body in split_sections(code_body, 3):
        if "类清单" not in sub_title:
            continue
        ft = first_table(sub_body)
        if not ft:
            continue
        hdr = ft["header"] or []
        name_col = next((h for h in hdr if h.strip() == "类"), None)
        pkg_col, duty_col = _col(hdr, "包"), _col(hdr, "职责")
        for r in ft["rows"]:
            cname = clean_cell(r.get(name_col)) if name_col else ""
            if not cname or "/" in cname:
                continue
            classes.append({
                "name": cname,
                "package": clean_cell(r.get(pkg_col)) if pkg_col else "",
                "duty": clean_cell(r.get(duty_col)) if duty_col else "",
            })
    return classes


def _flow_codes(code_body):
    """§4 流程小节里出现的错误码，返回 [(端点编号, 错误码)]。

    §2 错误表之外，异常分支常在这里直接写码（如「唯一标题 → 409 `TITLE_DUPLICATED`」）。
    漏掉这些，清单就少一行待勾项，人也就不会去实现它。

    码的形状：全大写下划线。前缀可以只有两个字母（`KB_NAME_DUPLICATED`），
    所以下限是 [A-Z][A-Z0-9]{1,}——写成 {2,} 会从第三个字母开始匹配，
    把 KB_NAME_DUPLICATED 截成 NAME_DUPLICATED，清单里就多出一条不存在的错码。
    """
    out = []
    for sub_title, sub_body in split_sections(code_body, 3):
        m = re.search(r"E-\d{2,}", sub_title)
        if "流程" not in sub_title or not m:
            continue
        for c in re.findall(r"(?<![A-Za-z0-9_])([A-Z][A-Z0-9]{1,}(?:_[A-Z0-9]+)+)", sub_body):
            out.append((m.group(0), c))
    return out


def parse_spec(path):
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    top = split_sections(text, 2)
    warnings = []

    title = ""
    for line in text.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    module = re.sub(r"\s*(设计|spec|Spec)\s*$", "", title).strip() or "module"

    # ---- 接口
    endpoints = []
    api_body = find_section(top, "接口设计")[1] or ""
    for sub_title, sub_body in split_sections(api_body, 3):
        if "清单" in sub_title or "约定" in sub_title:
            continue
        m = re.search(r"E-\d{2,}", sub_title)
        if not m:
            continue
        d = _endpoint_detail(sub_title, sub_body)
        d["id"] = m.group(0)
        if not d["method"] or not d["path"]:
            warnings.append("%s 缺方法或路径，清单里只剩编号" % d["id"])
        endpoints.append(d)

    # ---- 库表与类
    db_body = find_section(top, "库表设计")[1] or ""
    tables = _read_tables(db_body, warnings)
    code_body = find_section(top, "类与流程")[1] or ""
    classes = _read_classes(code_body)

    # ---- 错误码：§2 错误表在前，§4 异常分支补充在后
    codes, seen = [], set()
    for ep in endpoints:
        for e in ep["errors"]:
            if e["code"] and e["code"] not in seen:
                seen.add(e["code"])
                codes.append({"code": e["code"], "http": e["http"],
                              "cond": e["cond"], "endpoint": ep["id"]})
    for ep_id, c in _flow_codes(code_body):
        if c not in seen:
            seen.add(c)
            codes.append({"code": c, "http": "", "cond": "§4 异常分支", "endpoint": ep_id})

    if not endpoints:
        warnings.append("没有解析到任何接口，spec 的「接口设计」结构不符合模板")
    return {
        "module": module, "endpoints": endpoints, "tables": tables,
        "classes": classes, "reasonCodes": codes, "warnings": warnings,
    }
