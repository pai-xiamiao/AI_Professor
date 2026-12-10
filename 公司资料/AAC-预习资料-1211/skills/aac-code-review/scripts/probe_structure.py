#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""结构事实探针。

只陈述工程长什么样：包、包间依赖边、按目录段分组后的域间边与环。
不判定合规、不打分、不推荐规则编号——规则清单的唯一来源是评审档案里
`archunit/auNN` 的登记，编号语义见 references/archunit-spec.md。

输出：
  .aac/engineering/structure-{stamp}.md    人读
  .aac/engineering/structure-{stamp}.json  机读

用法：
  python probe_structure.py --target <工程根> [--out-dir <目录>] [--stamp <串>]

不传 `--out-dir` 时落到 `<工程根>/.aac/engineering`。
"""

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

PKG_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
IMPORT_RE = re.compile(r"^\s*import\s+(?:static\s+)?([\w.]+)\s*;", re.M)
TYPE_RE = re.compile(r"\b(?:class|interface|enum|record)\s+([A-Z]\w*)")

# 源码根的候选，按优先级。都找不到时按工程根扫。
SOURCE_ROOTS = ("src/main/java", "src/main/kotlin", "src")
# 看前几段目录作为"域"轴的候选：第 0 / 1 / 2 段
MAX_DEPTH = 3
# 某一段取值超过这个数，说明它是"类名级"目录而不是域，不适合当轴
GROUP_LIMIT = 24


def source_root(root: Path) -> Path:
    for rel in SOURCE_ROOTS:
        p = root / rel
        if p.exists():
            return p
    return root


def source_files(base: Path):
    for p in base.rglob("*.java"):
        if any(part in ("target", "build", "out") for part in p.parts):
            continue
        yield p


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="ignore")


def common_prefix(packages):
    """按段求公共前缀，作为根包推断结果。"""
    if not packages:
        return ""
    parts = [p.split(".") for p in packages]
    out = []
    for i in range(min(len(p) for p in parts)):
        seg = {p[i] for p in parts}
        if len(seg) == 1:
            out.append(parts[0][i])
        else:
            break
    return ".".join(out)


def rel_segments(pkg: str, base: str):
    rel = pkg[len(base):].strip(".") if base and pkg.startswith(base) else pkg
    return [s for s in rel.split(".") if s]


def collect(base: Path):
    """按包聚合类名与 import。package-info.java 只记包的存续，不计类。"""
    classes = defaultdict(list)      # pkg -> [类型名]
    pkg_only = set()                 # 只有 package-info 的包
    imports = defaultdict(list)      # pkg -> [(import, 文件名)]
    no_pkg = []
    for path in source_files(base):
        text = read(path)
        m = PKG_RE.search(text)
        if not m:
            no_pkg.append(path.name)
            continue
        pkg = m.group(1)
        if path.name == "package-info.java":
            pkg_only.add(pkg)
            continue
        classes[pkg].extend(TYPE_RE.findall(text))
        for imp in IMPORT_RE.findall(text):
            imports[pkg].append((imp, path.name))
    return classes, pkg_only, imports, no_pkg


def package_edges(classes, pkg_only, imports):
    """只在工程内部的包之间连边。返回 (边计数, 样例, 指不到的 import 数)。"""
    known = set(classes) | set(pkg_only)
    edges, samples, outside = Counter(), defaultdict(list), 0
    for src_pkg, rows in imports.items():
        for imp, fname in rows:
            tgt = imp.rsplit(".", 1)[0]
            if tgt not in known or tgt == src_pkg:
                outside += 1
                continue
            edges[(src_pkg, tgt)] += 1
            if fname not in samples[(src_pkg, tgt)] and len(samples[(src_pkg, tgt)]) < 2:
                samples[(src_pkg, tgt)].append(fname)
    return edges, samples, outside


def group_key(pkg: str, base: str, depth: int) -> str:
    segs = rel_segments(pkg, base)
    if len(segs) <= depth:
        return ".".join(segs) or "<root>"
    return ".".join(segs[:depth + 1])


def cycle_paths(edges):
    """在分组图上找环，返回若干条路径（不穷举）。"""
    graph = defaultdict(set)
    for (a, b) in edges:
        if a != b and a != "<root>" and b != "<root>":
            graph[a].add(b)
    found, seen = [], set()

    def walk(node, path, stack):
        if len(found) >= 8:
            return
        for nxt in sorted(graph.get(node, ())):
            if nxt in stack:
                cyc = path[path.index(nxt):] + [nxt]
                key = tuple(sorted(set(cyc)))
                if key not in seen:
                    seen.add(key)
                    found.append(cyc)
                continue
            walk(nxt, path + [nxt], stack + [nxt])

    for node in sorted(graph):
        walk(node, [node], [node])
    return found


def group_stats(base, pkgs, edges, samples):
    """每一段各出一档：该段的取值分布、按它分组的域间边、域间环。

    哪一段对应宪法里的"域"由读者判断，这里不猜。
    """
    out = []
    depth_used = max((len(rel_segments(p, base)) for p in pkgs), default=0)
    for depth in range(min(MAX_DEPTH, depth_used)):
        values = Counter()
        for p in pkgs:
            values[group_key(p, base, depth)] += 1
        usable = 2 <= len(values) <= GROUP_LIMIT
        item = {"depth": depth, "usable": usable}
        if not usable:
            item["distinct"] = len(values)
            out.append(item)
            continue
        g_edges, g_samples = Counter(), defaultdict(list)
        for (a, b), cnt in edges.items():
            ka, kb = group_key(a, base, depth), group_key(b, base, depth)
            if ka == kb:
                continue
            g_edges[(ka, kb)] += cnt
            smp = samples[(a, b)]
            if smp and smp[0] not in g_samples[(ka, kb)]:
                g_samples[(ka, kb)].append(smp[0])
        item["values"] = dict(sorted(values.items()))
        item["cross"] = [{"from": a, "to": b, "count": c, "samples": g_samples[(a, b)]}
                         for (a, b), c in g_edges.most_common(12)]
        item["cycles"] = cycle_paths(g_edges.keys())
        out.append(item)
    return out


def scan(root: Path):
    base_dir = source_root(root)
    classes, pkg_only, imports, no_pkg = collect(base_dir)
    pkgs = sorted(set(classes) | pkg_only)
    base = common_prefix(pkgs)
    edges, samples, outside = package_edges(classes, pkg_only, imports)

    return {
        "base_package": base,
        "source_root": base_dir.relative_to(root).as_posix() if base_dir != root else ".",
        "class_count": sum(len(v) for v in classes.values()),
        "package_count": len(pkgs),
        "packages": [{"pkg": p,
                      "classes": len(classes.get(p, [])),
                      "samples": classes.get(p, [])[:3],
                      "package_info_only": p not in classes}
                     for p in pkgs],
        "edges": [{"from": a, "to": b, "count": c, "samples": samples[(a, b)]}
                  for (a, b), c in edges.most_common()],
        "groups": group_stats(base, pkgs, edges, samples),
        "notes": {
            "no_package_declaration": sorted(no_pkg),
            "imports_outside_project": outside,
        },
    }


def short(pkg: str, base: str) -> str:
    if base and pkg == base:
        return "<root>"
    if base and pkg.startswith(base + "."):
        return pkg[len(base) + 1:]
    return pkg


def render_md(facts, stamp):
    L = []
    L.append(f"# 结构事实探针 {stamp}\n")
    L.append(f"**根包**：`{facts['base_package'] or '未识别'}`　"
             f"**源根**：`{facts['source_root']}`　"
             f"**类**：{facts['class_count']}　**包**：{facts['package_count']}　"
             f"**包间边**：{len(facts['edges'])}\n")
    L.append("本文件只陈述事实，不含判定，也不推荐规则编号。"
             "规则清单从评审档案的 `archunit/auNN` 登记来，写法见 `references/archunit-spec.md`。\n")

    L.append("## 一、包清单\n")
    if not facts["packages"]:
        L.append("未找到带 `package` 声明的 Java 文件。确认 `--target` 是工程根。\n")
    else:
        L.append("| 包 | 类数 | 样例 |")
        L.append("|---|---|---|")
        for p in facts["packages"]:
            mark = "（仅 package-info）" if p["package_info_only"] else ""
            L.append(f"| {short(p['pkg'], facts['base_package'])} | {p['classes']} | "
                     f"{', '.join(p['samples']) or '—'}{mark} |")
        L.append("")

    L.append("## 二、包间依赖边\n")
    if facts["edges"]:
        L.append("| 从 | 到 | 次数 | 样例类 |")
        L.append("|---|---|---|---|")
        for e in facts["edges"][:40]:
            L.append(f"| {short(e['from'], facts['base_package'])} | "
                     f"{short(e['to'], facts['base_package'])} | {e['count']} | "
                     f"{', '.join(e['samples']) or '—'} |")
        L.append("")
        if len(facts["edges"]) > 40:
            L.append(f"> 共 {len(facts['edges'])} 条，此处列前 40。全量见同名 JSON 的 `edges`。\n")
    else:
        L.append("工程内部无包间 import。\n")

    L.append("## 三、按目录段分组\n")
    L.append("哪一种切法对应宪法里的「域」，按宪法的分层表述判断，本文件不替你选。\n")
    for g in facts["groups"]:
        if not g["usable"]:
            L.append(f"**第 {g['depth']} 段**：{g['distinct']} 种取值，"
                     f"不适合作为分组轴（过少则无区分度，过多说明是类名级目录），略。\n")
            continue
        L.append(f"**第 {g['depth']} 段**（{len(g['values'])} 个取值）\n")
        L.append("| 取值 | 类数 |")
        L.append("|---|---|")
        for k, v in g["values"].items():
            L.append(f"| {k} | {v} |")
        L.append("")
        if g["cross"]:
            L.append("跨取值依赖：\n")
            L.append("| 从 | 到 | 次数 | 样例 |")
            L.append("|---|---|---|---|")
            for e in g["cross"]:
                L.append(f"| {e['from']} | {e['to']} | {e['count']} | "
                         f"{', '.join(e['samples']) or '—'} |")
            L.append("")
        if g["cycles"]:
            L.append("环：" + "；".join(" → ".join(c) for c in g["cycles"][:5]) + "\n")
        else:
            L.append("无环。\n")

    L.append("## 四、其余事实\n")
    notes = facts["notes"]
    empty = [p["pkg"] for p in facts["packages"] if p["package_info_only"]]
    L.append(f"- 只有 `package-info.java` 的空包：{len(empty)} 个"
             f"（{', '.join(short(p, facts['base_package']) for p in empty[:8]) or '—'}）")
    L.append(f"- 无 `package` 声明的文件：{len(notes['no_package_declaration'])} 个"
             f"{('（' + ', '.join(notes['no_package_declaration'][:5]) + '）') if notes['no_package_declaration'] else ''}")
    L.append(f"- 指不到工程内部包的 import：{notes['imports_outside_project']} 条"
             f"（JDK、三方依赖、内部类）")
    L.append("")
    return "\n".join(L)


def main():
    ap = argparse.ArgumentParser(description="结构事实探针：取包与依赖事实，不判定")
    ap.add_argument("--target", required=True, help="工程根")
    ap.add_argument("--out-dir", default="", help="报告目录，缺省 <工程根>/.aac/engineering")
    ap.add_argument("--stamp", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    args = ap.parse_args()

    root = Path(args.target).resolve()
    if not root.exists():
        print(f"目标不存在：{root}", file=sys.stderr)
        return 2

    facts = scan(root)
    out_dir = Path(args.out_dir) if args.out_dir else root / ".aac" / "engineering"
    out_dir.mkdir(parents=True, exist_ok=True)

    payload = {"stamp": args.stamp, "target": str(root), "facts": facts}
    jpath = out_dir / f"structure-{args.stamp}.json"
    mpath = out_dir / f"structure-{args.stamp}.md"
    jpath.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(mpath, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write(render_md(facts, args.stamp))

    cycles = max((len(g.get("cycles") or []) for g in facts["groups"] if g["usable"]), default=0)
    print(f"根包={facts['base_package'] or '未识别'} 类={facts['class_count']} "
          f"包={facts['package_count']} 边={len(facts['edges'])} 环={cycles}")
    print(f"报告: {mpath}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
