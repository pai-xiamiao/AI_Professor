#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""宪法条款抽取器。

把任意 `constitution.md` 拆成可机器处理的条款清单，为「宪法 → 评审档案」提供
确定性的前半程。它只做抽取，不做判定：级别、章节、原文、稳定指纹是事实，
"这条能不能用工具判" 是模型要回答的问题，见 references/constitution-mapping.md。

用法：
    python extract_clauses.py --constitution <constitution.md> --out <clauses.json>
    python extract_clauses.py --constitution <c.md> --check <constitution-map.json>

退出码：0=成功  2=输入缺失  3=未识别到任何条款
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# 条款标记：方括号式 `[MUST]`、加粗式 `**MUST**`、裸前缀式 `MUST: `
LEVEL_RE = re.compile(
    r"^(?:[-*+]\s*|\d+[.、)]\s*)?"          # 列表符号
    r"(?:\[(?P<br>MUST_NOT|MUST|SHOULD|MAY|MUST NOT)\]|\*\*(?P<bd>MUST_NOT|MUST NOT|MUST|SHOULD|MAY)\*\*)"
    r"\s*[::]?\s*"
)
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
# 显式编号：C-001 / R12 / §3.1 / MUST-07 / 3.2.1
EXPLICIT_ID_RE = re.compile(
    r"^(?P<id>(?:[A-Z][A-Z0-9]{0,5}-\d{1,4})|(?:§\s*\d+(?:\.\d+)*)|(?:\d+(?:\.\d+){1,3}))[\s::、.）)]+"
)
FENCE_RE = re.compile(r"^\s*(```|~~~)")


def normalize_level(raw):
    return raw.replace(" ", "_").upper()


def clean_text(text):
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"\*\*([^*]*)\*\*", r"\1", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def max_seq(used, prefix):
    """已用编号里的最大序号。补号从它之后起算，不回头填低号。"""
    best = 0
    for i in used:
        m = re.fullmatch(rf"{re.escape(prefix)}-(\d+)", i or "")
        if m:
            best = max(best, int(m.group(1)))
    return best


def next_free(used, prefix, seq):
    """从 seq 往后找第一个没被占用的号。空号不复用，删掉的条款把号带走。"""
    seq += 1
    while f"{prefix}-{seq:03d}" in used:
        seq += 1
    return seq


def scan_explicit_ids(lines):
    """原文里本来就写着的编号（不含按行序补出来的）。"""
    ids, in_fence = [], False
    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        body = line.strip()
        if not body or body.startswith(("|", ">")):
            continue
        m = LEVEL_RE.match(body)
        if not m:
            continue
        text = clean_text(body[m.end():])
        if len(text) < 4:
            continue
        e = EXPLICIT_ID_RE.match(text)
        if e:
            ids.append(e.group("id").strip())
    return ids


def extract(path, id_prefix="C"):
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    section, subsection = "", ""
    clauses, in_fence = [], False

    for lineno, line in enumerate(lines, 1):
        if FENCE_RE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        hm = HEADING_RE.match(line)
        if hm:
            depth, title = len(hm.group(1)), clean_text(hm.group(2))
            if depth <= 2:
                section, subsection = title, ""
            else:
                subsection = title
            continue

        body = line.strip()
        if not body or body.startswith("|") or body.startswith(">"):
            continue

        m = LEVEL_RE.match(body)
        if not m:
            continue
        level = normalize_level(m.group("br") or m.group("bd"))
        text = clean_text(body[m.end():])
        if len(text) < 4:
            continue

        explicit = EXPLICIT_ID_RE.match(text)
        cid = None
        if explicit:
            candidate = explicit.group("id").replace("§", "§").strip()
            # 形如 "3.2" 的编号只在前缀不冲突时采用
            cid = candidate
            text = clean_text(text[explicit.end():])

        clauses.append({
            "id": cid,
            "level": level,
            "section": section,
            "subsection": subsection,
            "title": text if len(text) <= 160 else text[:157] + "...",
            "text": text,
            "fingerprint": fingerprint(text),
            "line": lineno,
        })

    # 补号取「下一个空号」，不从 1 重排。从 1 起算会链式顶掉后面所有条款：
    # 新条款占 C-001，原 C-001 撞号退到 C-002，原 C-002 再退到 C-003……一条没写
    # 编号的新条款能让全篇编号后移，历史引用集体指向错内容，而 --check 只会说
    # 「内容变更 N 条」，分不清是内容真改了还是编号被顶掉了。
    used = {c["id"] for c in clauses if c["id"]}
    seq = max_seq(used, id_prefix)

    for c in clauses:
        if not c["id"]:
            seq = next_free(used, id_prefix, seq)
            c["id"] = f"{id_prefix}-{seq:03d}"
            used.add(c["id"])

    # 显式编号可能重复（复制粘贴改内容忘改号），后来者同样取下一个空号
    seen = set()
    for c in clauses:
        if c["id"] in seen:
            seq = next_free(used, id_prefix, seq)
            c["id"] = f"{id_prefix}-{seq:03d}"
            used.add(c["id"])
        seen.add(c["id"])
    return clauses


def summarize(clauses, path):
    by_level, by_section = {}, {}
    for c in clauses:
        by_level[c["level"]] = by_level.get(c["level"], 0) + 1
        key = c["section"] or "未分章"
        by_section.setdefault(key, []).append(c)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "constitution": {
            "file": path.name,
            "path": str(path),
            "sha256": digest,
            "lines": len(path.read_text(encoding="utf-8-sig").splitlines()),
        },
        "total": len(clauses),
        "byLevel": by_level,
        "bySection": {k: len(v) for k, v in by_section.items()},
        "clauses": clauses,
    }


def render_md(data):
    L = ["# 宪法条款抽取", ""]
    info = data["constitution"]
    L.append(f"**文件**：`{info['file']}`　**行数**：{info['lines']}　"
             f"**条款**：{data['total']}")
    L.append(f"**sha256**：`{info['sha256']}`")
    L.append("")
    L.append("级别分布：" + " / ".join(f"{k} {v}" for k, v in sorted(data["byLevel"].items())))
    L.append("")
    L.append("| 编号 | 级别 | 章节 | 条款 | 行 |")
    L.append("|---|---|---|---|---|")
    for c in data["clauses"]:
        sec = c["section"] + (f" / {c['subsection']}" if c["subsection"] else "")
        title = c["title"].replace("|", "\\|")
        L.append(f"| {c['id']} | {c['level']} | {sec} | {title} | {c['line']} |")
    L.append("")
    return "\n".join(L)


def write_ids(path, id_prefix="C", profile=""):
    """把编号写回原文，让编号从「位置」变成「身份」。

    两种场景都走这一条命令：
      首次固化  —— 全篇没有编号，按行序写 C-001 起；
      事后补号  —— 已固化，只在中间新插了几条还没写号，补成下一个空号，
                   已有编号一条都不动（所以插条款时可以先写正文、回头再补号）。

    幂等：已经带编号的条款不动，重复执行输出"无需改动"。
    写回前校验编号序列、指纹、行数三项，任一不符即中止——说明这份宪法里有代码块、
    表格或非条款行被认成了条款，写回去会把编号错位，此时中止比写坏好。
    """
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    before = extract(path, id_prefix)

    # 补号基准是「原文里已经写着的编号」，与 extract 的取号规则一致：
    # 从最大号之后取空号，不回填、不重排。若从 0 起算，插在中间的新条款会拿
    # C-001 顶掉原 C-001，整篇后移一位。
    used = set(scan_explicit_ids(lines))
    seq = max_seq(used, id_prefix)

    out, touched, assigned, in_fence = [], [], [], False
    for line in lines:
        if FENCE_RE.match(line):
            in_fence = not in_fence
            out.append(line)
            continue
        body = line.strip()
        m = None
        if not in_fence and body and not body.startswith(("|", ">")):
            m = LEVEL_RE.match(body)
        if m and not EXPLICIT_ID_RE.match(clean_text(body[m.end():])):
            seq = next_free(used, id_prefix, seq)
            cid = f"{id_prefix}-{seq:03d}"
            used.add(cid)
            indent = line[:len(line) - len(line.lstrip())]
            marker = body[:m.end()].rstrip()
            rest = body[m.end():].strip()
            new = f"{indent}{marker}  {cid} {rest}"
            touched.append((line, new))
            assigned.append(cid)
            out.append(new)
        else:
            out.append(line)

    if not touched:
        print(f"条款 {len(before)} 条均已带编号，无需改动")
        if profile:
            print("若有条款正文被改过，这不属于「只补编号」：先跑 --check 看是否报内容变更，"
                  "需要重判时不要只同步哈希。")
        return 0
    tmp = path.with_suffix(path.suffix + ".new")
    tmp.write_text("\n".join(out) + "\n", encoding="utf-8")
    after = extract(tmp, id_prefix)
    ok = ([c["id"] for c in before] == [c["id"] for c in after]
          and [c["fingerprint"] for c in before] == [c["fingerprint"] for c in after]
          and len(out) == len(lines))
    if not ok:
        tmp.unlink()
        print("回写会改变条款编号或指纹，已中止：先检查这份宪法里有没有代码块、表格或"
              "非条款行被识别成条款", file=sys.stderr)
        return 2
    tmp.replace(path)
    shown = ", ".join(assigned[:6]) + (f" 等 {len(assigned)} 条" if len(assigned) > 6 else "")
    print(f"已补 {len(touched)} 条编号：{shown}；编号与指纹未变")
    if profile:
        sync_hash(profile, hashlib.sha256(path.read_bytes()).hexdigest())
    else:
        print("下一步：更新档案的 constitution.sha256，不要重判"
              "（加 --profile <constitution-map.json> 可自动同步）")
    return 0


def sync_hash(profile_path, digest):
    """只改档案里的 constitution.sha256，其余字节一律不动。

    用文本替换而不是 json 重新序列化：重写整份档案会重排缩进、弄丢人工排定的
    键顺序，diff 里看不出到底改了什么，评审时还得重读全文。
    """
    p = Path(profile_path)
    raw = p.read_bytes()
    bom = raw.startswith(b"\xef\xbb\xbf")
    text = raw.decode("utf-8-sig")
    new, n = re.subn(r'("sha256"\s*:\s*")[0-9a-fA-F]{64}(")',
                     lambda m: m.group(1) + digest + m.group(2), text, count=1)
    if not n:
        print(f"档案里没有 sha256 字段，未同步：{profile_path}", file=sys.stderr)
        return False
    p.write_bytes((b"\xef\xbb\xbf" if bom else b"") + new.encode("utf-8"))
    print(f"已同步档案 sha256 → {digest[:12]}")
    return True


def check(profile_path, clauses, digest=""):
    """比对档案与宪法：条款增删改走重判，仅文件字节变化只改哈希。

    两个问题必须分开，因为动作不同：条款内容变了要重判判定方式与绑定；
    条款没变、只是文件被改过（补显式编号、调整排版、改错别字）时，重判纯属白做，
    但档案的 sha256 仍须更新——否则 collect.py 会判 BLOCKED，而这里报"一致"，
    两条命令互相打脸。
    """
    profile = json.loads(Path(profile_path).read_text(encoding="utf-8-sig"))
    old = {c["id"]: c for c in profile.get("clauses", [])}
    new = {c["id"]: c for c in clauses}
    added = [i for i in new if i not in old]
    removed = [i for i in old if i not in new]
    changed = [i for i in new if i in old
               and old[i].get("fingerprint") and old[i]["fingerprint"] != new[i]["fingerprint"]]
    print(f"档案条款 {len(old)} / 宪法条款 {len(new)}")
    for tag, ids in (("新增", added), ("删除", removed), ("内容变更", changed)):
        if ids:
            print(f"{tag} {len(ids)}：{', '.join(ids[:12])}{' ...' if len(ids) > 12 else ''}")
    if added or removed or changed:
        # 新增一条、同时过半条款被报为「内容变更」，通常不是内容真改，而是新条款
        # 没写显式编号、编号被顶掉后整体后移一位。两种成因的动作完全不同：
        # 一种要重判判定方式，一种只需给新条款补个编号。
        if len(added) == 1 and len(changed) >= max(3, len(new) // 2):
            print("注意：新增 1 条、过半条款被报为内容变更，极可能是新条款没写显式编号，"
                  "编号被顶掉后整体后移一位。先给新条款补编号再重跑，"
                  "不要按「内容变更」去重判。")
        print("须重新生成映射：新增与变更条款的判定方式、关注点在档案里缺失或过期")
        return 1
    old_hash = (profile.get("constitution") or {}).get("sha256") or ""
    if digest and old_hash and old_hash != digest:
        print("条款未变，但宪法文件已改变："
              f"sha256 档案 {old_hash[:8]} ≠ 当前 {digest[:8]}")
        print("只更新档案的 constitution.sha256，不要重判；不改哈希，审查会判 BLOCKED")
        return 1
    print("档案与宪法一致")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--constitution", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--md", default="")
    ap.add_argument("--id-prefix", default="C")
    ap.add_argument("--check", default="", help="与已有 constitution-map.json 比对漂移")
    ap.add_argument("--write-ids", action="store_true",
                    help="把按行序生成的编号写回宪法原文（幂等，写前校验编号与指纹不变）")
    ap.add_argument("--profile", default="",
                    help="配合 --write-ids：补号后同步该档案的 constitution.sha256")
    args = ap.parse_args()

    path = Path(args.constitution)
    if not path.exists():
        print(f"宪法不存在：{path}", file=sys.stderr)
        return 2

    clauses = extract(path, args.id_prefix)
    if not clauses:
        print("未识别到条款。本工具要求条款以 `[MUST]` / `[MUST_NOT]` / `[SHOULD]` / `[MAY]` "
              "或加粗形式开头。若宪法用其它标记，先在档案里手工登记，或改写规范的标记形式。",
              file=sys.stderr)
        return 3

    if args.write_ids:
        return write_ids(path, args.id_prefix, args.profile)

    if args.check:
        return check(args.check, clauses,
                     hashlib.sha256(path.read_bytes()).hexdigest())

    data = summarize(clauses, path)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.md:
        md = Path(args.md)
        md.parent.mkdir(parents=True, exist_ok=True)
        md.write_text(render_md(data), encoding="utf-8", newline="\r\n")

    dist = " / ".join(f"{k} {v}" for k, v in sorted(data["byLevel"].items()))
    print(f"条款 {data['total']}（{dist}）")
    if args.out:
        print(f"清单：{args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
