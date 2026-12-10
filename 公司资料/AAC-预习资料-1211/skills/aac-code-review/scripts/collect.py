#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""aac-code-review 汇总器。

本文件不含任何项目条款。它做三件事：
  1. 读目标工程的 constitution-map.json（宪法 → 判定方式 → 手段的映射）
  2. 读四项检查器产物与策略化源码扫描，把规则违规归到条款
  3. 输出 JSON 与 Markdown 草稿，并给出"承接缺口"——哪些条款没有任何手段在管

用法：
    python collect.py --target <工程根> [--profile <档案>] --out-json a.json --out-md a.md \
        --scope-file scope.json --stamp 20260101-120000
    python collect.py --target <工程根> --profile-check

退出码：0=PASS  1=FAIL（或自检不通过）  2=BLOCKED
"""

import argparse
import fnmatch
import json
import re
import subprocess
import sys
import traceback
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

SEVERITY_ORDER = {"error": 0, "warning": 1, "info": 2}
PROFILE_NAME = "constitution-map.json"

# 报告是给人读的，结论必须在前。以下两个表只决定"关注清单怎么排、影响面怎么标"，
# 不参与判定：判定只看条款级别与工具严重度。
#
# 受众（影响面）由文件位置与规则名推断，报告中始终标注"推断"，
# 不确定时归"后端"，不猜成"前端"——猜错会让前端白跑一趟。
AUDIENCE_HINTS = (
    ("前端", ("controller", "/dto/", "response", "request", "/api/",
             "envelope", "apiresponse", "errorreason", "reasoncode")),
    ("数据", ("migration", "/db/", ".sql", "ddl", "/mapper/", "entity")),
    ("运维", ("application.yml", "application.yaml", "dockerfile",
             "docker-compose", ".env")),
)
AUDIENCE_RANK = {"前端": 0, "数据": 1, "运维": 2, "后端": 3}


# ---------------------------------------------------------------- 档案与注册表

def load_registry(skill_root):
    path = skill_root / "config" / "rule-registry.json"
    if not path.exists():
        raise SystemExit(f"规则注册表缺失：{path}")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_profile(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def rule_key(tool, rule):
    return f"{tool}/{rule}"


def pattern_match(pattern, key):
    """通配或前缀匹配。注册表里 `spotbugs/XXE_` 这类残缺名表示"该前缀全算"。"""
    return fnmatch.fnmatchcase(key, pattern) or key.startswith(pattern)


class Index:
    """规则 → 条款。具体规则优先，关注点兜底。"""

    def __init__(self, profile, registry):
        self.registry = registry
        self.clauses = {c["id"]: c for c in profile.get("clauses", [])}
        self.order = [c["id"] for c in profile.get("clauses", [])]
        self.explicit = []          # [(pattern, [clause])]
        self.by_concern = {}        # concern -> [clause]
        self.concern_rules = {}     # concern -> [pattern]
        for c in profile.get("clauses", []):
            for r in c.get("rules") or []:
                self.explicit.append((r, c["id"]))
            for cc in c.get("concerns") or []:
                self.by_concern.setdefault(cc, []).append(c["id"])
        for name, meta in (registry.get("concerns") or {}).items():
            self.concern_rules[name] = meta.get("rules") or []

    def resolve(self, key, concern_hint=""):
        # 扫描器可以直接给出关注点（如"禁用 API"的具体 token 归哪个关注点），
        # 这时不走规则名推断，否则同一条规则下不同 token 会挤到同一个条款。
        if concern_hint and concern_hint in self.by_concern:
            return dedup(self.by_concern[concern_hint])
        # 完全相同优先：`archunit/au09b` 不能被 `archunit/au09` 的前缀匹配捎带，
        # 否则 au09b 的违规会同时记到 au09 的条款上。
        hits = [cid for pat, cid in self.explicit if pat == key]
        if not hits:
            hits = [cid for pat, cid in self.explicit if pattern_match(pat, key)]
        if hits:
            return dedup(hits)
        for concern, cids in self.by_concern.items():
            if any(pattern_match(pat, key) for pat in self.concern_rules.get(concern, [])):
                hits.extend(cids)
        return dedup(hits)

    def resolve_bound(self, cid):
        """该条款是否真的能收到违规。

        只写了 `concerns` 但关注点不存在、或规则键拼错时，条款看上去"有手段"，
        实际永远匹配不到任何规则——这种假绑定必须和"留空"区分开。
        """
        c = self.clauses.get(cid)
        if not c:
            return False
        known = self.all_known_patterns()
        for pat in c.get("rules") or []:
            # archunit 编号是项目内槽位，注册表里没有全局索引，注册即有效；
            # 拼错会落进报告的「未分章」，不会静默通过。
            if pat.startswith("archunit/"):
                return True
            for k in known:
                if pattern_match(pat, k):
                    return True
        for cc in c.get("concerns") or []:
            if self.concern_rules.get(cc):
                return True
        return False

    def all_known_patterns(self):
        out = []
        for meta in (self.registry.get("concerns") or {}).values():
            out.extend(meta.get("rules") or [])
        return out


def dedup(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# ---------------------------------------------------------------- 工具产物

def local(tag):
    return tag.split("}")[-1]


def text_of(node):
    return (node.text or "").strip()


def parse_checkstyle(path, add):
    root = ET.parse(path).getroot()
    for fnode in root.iter():
        if local(fnode.tag) != "file":
            continue
        fname = fnode.get("name", "")
        for err in fnode:
            if local(err.tag) != "error":
                continue
            # Checkstyle 的 source 是完整类名（...naming.MemberNameCheck），注册表用短名，
            # 此处必须归一化，否则全部映射静默失效。
            module = err.get("source", "").split(".")[-1]
            if module.endswith("Check"):
                module = module[:-5]
            add("checkstyle", module, err.get("severity", "warning"),
                fname, int(err.get("line", 0) or 0), err.get("message", ""))


def parse_pmd(path, add):
    root = ET.parse(path).getroot()
    for fnode in root.iter():
        if local(fnode.tag) != "file":
            continue
        fname = fnode.get("name", "")
        for v in fnode:
            if local(v.tag) != "violation":
                continue
            prio = int(v.get("priority", "3") or 3)
            # 只有 P1 视为 error。P2 在成熟规则集里大量出现（如 GuardLogStatement），
            # 若也算 error，未映射项会被判成阻断，报告直接被噪音淹没。
            sev = "error" if prio <= 1 else ("warning" if prio <= 3 else "info")
            add("pmd", v.get("rule", ""), sev, fname,
                int(v.get("beginline", 0) or 0), text_of(v))


def parse_spotbugs(path, add):
    root = ET.parse(path).getroot()
    for bug in root.iter():
        if local(bug.tag) != "BugInstance":
            continue
        pattern = bug.get("type", "")
        sev = "warning" if (bug.get("priority") or "2") in ("1", "2") else "info"
        src, line = "", 0
        for child in bug.iter():
            if local(child.tag) == "SourceLine":
                src = child.get("sourcepath", "") or src
                line = int(child.get("start", 0) or 0) or line
                if src:
                    break
        add("spotbugs", pattern, sev, src, line, bug.get("category", ""))


def parse_surefire(report_dir, add, arch_prefix=r"au"):
    for path in sorted(report_dir.glob("*.xml")):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for case in root.iter():
            if local(case.tag) != "testcase":
                continue
            for child in case:
                if local(child.tag) not in ("failure", "error"):
                    continue
                name = case.get("name", "")
                m = re.match(rf"^({arch_prefix}\d+b?)_", name)
                msg = (child.get("message") or text_of(child) or "")[:600]
                # 架构违规原文形如 "Method <...> calls ... in (UserController.java:9)"，
                # 抓第一处，报告才能给到"文件:行"而不是测试类名。
                loc = re.search(r"in \(([\w.$]+\.java):(\d+)\)", msg)
                file = loc.group(1) if loc else case.get("classname", "")
                line = int(loc.group(2)) if loc else 0
                add("archunit", m.group(1) if m else name, "error", file, line, msg)


# ---------------------------------------------------------------- 覆盖率
# 阈值与分母范围都来自档案：不同项目的覆盖率要求不同，技能里放任何默认值都会
# 让换项目变成改脚本。档案没声明 coverage 时整节跳过。

def glob_to_re(pattern):
    """`**/model/**` 这类档案通配转正则：`*` 不跨目录，`**` 跨层级。"""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def fmt_mtime(ts):
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def newest_source_mtime(root):
    """主源码里最新的修改时间。用来判断覆盖率报告是不是这次代码的。"""
    newest = 0.0
    base = Path(root) / "src" / "main" / "java"
    if not base.exists():
        return newest
    for p in base.rglob("*.java"):
        try:
            newest = max(newest, p.stat().st_mtime)
        except OSError:
            continue
    return newest


def collect_jacoco(report_path, pol, scope_mode, scope_files):
    """按档案阈值判每个类的行/分支覆盖率，返回 (逐类数据, 不达标项, 实际范围)。

    档案的 `scope` 优先：写 `all` 就不过滤，写 `changed` 才按变更清单筛。
    `changed` 但没有清单时退化为全量，并把实际范围报给调用方——否则报告会
    写着"只统计本次变更"却把全工程都算了进去。
    """
    declared = (pol.get("scope") or "changed").lower()
    applied = "changed" if (declared != "all" and scope_mode != "all" and scope_files) else "all"
    excluded = [glob_to_re(p) for p in (pol.get("exclude") or [])]
    line_min = float(pol.get("line") or 0)
    branch_min = float(pol.get("branch") or 0)
    rows, problems = [], []

    root = ET.parse(report_path).getroot()
    for pkg in root.iter():
        if local(pkg.tag) != "package":
            continue
        pkg_name = pkg.get("name", "")
        for cls in pkg:
            if local(cls.tag) != "class":
                continue
            src = cls.get("sourcefilename") or ""
            rel = f"src/main/java/{pkg_name}/{src}" if pkg_name else f"src/main/java/{src}"
            name = (cls.get("name") or "").replace("/", ".")
            if any(rx.match(rel) or rx.match(name) for rx in excluded):
                continue
            if applied == "changed" and scope_files:
                if not any(rel.endswith(s) or s.endswith(rel) for s in scope_files):
                    continue
            counters = {}
            for c in cls:
                if local(c.tag) == "counter":
                    counters[c.get("type")] = (int(c.get("missed", 0) or 0),
                                               int(c.get("covered", 0) or 0))
            lm, lc = counters.get("LINE", (0, 0))
            bm, bc = counters.get("BRANCH", (0, 0))
            ltot, btot = lm + lc, bm + bc
            if ltot == 0:
                continue
            lp = lc * 100.0 / ltot
            bp = (bc * 100.0 / btot) if btot else None
            rows.append({"class": name, "file": rel,
                         "line": round(lp, 1), "lineHit": lc, "lineTotal": ltot,
                         "branch": None if bp is None else round(bp, 1),
                         "branchHit": bc, "branchTotal": btot})
            if lp + 1e-9 < line_min:
                problems.append(("LINE", rel, f"{name} 行覆盖 {lp:.0f}%（{lc}/{ltot}），"
                                 f"低于 {line_min:.0f}%"))
            if bp is not None and bp + 1e-9 < branch_min:
                problems.append(("BRANCH", rel, f"{name} 分支覆盖 {bp:.0f}%（{bc}/{btot}），"
                                 f"低于 {branch_min:.0f}%"))
    return rows, problems, applied


def count_test_failures(report_dir, skip_prefix=r"au\d+b?_"):
    """surefire 里未通过的用例。结构违规另有归属，这里跳过，避免一处问题报两遍。"""
    fails = []
    for path in sorted(report_dir.glob("*.xml")):
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for case in root.iter():
            if local(case.tag) != "testcase":
                continue
            if not any(local(c.tag) in ("failure", "error") for c in case):
                continue
            if re.match(skip_prefix, case.get("name", "")):
                continue
            fails.append(f"{case.get('classname', '')}.{case.get('name', '')}")
    return fails


# ---------------------------------------------------------------- 源码扫描
# 每条扫描都由档案的 scanPolicies 驱动：策略块缺失即跳过，并在报告里标明"未启用"。
# 扫描只做轻量文本匹配，不做 AST，命中即提示，由条款归属决定是否阻断。

def java_files(root):
    for p in root.rglob("*.java"):
        if "target" in p.parts or "build" in p.parts:
            continue
        yield p


def rel(root, path):
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def scan_java(root, add, pol):
    want = pol.get("minVersion")
    if not want:
        return
    text = (root / "pom.xml").read_text(encoding="utf-8", errors="ignore")
    for tag in ("java.version", "maven.compiler.release", "release"):
        m = re.search(rf"<{tag}>\s*(\d+)", text)
        if m:
            if int(m.group(1)) < int(want):
                add("scan", "java.version", "error", "pom.xml", 0,
                    f"{tag}={m.group(1)}，低于基线 {want}")
            return


def scan_dependencies(root, add, pol):
    pom = root / "pom.xml"
    if pol.get("buildTool") == "maven":
        for name in ("build.gradle", "build.gradle.kts"):
            if (root / name).exists():
                add("scan", "dependencies.build-tool", "error", name, 0,
                    "构建工具须为 Maven 单选")
    if not pom.exists():
        return
    text = pom.read_text(encoding="utf-8", errors="ignore")
    if pol.get("lockVersions"):
        for m in re.finditer(r"<version>\s*([^<>]+?)\s*</version>", text):
            v = m.group(1).strip()
            if v.startswith("${"):
                continue
            if v in ("LATEST", "RELEASE") or re.search(r"[\[\]()]|[0-9]\+|\*|,\s*\d", v):
                add("scan", "dependencies.lock", "error", "pom.xml", 0,
                    f"依赖版本未锁定: {v}")
    for art in pol.get("forbiddenArtifacts") or []:
        if art in text:
            add("scan", "dependencies.forbidden", "error", "pom.xml", 0,
                f"禁用依赖: {art}")
    for art in pol.get("requiredArtifacts") or []:
        if art not in text:
            add("scan", "dependencies.required", "warning", "pom.xml", 0,
                f"技术栈缺少声明: {art}")


def scan_api(root, add, pol):
    """禁用 API。宪法里"禁 Executors / 禁 Timer / 禁 copyProperties"这类条款最常见，
    而静态规则集里通常没有对应规则——没有结构用例时它们就彻底失去约束。
    这里按档案声明的 token 逐个查，命中即报，属于通用兜底而非某个项目的特例。"""
    entries = pol.get("forbiddenApis") or []
    if not entries:
        return
    for path in java_files(root):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for entry in entries:
            token = (entry.get("token") or "").strip()
            if not token:
                continue
            for m in re.finditer(re.escape(token), text):
                line_start = text.rfind("\n", 0, m.start()) + 1
                line_end = text.find("\n", m.end())
                line_text = text[line_start:line_end if line_end > 0 else len(text)]
                if line_text.strip().startswith(("import ", "//", "*")):
                    continue
                note = entry.get("note") or "禁用 API"
                add("scan", "api.forbidden", "error", rel(root, path),
                    text[:m.start()].count("\n") + 1, f"{note}: {token}",
                    concern=entry.get("concern", ""))
                break


FK_EXPLAIN = re.compile(
    r"(无外键|不声明外键|不使用外键|不需要外键|无上游|无父表|无父级|foreign\s+key)", re.I)


def explains_missing_fk(low_text):
    """档案要求外键时，允许「确不适用者写明理由」。

    SQL 注释常是中文，只认 "foreign key" 会让中文说明永远无法通过，
    所以把「不声明外键 / 无父表」这类明确表述也算作已说明。
    """
    return bool(FK_EXPLAIN.search(low_text))


def scan_ddl(root, add, pol):
    for sql in root.rglob("*.sql"):
        if "target" in sql.parts:
            continue
        text = sql.read_text(encoding="utf-8", errors="ignore")
        low = text.lower()
        f = rel(root, sql)
        for m in re.finditer(
                r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_.\"]+)\s*\((.*?)\)\s*;",
                text, re.S | re.I):
            raw_name = m.group(1).strip('"')
            table = raw_name.lower()
            body = m.group(2)
            # 命名检查必须用原始大小写：先转小写再比对 snake_case 恒成立，等于永不放行
            if pol.get("namingCase") == "snake_case" and not re.match(r"^[a-z][a-z0-9_]*$", raw_name):
                add("scan", "ddl.name", "error", f, 0, f"表名非 snake_case: {raw_name}")
            if pol.get("requireAutoIncrementKey") and not re.search(
                    r"\bid\b\s+(BIGSERIAL|BIGINT\s+GENERATED|INTEGER\s+GENERATED)", body, re.I):
                add("scan", "ddl.key", "warning", f, 0, f"{table}: 主键须为自增 id")
            # 主键索引：DDL 不写 CONSTRAINT 名时 PG 自动命名 <table>_pkey，绕过 pk_ 前缀。
            # 只扫 CREATE INDEX 抓不到它——而几乎每个项目都是 `id BIGSERIAL PRIMARY KEY`。
            pk_prefixes = tuple(pol.get("indexPrefixes") or ())
            if "pk_" in pk_prefixes and re.search(r"PRIMARY\s+KEY", body, re.I) \
                    and not re.search(r"CONSTRAINT\s+\w+\s+PRIMARY\s+KEY", body, re.I):
                add("scan", "ddl.pk-prefix", "warning", f, 0,
                    f"{table}: 主键未显式命名，PG 生成的 {table}_pkey 不符合 pk_ 前缀")
            for col in pol.get("auditColumns") or []:
                if not re.search(col, body, re.I):
                    add("scan", "ddl.audit", "warning", f, 0, f"{table}: 缺审计字段 {col}")
            if pol.get("requireForeignKey") and not re.search(r"REFERENCES\s+\w+", body, re.I) \
                    and not explains_missing_fk(low):
                add("scan", "ddl.fk", "warning", f, 0, f"{table}: 未声明外键且无说明")
            if pol.get("requireTableComment") and f"comment on table {table}" not in low:
                add("scan", "ddl.comment", "warning", f, 0, f"{table}: 缺表注释")
            if pol.get("forbidTextIndex"):
                for tm in re.finditer(r"(\w+)\s+TEXT", body, re.I):
                    col = tm.group(1)
                    if re.search(rf"index[^;]*\(\s*{col}\s*\)", low):
                        add("scan", "ddl.text-index", "error", f, 0,
                            f"{table}.{col}: TEXT 列不得建普通索引")
        prefixes = tuple(pol.get("indexPrefixes") or ())
        if prefixes:
            for m in re.finditer(
                    r"CREATE\s+(?:UNIQUE\s+)?INDEX\s+(?:IF\s+NOT\s+EXISTS\s+)?([A-Za-z0-9_]+)",
                    text, re.I):
                if not m.group(1).lower().startswith(prefixes):
                    add("scan", "ddl.index-prefix", "warning", f, 0,
                        f"索引命名缺前缀: {m.group(1)}")
        if pol.get("forbidProcedures"):
            for kw in ("create procedure", "create trigger", "create or replace function"):
                if kw in low:
                    add("scan", "ddl.procedure", "error", f, 0, f"禁用: {kw.upper()}")


def scan_sql(root, add, pol):
    for xml in root.rglob("*.xml"):
        if "target" in xml.parts or xml.name == "pom.xml":
            continue
        try:
            text = xml.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if "<mapper" not in text:
            continue
        f = rel(root, xml)
        if pol.get("forbidDollarSubstitution") and "${" in text:
            add("scan", "sql.substitution", "error", f, 0,
                "SQL 中出现 ${} 拼接，须改预编译参数")
        if pol.get("forbidSelectStar") and re.search(r"select\s+\*", text, re.I):
            add("scan", "sql.select-star", "error", f, 0, "出现 SELECT *")


def scan_config(root, add, pol):
    if not pol.get("requireProfilePairing"):
        return
    for yml in root.rglob("application*.yml"):
        if "target" in yml.parts:
            continue
        text = yml.read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"^\s*active:\s*([A-Za-z0-9_,\-]+)", text, re.M)
        if not m:
            continue
        for prof in m.group(1).split(","):
            prof = prof.strip()
            if prof and not (yml.parent / f"application-{prof}.yml").exists():
                add("scan", "config.profile", "error", rel(root, yml), 0,
                    f"激活 profile '{prof}' 但缺少 application-{prof}.yml")


PROMPT_HINT = re.compile(r"你是|你是一位|你的任务|请你|请根据|请回答|请严格|不得编造|只输出|输出格式|作为一[个名位]")
PROMPT_SLOT = re.compile(r"\{\s*[A-Za-z_]\w*\s*\}")


def scan_prompt(root, add, pol):
    """只报"多行长文本 + 具备 Prompt 特征"的字符串。

    单凭长度判定会把拼接上下文的工具类（标签式字符串）大量误报，
    故要求同时满足：多行、超长、含指令词或至少两个占位符。
    """
    if not pol.get("enabled"):
        return
    min_len = int(pol.get("minLength", 300))
    min_lines = int(pol.get("minLines", 3))
    hints = re.compile(pol["instructionPattern"]) if pol.get("instructionPattern") else PROMPT_HINT
    for path in java_files(root):
        text = path.read_text(encoding="utf-8", errors="ignore")
        for m in re.finditer(r'"""(.*?)"""', text, re.S):
            block = m.group(1)
            if len(block) <= min_len or block.count("\n") < min_lines:
                continue
            if not (hints.search(block) or len(PROMPT_SLOT.findall(block)) >= 2):
                continue
            line = text[:m.start()].count("\n") + 1
            add("scan", "prompt.inline", "warning", rel(root, path), line,
                "疑似内联长 Prompt，须外置为模板文件")


def scan_tests(root, add, pol):
    test_root = root / "src" / "test" / "java"
    if not test_root.exists():
        return
    suffix = pol.get("classSuffix") or ""
    # 集成测试是另一套命名（*IT，由 failsafe 执行），不能拿单元测试的后缀去套。
    # 档案可声明 itSuffix，缺省按 Maven 约定的 IT。
    it_suffix = pol.get("itSuffix") or "IT"
    method_re = pol.get("methodPattern") or ""
    test_anno = re.compile(r"@(?:Test|ParameterizedTest|RepeatedTest)\b")
    for path in test_root.rglob("*.java"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        f = rel(root, path)
        cm = re.search(r"class\s+(\w+)", text)
        if not cm or not test_anno.search(text):
            # 测试目录下的工具类、抽象基类、证据记录器不是测试类，不参与命名检查
            continue
        name = cm.group(1)
        if not name.endswith(it_suffix) and suffix and not name.endswith(suffix):
            add("scan", "tests.class-name", "warning", f, 0,
                f"测试类须以 {suffix} 结尾（集成测试为 {it_suffix}）: {name}")
        if method_re:
            for m in re.finditer(r"@Test[\s\S]{0,160}?void\s+(\w+)\s*\(", text):
                name = m.group(1)
                # 结构用例按 auNN_ 命名，是 collect.py 映射条款的硬契约，与方法的
                # 命名规范不可兼得，此处豁免。
                if re.match(r"^au\d+b?_", name):
                    continue
                if not re.match(method_re, name):
                    add("scan", "tests.method-name", "warning", f, 0,
                        f"测试方法命名不合规范: {name}")
        if pol.get("forbidSleep") and "Thread.sleep(" in text:
            add("scan", "tests.sleep", "warning", f, 0,
                "异步断言禁用 Thread.sleep")


def scan_commit(root, add, pol):
    def git(*args):
        try:
            return subprocess.run(["git", "-C", str(root)] + list(args),
                                  capture_output=True, text=True).stdout.strip()
        except OSError:
            return ""

    branch_pat = pol.get("branchPattern")
    subject_pat = pol.get("subjectPattern")
    if branch_pat:
        branch = git("rev-parse", "--abbrev-ref", "HEAD")
        if branch and branch != "HEAD" and not re.match(branch_pat, branch):
            add("scan", "commit.branch", "warning", ".git", 0, f"分支名不合规: {branch}")
    if subject_pat:
        subject = git("log", "-1", "--pretty=%s")
        if subject and not re.match(subject_pat, subject):
            add("scan", "commit.message", "warning", ".git", 0,
                f"commit 信息不合规: {subject}")


SCANNERS = {
    "java": scan_java,
    "dependencies": scan_dependencies,
    "api": scan_api,
    "ddl": scan_ddl,
    "sql": scan_sql,
    "config": scan_config,
    "prompt": scan_prompt,
    "tests": scan_tests,
    "commit": scan_commit,
}


# ---------------------------------------------------------------- 自检

def profile_check(root, profile, index, registry, clauses_actual):
    problems, gaps = [], []
    declared = {c["id"]: c for c in profile.get("clauses", [])}
    if clauses_actual:
        missing = [c["id"] for c in clauses_actual if c["id"] not in declared]
        extra = [i for i in declared if i not in {c["id"] for c in clauses_actual}]
        if missing:
            problems.append(f"宪法有 {len(missing)} 条未进档案：{', '.join(missing[:10])}")
        if extra:
            problems.append(f"档案有 {len(extra)} 条宪法里已不存在：{', '.join(extra[:10])}")
    else:
        problems.append("未能从宪法抽取条款，无法核对覆盖（检查 constitution.md 标记形式）")

    known = index.all_known_patterns()
    unknown_concern, unknown_rule = [], []
    for c in profile.get("clauses", []):
        for cc in c.get("concerns") or []:
            if cc not in (registry.get("concerns") or {}):
                unknown_concern.append(f"{c['id']}:{cc}")
        for r in c.get("rules") or []:
            if r.startswith("archunit/"):
                continue          # 项目内槽位，不在注册表的规则名里核对
            if not any(pattern_match(r, k) for k in known):
                unknown_rule.append(f"{c['id']}:{r}")
    if unknown_concern:
        problems.append(f"关注点不存在于注册表：{', '.join(unknown_concern[:8])}")
    if unknown_rule:
        problems.append(f"规则键匹配不到任何真实规则（永远静默）：{', '.join(unknown_rule[:8])}")

    # layer 拼错的后果是静默失效：写 "API" 的条款永远不与 "api" 小节相交，
    # 于是每条引用都判跨面——或者相反，写错成别面的词，永远查不出来。
    bad_layer = [f"{c['id']}:{x}" for c in profile.get("clauses", [])
                 for x in clause_layers(c) if x not in LAYERS]
    if bad_layer:
        problems.append(f"layer 取值非法：{', '.join(bad_layer[:8])}"
                        f"（允许 {', '.join(LAYERS)}）")

    # 章节名写错一个字，整节的条款都不再参与跨面校验，而自检照样 [OK]。
    sec_layers = profile.get("layerBySection") or {}
    if sec_layers:
        known_secs = {c.get("section") for c in profile.get("clauses", [])}
        bad_sec = [k for k in sec_layers if k not in known_secs]
        if bad_sec:
            problems.append(f"layerBySection 的章节名在条款里不存在：{', '.join(bad_sec[:5])}"
                            f"（须与 clauses[].section 完全一致，否则该节静默不判）")
        bad_val = [f"{k}:{x}" for k, v in sec_layers.items()
                   for x in ([v] if isinstance(v, str) else v)
                   if str(x).strip().lower() not in LAYERS]
        if bad_val:
            problems.append(f"layerBySection 取值非法：{', '.join(bad_val[:8])}")

    for c in profile.get("clauses", []):
        judge = c.get("judge") or []
        bound = bool(c.get("concerns") or c.get("rules"))
        if "T" in judge and not bound:
            gaps.append(f"{c['id']} [T] {c.get('title', '')[:40]}｜无工具承接")
        if "A" in judge and not index.resolve_bound(c["id"]):
            gaps.append(f"{c['id']} [A] {c.get('title', '')[:40]}｜未绑定结构用例")

    # 没有 judge 的条款不会进 L/M 清单，也不会有任何手段去查它。
    # 多数是有意的（如"C-159 附录为非强制参考"），但漏写 judge 也是这个样子，
    # 两者必须能被区分：档案写 `judgeExempt` 并给理由，才算有意不判；没写的照旧告警。
    no_judge = [c for c in profile.get("clauses", []) if not (c.get("judge") or [])]
    exempt = [c["id"] for c in no_judge if judge_exempt(c)]
    unjudged = [c["id"] for c in no_judge if c["id"] not in exempt]

    print(f"条款：宪法 {len(clauses_actual)} / 档案 {len(declared)}")
    for p in problems:
        print(f"[FAIL] {p}")
    # 不标面不会报错，但也不能一声不响：档案里明明有"API 契约""数据库"这样的章节，
    # 跨面错引却一条都不会判，读者会以为查过了。
    if not (profile.get("layerBySection")
            or any(c.get("layer") for c in profile.get("clauses", []))):
        print("[WARN] 档案未标面（layer / layerBySection），spec 的跨面错引不会被判；"
              "跑 --suggest-layers 取候选")
    if unjudged:
        print(f"[WARN] {len(unjudged)} 条未声明判定手段，不参与任何核查："
              f"{', '.join(unjudged[:10])}")
    if exempt:
        print(f"[OK] {len(exempt)} 条按档案声明免判（judgeExempt 已写理由）："
              f"{', '.join(exempt[:10])}")
    if gaps:
        print(f"[WARN] 承接缺口 {len(gaps)} 条（需在 hint 里说明谁在管，或补规则）：")
        for g in gaps[:15]:
            print(f"  - {g}")
    if not problems:
        print("[OK] 覆盖、关注点、规则键均合法")
    return 0 if not problems else 1


# 左侧不能是字母：否则 AC-001 / TC-001 里的 "C-001" 会被当条款引用抓走。
REF_RE = re.compile(r"(?<![A-Za-z])C-\d{3,}")
# "C-117→C-057" 是修订记录里的编号变更，左边那个是历史值，不该当引用校验。
ARROW_REF_RE = re.compile(r"(?<![A-Za-z])C-\d{3,}\s*(?:→|->|=>)\s*(C-\d{3,})")


def scan_refs(paths_csv):
    """逐行抽条款号，带文件与行号。

    带位置是为了让引用错误能被指出来。只返回集合时，一个不存在的编号
    会被下游的 `& known` 静默过滤掉，读者看到的只是"这批没什么可先审"，
    看不出引用本身已经错了。
    """
    files, refs = [], []
    for raw in (paths_csv or "").split(","):
        name = raw.strip()
        if not name:
            continue
        path = Path(name)
        if not path.exists():
            continue
        files.append(str(path))
        try:
            lines = path.read_text(encoding="utf-8-sig").splitlines()
        except Exception:  # noqa: BLE001
            continue
        for lineno, text in enumerate(lines, 1):
            body = ARROW_REF_RE.sub(r"\1", text)
            for cid in REF_RE.findall(body):
                refs.append((cid, str(path), lineno, text.strip()))
    return files, refs


def collect_related(paths_csv):
    """从 spec / test 等文档里抽被引用的条款号。

    用途只有一个：告诉读者先审哪些条款。它不缩减审查义务——
    文档没引用的条款照样是待审，只是排在后面。
    """
    files, refs = scan_refs(paths_csv)
    return files, {r[0] for r in refs}


def split_known(hit, profile):
    """把抽到的条款号分成「档案里存在」与「不存在」两组。

    不存在的编号是引用错误，不是"没引用"。原先直接丢掉，于是 C-270 / C-169
    这类超出宪法范围的号码既不报错也不参与排序，"先审这批"的引导在
    无人察觉的情况下空转。
    """
    known = {c.get("id") for c in (profile.get("clauses") or []) if c.get("id")}
    return sorted(hit & known, key=clause_key), sorted(hit - known, key=clause_key)


def bigrams(text):
    s = re.sub(r"[^\w\u4e00-\u9fff]", "", text or "")
    return {s[i:i + 2] for i in range(len(s) - 1)}


def default_ref_docs(root):
    """未显式指定文档时，取 .aac 下的 spec.md / test.md。"""
    base = root / ".aac"
    if not base.exists():
        return []
    out = []
    for name in ("spec.md", "test.md"):
        out.extend(sorted(base.glob(f"**/{name}")))
    return out


# 条款的「面」。一条条款管哪一层，写在档案里（条款级 `layer` 或节级 `layerBySection`），
# 不从 title 猜——猜出来的东西没法当阻断依据。
LAYERS = ("api", "db", "ui", "config", "test", "ops")

# 只认技能模板规定的小节名。项目把模板改了名，这里就推不出面，跨面校验自动失效——
# 宁可不判，也不要拿错位的小节名去误报。
SECTION_LAYER = {
    "接口设计": "api",
    "库表设计": "db",
}

# 行文里出现这些词，说明作者本就在讨论该面（"库表里 created_at 用 timestamptz，
# 出参按 C-057 序列化"），属于跨面对照而非错引，不判。
# 词表刻意收窄：`字段`、`表` 这类在两层都会出现的词不收，否则豁免面太大，等于不判。
LAYER_WORDS = {
    "api": ("接口", "端点", "报文", "请求", "响应", "出参", "入参", "序列化",
            "json", "http", "dto", "controller", "reasoncode", "状态码", "信封"),
    "db": ("库表", "表名", "表结构", "索引", "ddl", "sql", "主键", "外键",
           "timestamptz", "timestamp", "varchar", "jsonb", "字段类型", "数据库"),
    "ui": ("前端", "页面", "组件", "交互", "样式"),
    "config": ("配置", "环境变量", "profile", "密钥"),
    "test": ("测试", "用例", "覆盖率", "断言"),
    "ops": ("部署", "发布", "日志", "监控", "回滚", "流水线"),
}


def judge_exempt(meta):
    """档案声明「这条不需要判定」时返回理由，否则返回空串。

    存在的理由：`judge` 为空有两种成因——有意的（MAY 条款声明不构成约束）与
    漏写的，两者在数据上一模一样。把理由写进 `judgeExempt` 才能区分：
    没写理由的照旧报警，免判的进报告但不制造告警噪音。
    """
    return str(meta.get("judgeExempt") or "").strip()


def clause_layers(meta, section_layers=None):
    """条款管哪一面。先看条款级 `layer`，没有再取所属章节的映射。

    节级映射是标注成本最低的做法：宪法章节通常按面划分（"API 契约""数据库"），
    一次标十来行就覆盖全部条款，不必逐条判。个别跨节条款用条款级 `layer` 覆盖。
    两者都没有就返回空集，这条条款不参与跨面校验。
    """
    raw = meta.get("layer")
    if not raw and section_layers:
        raw = section_layers.get(meta.get("section") or "")
    if not raw:
        return set()
    if isinstance(raw, str):
        raw = [raw]
    return {str(x).strip().lower() for x in raw if str(x).strip()}


def section_map(paths):
    """每行归属的 `## ` 小节名。`## 2. 接口设计` 取「接口设计」。"""
    out = {}
    for path in paths:
        cur = ""
        try:
            lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
        except Exception:  # noqa: BLE001
            continue
        for lineno, line in enumerate(lines, 1):
            m = re.match(r"^##\s+(?:\d+[.、]\s*)?(\S.*)$", line)
            if m:
                cur = m.group(1).strip()
            out[(path, lineno)] = cur
    return out


# ---------------------------------------------------------------- 条款分层


def infer_layers(meta):
    """从 title / text 里数面的关键词，给档案补 `layer` 打草稿。

    只用来给候选，不用来自动定案：一条条款写「接口返回的 created_at 用
    timestamptz」，两个面各有词，靠计数分不出它是管报文还是管库表。
    """
    hay = ((meta.get("title") or "") + " " + (meta.get("text") or "")).lower()
    return {lay: sum(hay.count(w) for w in LAYER_WORDS.get(lay, ()))
            for lay in LAYERS
            if any(w in hay for w in LAYER_WORDS.get(lay, ()))}


# 章节名直接写明是哪一面的，才当作高置信候选。"工程结构""并发与异步"这类节
# 里也有接口词，但约束的是横切面，标成 api 会让正常引用被判跨面——宁可不判。
SECTION_NAME_HINT = {
    "api": ("api", "接口", "契约"),
    "db": ("数据库", "库表", "存储"),
}


def suggest_layers(profile, profile_path):
    """按宪法章节给出 `layerBySection` 的候选。只打印，不改档案。

    判定粒度放在章节而不是条款：章节名常直接写明是哪一面（"API 契约""数据库"），
    确认几行就覆盖整节条款；逐条判 159 条既费人也不准。词倾向只用来交叉验证，
    不用来定案——它分不清"接口返回的时间格式"和"库表里的时间类型"。
    """
    clauses = profile.get("clauses") or []
    secs = {}
    for c in clauses:
        secs.setdefault(c.get("section") or "", []).append(c)

    print(f"档案 {profile_path}")
    print(f"条款 {len(clauses)} 条，{len(secs)} 个章节")
    print()
    print("章节：节名指向 + 词倾向（api / db 命中的条款数）")
    cand = []
    for sec, items in secs.items():
        vote = {"api": 0, "db": 0}
        for c in items:
            scores = infer_layers(c)
            best = max(("api", "db"), key=lambda k: scores.get(k, 0))
            if scores.get(best, 0) >= 2:
                vote[best] += 1
        total = len(items)
        hint = "  ".join(f"{k}:{v}/{total}" for k, v in vote.items())
        name_pick = [lay for lay, words in SECTION_NAME_HINT.items()
                     if any(w in (sec or "").lower() for w in words)]
        if not name_pick:
            tag = "→ 不判（节名未指明面）"
        elif len(name_pick) > 1:
            tag = "→ 需人工确认（节名同时命中两面）"
        else:
            other = "db" if name_pick[0] == "api" else "api"
            if vote[other] > vote[name_pick[0]]:
                tag = f"→ 需人工确认（节名指 {name_pick[0]}，词倾向 {other}）"
            else:
                tag = f'→ ["{name_pick[0]}"]'
                cand.append((sec, name_pick[0]))
        print(f"  {sec or '(无章节)'}  {hint}  {tag}")

    if cand:
        body = ",\n".join(f'    "{s}": ["{l}"]' for s, l in cand)
        print()
        print(f"可写进档案顶层（{len(cand)} 节）：")
        print('  "layerBySection": {\n' + body + "\n  }")
    print()
    print("口径：标了的章节，其条款在 spec「接口设计」里当 api、在「库表设计」里当 db，"
          "放错面判 FAIL；没标的章节不参与判定，也不因此报错。")
    print("个别落后于章节归属的条款，在该条款里加 \"layer\" 覆盖。")
    return 0


def check_refs(root, profile, paths_csv, threshold=0.15, layer_block=True, out_path=""):
    """校验文档里的条款引用：编号是否存在、语境是否对得上、是否用错了面。

    三类问题按确定性分档：
      编号不存在  —— 确定性错误，可阻断。宪法没这条，任何依据都不成立。
      跨面错引    —— 可阻断。条款只管 A 面，却写在 B 面的小节里，依据同样不成立
                     （实测：拿管 API 报文时间序列化的条款去论证库表字段类型）。
                     面由档案的 `layer` / `layerBySection` 声明、由小节名推断，
                     两者都缺就不判。
      语境疑似不符 —— 只是提示。条款标题与所在行的用词没有交集，可能引错，
                     也可能是行文用词不同，仍须回读原文确认。
    """
    if not (paths_csv or "").strip():
        print("[FAIL] 未找到可校验的文档：用 --related 指定 spec.md / test.md", file=sys.stderr)
        return 1
    known = {c.get("id"): c for c in (profile.get("clauses") or []) if c.get("id")}
    section_layers = profile.get("layerBySection") or {}
    files, refs = scan_refs(paths_csv)
    if not files:
        print(f"[FAIL] 没有可读的文档：{paths_csv or '(未指定)'}", file=sys.stderr)
        return 1
    if not known:
        print("[FAIL] 档案里没有条款，无法校验引用", file=sys.stderr)
        return 1

    unknown, suspect, cross = [], [], []
    sections = section_map(files)
    # 按行聚合：一行里出现三个以上条款号，说明这行是索引或修订记录（"二修：C-058、
    # C-136、C-085"），逐个比语境没有意义，只校验存在性。
    by_line = {}
    for cid, path, lineno, text in refs:
        by_line.setdefault((path, lineno), []).append((cid, text))

    for (path, lineno), items in by_line.items():
        summary_line = len({c for c, _ in items}) >= 3
        for cid, text in items:
            meta = known.get(cid)
            if not meta:
                unknown.append((cid, path, lineno, text))
                continue
            if summary_line:
                continue
            title_bg = bigrams(meta.get("title") or "")
            if not title_bg:
                continue
            # 表格首列直接点名条款号时（涉及条款表），语境由后续单元格表达，
            # 不存在"行文引了个号却讲别的事"的歧义，不判语境。
            if re.match(r"^\|\s*`?" + re.escape(cid) + r"`?\s*\|", text):
                continue
            line_bg = bigrams(text)
            # 分母取较短的一方（overlap 系数）。用 title 的长度做分母时，
            # title 越长覆盖率越低，涉及条款表那种短摘要永远判为不符。
            cover = len(title_bg & line_bg) / max(1, min(len(title_bg), len(line_bg)))
            if cover < threshold:
                suspect.append((cid, path, lineno, text,
                                meta.get("title") or "", cover))

        # 跨面错引按行判一次：一行里同时引了管不同面的条款，取第一个不合规的报出来。
        if summary_line:
            continue
        sec = sections.get((path, lineno)) or ""
        sec_layer = SECTION_LAYER.get(sec)
        if not sec_layer:
            continue          # 小节面不明（§1 与宪法的关系、§4 流程、§5 验收）一律不判
        for cid, text in items:
            meta = known.get(cid)
            if not meta:
                continue
            lays = clause_layers(meta, section_layers)
            if not lays or sec_layer in lays:
                continue
            # 行文里已出现条款所属面的词，是在做跨面对照，不是错引。
            low = text.lower()
            if any(w in low for lay in lays for w in LAYER_WORDS.get(lay, ())):
                continue
            cross.append((cid, path, lineno, text, meta.get("title") or "",
                          sorted(lays), sec))

    # 输出先收集再统一落盘：Windows 控制台按本地码页解码，中文字节被拆错时会把
    # 换行一并吞掉，两段粘连成一行（实测 "api、db[提示] 条款号存在…"）。
    # --out 落盘是 UTF-8，不受控制台影响；终端里看不清就加这个参数。
    out = []

    def say(s=""):
        out.append(s)

    say(f"文档 {len(files)} 份，引用 {len(refs)} 处，涉及条款 {len({r[0] for r in refs})} 条")
    for f in files:
        say(f"  - {rel(root, Path(f))}")

    # 静默失效的检查等于没做。档案没标面、或文档里没有那两个小节时，跨面校验
    # 一条都不会判，输出却是 [OK]——必须把这层状态写出来，否则读者以为查过了。
    marked = len(section_layers) + sum(1 for c in (profile.get("clauses") or []) if c.get("layer"))
    seen = sorted({SECTION_LAYER[s] for s in sections.values() if s in SECTION_LAYER})
    if not marked:
        say("  面标注：档案未标 layer / layerBySection，跨面校验未启用"
            "（--suggest-layers 可取候选）")
    elif not seen:
        say(f"  面标注：已标 {marked} 处，但本文档没有「接口设计」「库表设计」小节，跨面校验本轮未判")
    else:
        say(f"  面标注：已标 {marked} 处，参与判定的小节：{'、'.join(seen)}")

    if unknown:
        say(f"\n[必须先改] 有 {len(unknown)} 处引用的编号在登记表里找不到：")
        say("  这等于说「依据某条规定」，而这条规定不存在。改编号，或改掉那句话。")
        for cid, path, lineno, text in unknown:
            say(f"  {rel(root, Path(path))}:{lineno}  {cid}  ← {text[:70]}")
        span = f"C-001 ~ C-{len(known):03d}" if known else "无"
        say(f"  登记表共 {len(known)} 条（{span}），回宪法原文确认正确编号。")

    if cross:
        tag = "[必须先改]" if layer_block else "[提示]"
        note = "" if layer_block else "（--layer-warn，未阻断，但依据仍然不成立）"
        say(f"\n{tag} 有 {len(cross)} 处条款用错了层{note}：")
        for cid, path, lineno, text, title, lays, sec in cross:
            say(f"  {rel(root, Path(path))}:{lineno}  {cid}「{title[:36]}」"
                f"管 {'/'.join(lays)} 面，却用在「{sec}」节")
            say(f"    ← {text[:60]}")
        say("  编号对、条款也真实存在，但它不管这一面，作为依据同样不成立。"
            "换条款，或把这行改写成跨面对照并在同一句里点明两面的条款；"
            "若判定本身错了，修档案里的 layer。")

    if suspect:
        say(f"\n[提示] 有 {len(suspect)} 处编号对得上，但语境与条款内容不像（需回读原文）：")
        say("  多半是编号抄错了一位，或本想引另一条。看一眼原文即可确认，不必改代码。")
        for cid, path, lineno, text, title, cover in suspect:
            say(f"  {rel(root, Path(path))}:{lineno}  {cid}「{title[:40]}」"
                f"  重合 {cover:.2f}  ← {text[:50]}")

    if unknown or (cross and layer_block):
        code = 1
    elif cross:
        say(f"\n[OK] 条款引用均可解析；跨面引用 {len(cross)} 处未阻断，见上")
        code = 0
    else:
        say("\n[OK] 条款引用均可解析")
        code = 0

    body = "\n".join(out)
    print(body)
    if out_path:
        p = Path(out_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body + "\n", encoding="utf-8")
    return code


# ---------------------------------------------------------------- 设计期检索

def lookup(profile, keywords, root, profile_path, limit=20):
    """按关键词定位条款，给出宪法原文行号。

    设计阶段不该通读整份宪法，也不该凭记忆引用条款。这里只做定位：
    命中若干条候选，附上判定方式与关注点，由模型回读原文再作判断。
    """
    kws = [k for k in re.split(r"[,，、;；\s]+", keywords.strip()) if k]
    if not kws:
        print("[FAIL] 未给出关键词", file=sys.stderr)
        return 1

    scored = []
    for c in profile.get("clauses", []):
        hay = " ".join([
            c.get("id", ""), c.get("section", ""), c.get("subsection", ""),
            c.get("title", ""), c.get("text", ""), c.get("hint", ""),
            " ".join(c.get("concerns") or []), " ".join(c.get("rules") or []),
        ]).lower()
        score = sum(1 for k in kws if k.lower() in hay)
        if score:
            scored.append((score, c))
    scored.sort(key=lambda x: (-x[0], x[1].get("line") or 0))

    const_file = (profile.get("constitution") or {}).get("file") or "constitution.md"
    const_path = root / const_file
    print(f"档案：{profile_path}")
    print(f"宪法：{const_file}（{'存在' if const_path.exists() else '缺失'}）")
    print(f"关键词：{' / '.join(kws)}｜命中 {len(scored)} 条"
          + (f"，以下前 {min(limit, len(scored))} 条" if len(scored) > limit else ""))

    if not scored:
        print("[WARN] 没有条款命中。换更靠近宪法措辞的词（如『错误码』『事务』『命名』），"
              "或直接读宪法目录；不要据此认为宪法没有相关规定。")
        return 0

    for _, c in scored[:limit]:
        loc = (f"{const_file}:{c.get('line')}" if c.get("line")
               else f"{const_file}（无行号，按 {c['id']} 检索）")
        judge = "".join(c.get("judge") or []) or "-"
        tag = ",".join(c.get("concerns") or []) or "-"
        print(f"\n[{c['id']}] {c.get('level', '')}｜{judge}｜{loc}")
        print(f"  {c.get('section', '')}"
              + (f" / {c['subsection']}" if c.get("subsection") else "")
              + f"｜关注点 {tag}")
        title = (c.get("title") or "").strip()
        print(f"  {title}")
        if c.get("hint"):
            print(f"  hint（审查提示，非规范原文）：{c['hint']}")
    print("\n下一步：回读上述行号的原文，取 3~6 条作为设计依据；"
          "`标题与 hint 都不是规范原文`，引用时用宪法正文。")
    return 0


# ---------------------------------------------------------------- 主流程

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", required=True)
    ap.add_argument("--profile", default="")
    ap.add_argument("--profile-check", action="store_true")
    ap.add_argument("--lookup", default="", metavar="KEYWORDS",
                    help="设计期检索：按关键词（逗号或空格分隔）定位条款，给出宪法原文行号")
    ap.add_argument("--out-json", default="")
    ap.add_argument("--out-md", default="")
    ap.add_argument("--scope-file", default="")
    ap.add_argument("--with-commit", action="store_true",
                    help="额外检查分支与 commit 格式（默认由档案的 scanPolicies.commit 决定）")
    ap.add_argument("--stamp", default=datetime.now().strftime("%Y%m%d-%H%M%S"))
    ap.add_argument("--round", type=int, default=0, help="本轮是第几轮审查")
    ap.add_argument("--previous", default="", help="上一轮报告 JSON，用于对比阻断数")
    ap.add_argument("--docs", default="", help="相关文档相对路径，逗号分隔")
    ap.add_argument("--related", default="",
                    help="用于判定条款优先级的文档（spec/test），逗号分隔的绝对或相对路径")
    ap.add_argument("--check-refs", action="store_true",
                    help="只校验文档里的条款引用：编号是否存在、语境是否对得上")
    ap.add_argument("--ref-threshold", type=float, default=0.15,
                    help="语境重合度低于此值提示疑似引错（默认 0.15，仅提示不阻断）")
    ap.add_argument("--ref-out", default="",
                    help="把引用校验结果另存为 UTF-8 文本；终端中文乱码时用这个")
    ap.add_argument("--layer-warn", action="store_true",
                    help="跨面错引只提示不阻断（默认阻断）")
    ap.add_argument("--suggest-layers", action="store_true",
                    help="为档案里的条款推断所属面，给出可标注的 layer 候选（不改档案）")
    ap.add_argument("--l-review", default="", help="L 类定点审查结果 JSON")
    ap.add_argument("--render-only", action="store_true",
                    help="不采集，只用已有 JSON 与 L 审查结果重新渲染 md/json")
    args = ap.parse_args()

    root = Path(args.target).resolve()

    # 只重渲：模型补完 L 审查后回填，避免重跑一整套检查器。
    # 必须在读档案之前分流——档案缺失时也要能把已有报告补完。
    if args.render_only:
        if not args.out_json or not Path(args.out_json).exists():
            print("[BLOCKED] --render-only 需要 --out-json 指向已有报告 JSON", file=sys.stderr)
            return 2
        data = json.loads(Path(args.out_json).read_text(encoding="utf-8"))
        if args.related:
            rel_files, rel_hit = collect_related(args.related)
            ok, bad = sorted(rel_hit, key=clause_key), []
            prof_path = Path(args.profile) if args.profile else root / PROFILE_NAME
            if prof_path.exists():
                try:
                    ok, bad = split_known(rel_hit, load_profile(prof_path))
                except Exception:  # noqa: BLE001
                    pass
            data["related"] = {"files": rel_files, "clauses": ok, "unknown": bad}
        n = merge_lreview(data, args.l_review, load_deviations(root))
        Path(args.out_json).write_text(json.dumps(data, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
        if args.out_md:
            Path(args.out_md).parent.mkdir(parents=True, exist_ok=True)
            render_md(data, Path(args.out_md))
        print(f"[{data['status']}] 已回填 L 审查 {n} 条并重新渲染")
        return {"BLOCKED": 2, "FAIL": 1}.get(data["status"], 0)

    skill_root = Path(__file__).resolve().parent.parent
    registry = load_registry(skill_root)
    profile_path = Path(args.profile) if args.profile else root / PROFILE_NAME

    blocked, items, tool_status = [], [], {}
    if not profile_path.exists():
        if args.profile_check:
            print(f"[FAIL] 缺少档案 {profile_path}", file=sys.stderr)
            return 1
        print(f"[BLOCKED] 缺少评审档案 {profile_path}\n"
              f"  生成方式：scripts/extract_clauses.py 抽条款，再按 "
              f"references/constitution-mapping.md 判判定方式并绑定手段。", file=sys.stderr)
        return 2

    profile = load_profile(profile_path)
    index = Index(profile, registry)

    if args.lookup:
        return lookup(profile, args.lookup, root, profile_path)

    if args.suggest_layers:
        return suggest_layers(profile, profile_path)

    if args.check_refs:
        targets = args.related or ",".join(
            str(p) for p in default_ref_docs(root))
        return check_refs(root, profile, targets, args.ref_threshold,
                          layer_block=not args.layer_warn, out_path=args.ref_out)

    if args.profile_check:
        actual = []
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import extract_clauses  # noqa: WPS433 同目录工具
            const = root / (profile.get("constitution", {}).get("file") or "constitution.md")
            if const.exists():
                actual = extract_clauses.extract(const)
        except Exception as exc:  # noqa: BLE001
            print(f"[WARN] 抽取器不可用：{exc}")
        return profile_check(root, profile, index, registry, actual)

    def add(tool, rule, severity, file, line, message, clause=None, concern=""):
        # 工具给的是绝对路径，扫描器给的是相对路径。统一成相对，报告才不被盘符撑爆。
        f = str(file).replace("\\", "/")
        if Path(f).is_absolute():
            f = rel(root, Path(f))
        items.append({
            "tool": tool, "rule": rule, "severity": severity,
            "file": f, "line": int(line or 0),
            "message": message, "clauseRaw": clause, "concernHint": concern,
        })

    # 档案与宪法一致性
    const_rel = profile.get("constitution", {}).get("file") or "constitution.md"
    const_path = root / const_rel
    if not const_path.exists():
        blocked.append(f"档案指向的宪法不存在：{const_rel}")
    else:
        import hashlib
        digest = hashlib.sha256(const_path.read_bytes()).hexdigest()
        want = profile.get("constitution", {}).get("sha256")
        if want and digest != want:
            blocked.append(
                f"宪法已变更（sha256 {digest[:8]} ≠ 档案 {want[:8]}），映射可能过期。"
                f"重跑 extract_clauses.py --check <档案> 看差异后更新档案")

    clauses = profile.get("clauses", [])
    need_arch = any("A" in (c.get("judge") or []) for c in clauses)

    targets = {
        "checkstyle": (root / "target" / "checkstyle-result.xml", parse_checkstyle),
        "pmd": (root / "target" / "pmd.xml", parse_pmd),
        "spotbugs": (root / "target" / "spotbugsXml.xml", parse_spotbugs),
    }
    if need_arch:
        targets["archunit"] = (root / "target" / "surefire-reports", parse_surefire)

    for name, (path, parser) in targets.items():
        try:
            if not path.exists():
                tool_status[name] = "未执行"
                blocked.append(f"缺少产物 {path.name}，{name} 未成功执行")
                continue
            before = len(items)
            parser(path, add)
            tool_status[name] = f"成功({len(items) - before})"
        except Exception as exc:  # noqa: BLE001
            tool_status[name] = "失败"
            blocked.append(f"{name} 产物解析失败: {exc}")

    policies = profile.get("scanPolicies") or {}
    scan_before = len(items)
    skipped = []
    for name, fn in SCANNERS.items():
        pol = policies.get(name)
        if not pol:
            skipped.append(name)
            continue
        if name == "commit" and not pol.get("enabled") and not args.with_commit:
            skipped.append(name)
            continue
        try:
            fn(root, add, pol)
        except Exception as exc:  # noqa: BLE001
            blocked.append(f"扫描 {name} 失败: {exc}")
            traceback.print_exc()
    tool_status["scan"] = f"成功({len(items) - scan_before})"
    if skipped:
        tool_status["scanSkipped"] = "未启用: " + ", ".join(skipped)

    # 结构用例的存在性由档案决定：有 A 类条款才要求，缺了就是"结构约束没人执行"
    if need_arch:
        test_root = root / "src" / "test"
        found = list(test_root.rglob("*ArchitectureTest.java")) if test_root.exists() else []
        if not found:
            add("scan", "archunit.exists", "error", "src/test", 0,
                "档案有 A 类条款，但找不到 *ArchitectureTest.java，结构约束无人执行")

    scope_mode, scope_files, scope_module = "all", [], ""
    if args.scope_file and Path(args.scope_file).exists():
        payload = json.loads(Path(args.scope_file).read_text(encoding="utf-8-sig"))
        scope_mode = payload.get("mode", "all")
        scope_files = [s.replace("\\", "/") for s in payload.get("files", [])]
        scope_module = payload.get("module", "") or ""

    def in_scope(file):
        f = file.replace("\\", "/")
        if scope_mode == "all":
            return True
        if scope_module:
            return f"/{scope_module}/" in f or f.startswith(scope_module)
        if not scope_files:
            return True
        return any(f.endswith(s) or s.endswith(f) for s in scope_files)

    # 覆盖率门禁：是否启用、阈值多少、分母含谁，全部来自档案
    coverage_pol = policies.get("coverage") or {}
    coverage_info = None
    if coverage_pol.get("enabled"):
        report_rel = coverage_pol.get("reportPath") or "target/site/jacoco/jacoco.xml"
        report = root / report_rel
        if not coverage_pol.get("exclude"):
            # 不传 concern 提示：让具体规则名解析到"分母范围"那条条款，而不是笼统落到阈值条款
            add("jacoco", "EXCLUDE", "error", "constitution-map.json", 0,
                "档案启用覆盖率但未声明 scanPolicies.coverage.exclude："
                "记录体与启动类会被算进分母，达标口径不可信")
        if not report.exists():
            tool_status["jacoco"] = "未执行"
            blocked.append(f"缺少产物 {report_rel}，覆盖率门禁无法判定")
        else:
            # 报告存在不等于报告管用：它可能是上一版代码测出来的。覆盖率一栏写"达标"
            # 而分子分母来自旧代码，是最难发现的一种假绿——数字好看，与本次改动无关。
            newest = newest_source_mtime(root)
            if newest and report.stat().st_mtime + 2 < newest:
                add("jacoco", "STALE", "error", report_rel, 0,
                    "覆盖率报告早于最新源码（报告 %s / 源码 %s）：统计的不是本次代码，"
                    "达标结论不成立。重跑 prepare-agent → test → report 后再审"
                    % (fmt_mtime(report.stat().st_mtime), fmt_mtime(newest)))
            try:
                rows, probs, applied = collect_jacoco(report, coverage_pol, scope_mode, scope_files)
                for rule, file, msg in probs:
                    add("jacoco", rule, "error", file, 0, msg)
                coverage_info = {
                    "report": report_rel,
                    "line": coverage_pol.get("line"),
                    "branch": coverage_pol.get("branch"),
                    # 写实际生效的范围，不是档案声明的期望值
                    "scope": applied,
                    "declaredScope": (coverage_pol.get("scope") or "changed").lower(),
                    "classes": rows,
                    "under": len(probs),
                }
                tool_status["jacoco"] = f"成功({len(rows)} 类)"
                if not rows:
                    coverage_info["note"] = "报告里没有可统计的业务类：全部被 exclude，或不在本次范围内"
            except Exception as exc:  # noqa: BLE001
                tool_status["jacoco"] = "失败"
                blocked.append(f"jacoco 产物解析失败: {exc}")
        # 覆盖率不能建立在失败用例上：单测挂了但行覆盖够高，是最危险的一种"达标"
        surefire_dir = root / "target" / "surefire-reports"
        if surefire_dir.exists():
            fails = count_test_failures(surefire_dir)
            if fails:
                add("jacoco", "TEST-FAILURE", "error", "target/surefire-reports", 0,
                    f"{len(fails)} 条单元测试未通过（首个：{fails[0]}）")

    unmapped_error_blocking = bool(profile.get("defaults", {}).get("unmappedErrorBlocking", True))
    for it in items:
        key = rule_key(it["tool"], it["rule"])
        resolved = [it["clauseRaw"]] if it.get("clauseRaw") \
            else index.resolve(key, it.get("concernHint", ""))
        it["clauses"] = dedup(resolved)
        it["clause"] = it["clauses"][0] if it["clauses"] else None
        meta = index.clauses.get(it["clause"], {}) if it["clause"] else {}
        it["level"] = meta.get("level", "")
        it["section"] = meta.get("section", "")

        if not in_scope(it["file"]) and it["file"] not in ("pom.xml", ".git"):
            it["category"] = "out-of-scope"
        elif it["level"] in ("MUST", "MUST_NOT"):
            it["category"] = "blocking"
        elif not it["clause"] and it["severity"] == "error" and unmapped_error_blocking:
            it["category"] = "blocking"
        elif it["clause"]:
            it["category"] = "warning"
        else:
            it["category"] = "unmapped"

    blocking = [i for i in items if i["category"] == "blocking"]
    warnings = [i for i in items if i["category"] == "warning"]
    unmapped = [i for i in items if i["category"] == "unmapped"]
    outscope = [i for i in items if i["category"] == "out-of-scope"]

    # 承接缺口：含 T 却没有任何规则能归到它；含 A 却没绑结构用例
    gaps_t, gaps_a = [], []
    for c in clauses:
        judge = c.get("judge") or []
        bound = index.resolve_bound(c["id"])
        if "T" in judge and not bound:
            gaps_t.append({"id": c["id"], "title": c.get("title", ""), "hint": c.get("hint", "")})
        if "A" in judge and not bound:
            gaps_a.append({"id": c["id"], "title": c.get("title", "")})

    status = "BLOCKED" if blocked else ("FAIL" if blocking else "PASS")

    # 上一轮的结论只用来写"阻断 8 → 0"，不影响本轮判定
    prev_info = {}
    if args.previous and Path(args.previous).exists():
        try:
            pv = json.loads(Path(args.previous).read_text(encoding="utf-8"))
            prev_info = {"status": pv.get("status"),
                         "blocking": (pv.get("summary") or {}).get("blocking")}
        except Exception:  # noqa: BLE001
            prev_info = {}

    # compile 由 review.py 作为 spotbugs 的前置执行，结果没有单独回传。
    # 不补这一行，报告会显示"6/7 成功"，让人以为有一项检查失败了。
    if "compile" not in tool_status and str(tool_status.get("spotbugs", "")).startswith("成功"):
        tool_status["compile"] = "成功（spotbugs 前置）"

    rel_files, rel_hit = collect_related(args.related)
    rel_ok, rel_bad = split_known(rel_hit, profile)

    payload = {
        "status": status,
        "stamp": args.stamp,
        "target": str(root),
        "profile": {
            "file": str(profile_path),
            "constitution": profile.get("constitution", {}),
            "clauseCount": len(clauses),
        },
        "scope": {"mode": scope_mode, "module": scope_module, "files": scope_files},
        "tools": tool_status,
        "coverage": coverage_info,
        "blocked": blocked,
        "summary": {"blocking": len(blocking), "warning": len(warnings),
                    "unmapped": len(unmapped), "outOfScope": len(outscope),
                    "gapT": len(gaps_t), "gapA": len(gaps_a)},
        "items": sorted(items, key=lambda i: (SEVERITY_ORDER.get(i["severity"], 9),
                                              i["file"], i["line"])),
        "reviewTargets": {
            "L": [c["id"] for c in clauses if "L" in (c.get("judge") or [])],
            "M": [c["id"] for c in clauses if "M" in (c.get("judge") or [])],
            # 未声明 judge 的条款既不进 L 也不进 M，报告里要单独交代，
            # 否则它就这样静默消失了。
            "unbound": [c["id"] for c in clauses
                    if not (c.get("judge") or []) and not judge_exempt(c)],
        },
        "related": {"files": rel_files, "clauses": rel_ok, "unknown": rel_bad},
        "gaps": {"T": gaps_t, "A": gaps_a},
        "clauses": index.clauses,
        "round": args.round or None,
        "previous": prev_info,
        "docs": [d.strip() for d in (args.docs or "").split(",") if d.strip()],
    }
    merge_lreview(payload, args.l_review, load_deviations(root))

    if args.out_json:
        Path(args.out_json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out_json).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    if args.out_md:
        Path(args.out_md).parent.mkdir(parents=True, exist_ok=True)
        render_md(payload, Path(args.out_md))
    print(f"[{status}] blocking={len(blocking)} warning={len(warnings)} "
          f"unmapped={len(unmapped)} gap(T)={len(gaps_t)}")
    return {"BLOCKED": 2, "FAIL": 1}.get(status, 0)


# ---------------------------------------------------------------- 报告渲染
#
# 报告的第一读者不是写代码的人，而是要用这份代码的人（前端、联调方、评审）。
# 所以版面按"结论 → 要处理什么 → 为什么"排，条款明细一律下沉到附录。
# 章节号只在附录出现，正文用"先看这里"，避免读者从"一、"开始逐节找重点。

# 检查器按可能影响结论的先后固定排列，不跟随 dict 插入顺序。
# 阶段列写明它是 mvn 阶段还是汇总阶段，防止把"最后解析的"误读成"最后执行的"。
TOOL_ROWS = (
    ("checkstyle", "mvn 阶段", "target/checkstyle-result.xml"),
    ("pmd", "mvn 阶段", "target/pmd.xml"),
    ("compile", "mvn 阶段", "target/classes"),
    ("spotbugs", "mvn 阶段", "target/spotbugsXml.xml"),
    ("jacoco", "mvn 阶段（prepare-agent → test → report）", "target/site/jacoco/jacoco.xml"),
    ("archunit", "mvn 阶段（test 过滤）", "target/surefire-reports"),
    ("scan", "汇总阶段（collect.py）", "—"),
)

WARN_INLINE_LIMIT = 20


def clause_key(cid):
    """条款号自然序：C-3 排在 C-145 前面。

    编号格式各项目不同（C-001 / R1 / 3.2），认不出的按字符串排在末尾，
    不做猜测——猜错会把顺序排成随机的。
    """
    m = re.match(r"^\s*([A-Za-z]*)[-_ ]?(\d+)\s*$", cid or "")
    if m:
        return (0, m.group(1).upper(), int(m.group(2)))
    return (1, (cid or "").upper(), 0)


def section_order(payload):
    """章节顺序取宪法里的出现顺序，而不是违规的命中顺序。"""
    order = {}
    for meta in (payload.get("clauses") or {}).values():
        s = (meta or {}).get("section") or ""
        order.setdefault(s, len(order))
    return order


def audience_of(item):
    """影响面推断：看文件位置与规则名。只作阅读引导，报告里标为推断。"""
    blob = ((item.get("file") or "") + " " + (item.get("rule") or "")).lower()
    tags = [name for name, keys in AUDIENCE_HINTS if any(k in blob for k in keys)]
    return "/".join(tags) if tags else "后端"


def audience_rank(tag):
    # "前端/数据"这种复合标签按最靠前的受众算，避免前端相关项被压到后面
    return min((AUDIENCE_RANK.get(t, 3) for t in tag.split("/")), default=3)


def clause_title(payload, cid):
    return ((payload.get("clauses") or {}).get(cid) or {}).get("title") or ""


def order_items(items, payload, sec):
    return sorted(items, key=lambda i: (
        audience_rank(audience_of(i)),
        sec.get(i.get("section") or "", 99),
        clause_key(i.get("clause")),
        i.get("file") or "", i.get("line") or 0,
    ))


def attention_row(idx, item, payload):
    cid = item.get("clause") or f"{item['tool']}/{item['rule']}"
    title = clause_title(payload, item.get("clause"))
    msg = (item.get("message") or "").replace("|", "\\|").replace("\n", " ").strip()
    # 条款要点在前、工具原文在后：读者先知道"违反了什么"，再决定要不要看细节
    text = f"{title}：{msg}" if title and title not in msg else msg
    if len(text) > 160:
        text = text[:157] + "…"
    loc = f"{item['file']}:{item['line']}" if item.get("line") else item.get("file") or "—"
    return f"| {idx} | {audience_of(item)} | {cid} | `{loc}` | {text} |"


def render_attention(lines, payload, sec):
    blocking = order_items([i for i in payload["items"] if i["category"] == "blocking"],
                           payload, sec)
    warnings = order_items([i for i in payload["items"] if i["category"] == "warning"],
                           payload, sec)

    lines.append("## 一、先看这里\n")
    lines.append("> 影响面由文件位置推断（前端 / 数据 / 运维 / 后端），只用于排阅读顺序，不是判定结论。\n")

    lines.append(f"### 1.1 必须处理（{len(blocking)}）\n")
    if not blocking:
        lines.append("无。\n")
    else:
        lines.append("| # | 影响 | 条款 | 位置 | 问题 |")
        lines.append("|---|---|---|---|---|")
        for n, i in enumerate(blocking, 1):
            lines.append(attention_row(n, i, payload))
        lines.append("")

    # 定点审查的"违反"不进 items（它不是工具报的），但同样必须先处理。
    # 放在 1.1 后面，避免读者看到"必须处理 0"就以为整份报告没事。
    l_clauses = (payload.get("lReview") or {}).get("clauses") or []
    l_bad = [r for r in l_clauses if r.get("verdict") == "违反"]
    l_hard = [r for r in l_bad if not r.get("registered")]
    l_reg = [r for r in l_bad if r.get("registered")]
    for group, head, cols in (
            (l_hard, "定点审查发现的违反", ("| # | 条款 | 证据 | 说明 |", "|---|---|---|---|")),
            (l_reg, "已登记的偏差（spec §1.2 有登记，本轮不改）",
             ("| # | 条款 | 证据 | 处理 |", "|---|---|---|---|"))):
        if not group:
            continue
        lines.append(f"**{head}（{len(group)} 条）**\n")
        lines.append(cols[0])
        lines.append(cols[1])
        for n, r in enumerate(sorted(group, key=lambda r: clause_key(r.get("id"))), 1):
            ev = str(r.get("evidence") or "—").replace("|", "\\|")
            note = str(r.get("note") or "").replace("|", "\\|")
            if group is l_reg:
                note = ("已接受，回 spec §1.2 复核登记是否仍有效；"
                        "规模或前提变化时须另立变更").replace("|", "\\|")
            lines.append(f"| {n} | {r.get('id')} | `{ev}` | {note} |")
        lines.append("")

    lines.append(f"### 1.2 建议处理（{len(warnings)}）\n")
    if not warnings:
        lines.append("无。\n")
    else:
        lines.append("| # | 影响 | 条款 | 位置 | 问题 |")
        lines.append("|---|---|---|---|---|")
        for n, i in enumerate(warnings[:WARN_INLINE_LIMIT], 1):
            lines.append(attention_row(n, i, payload))
        if len(warnings) > WARN_INLINE_LIMIT:
            lines.append(f"\n> 其余 {len(warnings) - WARN_INLINE_LIMIT} 条见附录 B。\n")
        lines.append("")

    # 未完成项：不影响"代码对不对"，但影响"这份结论能不能当依据"，必须明说。
    # M 类不列在这里——它按分工本来就不由本阶段判定，混进"无法自动判定"
    # 会让真正缺的 L 审查被淹没。M 的清单在附录 E，只作评审时点名用。
    l_all = payload.get("reviewTargets", {}).get("L") or []
    gaps = payload.get("gaps") or {}
    gap_t, gap_a = gaps.get("T") or [], gaps.get("A") or []
    rel = set((payload.get("related") or {}).get("clauses") or [])
    stray = list((payload.get("related") or {}).get("unknown") or [])
    todo = []

    # 「不适用」不计入已审：它是"本次没碰这条"，不是"看过了、符合"。
    # 混在一起算，未审条数会虚低，读者以为快审完了。
    na_ids = {r.get("id") for r in l_clauses if r.get("verdict") == "不适用"}
    judged = {r.get("id") for r in l_clauses
              if r.get("verdict") in ("符合", "违反", "无法判定")}
    applicable = [c for c in l_all if c not in na_ids]
    pending = [c for c in applicable if c not in judged]

    l_unknown = len([r for r in l_clauses if r.get("verdict") == "无法判定"])
    if l_unknown:
        todo.append(f"- 定点审查有 {l_unknown} 条判为「无法判定」，需补信息后重审（附录 D）")
    if stray:
        todo.append(f"- spec / test 引用了档案中不存在的条款：{', '.join(stray)}"
                    f"—— 引用无效，「先审这批」的排序已失去依据")
    elif l_all and not rel:
        # 引用为空不等于「没有相关条款」，而是「没人做过取舍」。这时附录 D 会按宪法
        # 章节顺序列出全部待审，看着整齐，实际最先审到的是最容易判的技术栈章。
        todo.append("- 本次没有取单依据：spec / test 未引用任何条款"
                    "（spec 缺 §1.1「本次涉及条款」），附录 D 按宪法章节顺序排列，"
                    "先审哪批由读者自行判断")
    if pending:
        # 「已审」按附录 D 的表格行数算（含不适用），不再只算适用的。
        # 只算适用的话，102 条里真正落在表格上的 10 条会被写成 8 条，
        # 读者拿报告跟附录 D 对不上，会以为丢了两条。
        done_all = len(l_all) - len(pending)
        na_part = (f"（其中不适用 {len(na_ids)} 条，依据见附录 D）"
                   if na_ids else "")
        line = (f"- L 类语义条款：共 {len(l_all)} 条，本次适用 {len(applicable)} 条，"
                f"已审 {done_all} 条{na_part}，"
                f"**未审 {len(pending)} 条**（附录 D）")
        hot = [c for c in pending if c in rel]
        if hot:
            line += f"；其中 {len(hot)} 条被本次 spec / test 引用，建议先审这批"
        todo.append(line)
    if gap_t or gap_a:
        todo.append(f"- 承接缺口：T 类 {len(gap_t)} 条没有工具管，A 类 {len(gap_a)} 条没有结构用例（附录 F）")

    lines.append("### 1.3 尚未有结论\n")
    if not todo:
        lines.append("无。机器可判的条款已全部覆盖。\n")
    else:
        lines.append("> 结论段的判定只覆盖已核对的部分，以下项本轮还没有结论。\n")
        lines.extend(todo)
        lines.append("")


def load_deviations(root):
    """读 spec §1.2「与宪法的偏差」，返回已登记的条款号集合。

    审查侧此前不读这份登记，于是"已登记、已接受、但确实违反"的 MUST 条款
    卡在四态之间：判「符合」是假结论，判「违反」会把 PASS 打回 FAIL——等于
    用一次已作出的决定换一条已登记的偏差。结果是不判，条款挂在 1.3 里。
    读进来之后，「违反 · 已登记」有落点：记违反，但不阻断，且常驻报告。
    """
    found = set()
    # 只读最近修改的那一份。偏差是单次变更的登记，跨变更继承会让上一次登记过的
    # 条款替这一次放行——而这次可能根本没碰它。
    specs = sorted((Path(root).resolve() / ".aac").glob("*/spec.md"),
                   key=lambda p: p.stat().st_mtime, reverse=True)
    for spec in specs[:1]:
        try:
            text = spec.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        body, in_sec = [], False
        for line in text.splitlines():
            if re.match(r"^#{2,4}\s*[\d.]*\s*与宪法的偏差", line):
                in_sec = True
                continue
            if in_sec and re.match(r"^#{2,3}\s", line):
                break
            if in_sec:
                body.append(line)
        # 只认表格行：§1.2 的登记方式是表，叙述段里提到编号不算登记
        for line in body:
            if line.strip().startswith("|"):
                found.update(REF_RE.findall(line))
    return found


def merge_lreview(payload, path, deviations=None):
    """把 L 类定点审查结果并回 payload。

    定点审查只能由模型做，但不能由模型直接改 md——那样 md 与 json 会各说各话
    （实测出现过 md 有 65 条判定、json 里一条都没有）。所以判定一律走
    「模型产出 JSON → 本函数回填 → 一次渲染出两份」，保证同源。

    回填同时重判结论：语义违反是脚本看不见的，PASS 不能因为脚本没报错就留着。
    """
    if not path:
        return 0
    p = Path(path)
    if not p.exists():
        print(f"[WARN] L 审查文件不存在，跳过回填：{path}", file=sys.stderr)
        return 0

    # utf-8-sig：Windows 下用 PowerShell / 记事本写出的 JSON 常带 BOM，
    # 按 utf-8 读会在第一个字符就抛 JSONDecodeError
    raw = json.loads(p.read_text(encoding="utf-8-sig"))
    rows = raw.get("clauses") if isinstance(raw, dict) else raw
    if not isinstance(rows, list):
        raise ValueError("L 审查文件应为 {clauses: [...]} 或直接是数组")

    ok = ("符合", "违反", "不适用", "无法判定")
    known = set((payload.get("clauses") or {}).keys())
    clean, dropped = [], []
    for r in rows:
        cid, verdict = r.get("id"), r.get("verdict")
        if not cid or verdict not in ok:
            continue
        # 审查者手写的条款号同样可能错。不校验就并进来，报告会把结论记到
        # 一条不相干的条款上——比不审更糟。
        if known and cid not in known:
            dropped.append(cid)
            continue
        ev = str(r.get("evidence") or "").strip()
        note = str(r.get("note") or "").strip()
        # 「不适用」是判定，不是免审。没有依据就退回「无法判定」——
        # 否则它会变成清空欠账的捷径：102 条各写一句"不适用"就全审完了。
        if verdict == "不适用" and not ev:
            verdict = "无法判定"
            note = (note + " [不适用缺依据，已退回无法判定]").strip()
        # 违反仍记违反。已登记只改变处置，不改变事实——把它记成「符合」
        # 会让下一轮读者以为这条已经满足，于是没人再回来看它。
        registered = verdict == "违反" and cid in deviations
        clean.append({"id": cid, "verdict": verdict, "evidence": ev, "note": note,
                      "registered": bool(registered)})
    if dropped:
        print(f"[WARN] L 审查里有档案中不存在的条款，已忽略："
              f"{', '.join(sorted(set(dropped)))}", file=sys.stderr)
    payload["lReview"] = {"clauses": clean}

    # MUST / MUST_NOT 的语义违反必须改判 FAIL，否则报告会出现"结论 PASS、正文有违反"。
    # 已在 spec §1.2 登记的偏差除外：那条已经由需求方确认接受，改判等于把决定推翻。
    must_ids = {cid for cid, meta in (payload.get("clauses") or {}).items()
                if str((meta or {}).get("level", "")).upper() in ("MUST", "MUST_NOT")}
    if any(r["verdict"] == "违反" and r["id"] in must_ids and not r.get("registered")
           for r in clean):
        if payload.get("status") == "PASS":
            payload["status"] = "FAIL"
    summ = payload.setdefault("summary", {})
    summ["lViolation"] = len([r for r in clean
                              if r["verdict"] == "违反" and not r.get("registered")])
    summ["lRegistered"] = len([r for r in clean if r.get("registered")])
    summ["lNotApplied"] = len([r for r in clean if r["verdict"] == "不适用"])
    summ["lUnknown"] = len([r for r in clean if r["verdict"] == "无法判定"])
    return len(clean)


def render_gate(lines, payload, tool_failed):
    s, cov = payload["summary"], payload.get("coverage")
    lines.append("### 1.4 门禁数据\n")
    lines.append("| 项 | 结果 |")
    lines.append("|---|---|")

    if cov is None:
        lines.append("| 覆盖率 | 未启用（档案未声明 `scanPolicies.coverage`，**不算通过**） |")
    else:
        rows = cov.get("classes") or []
        hit = sum(r["lineHit"] for r in rows)
        tot = sum(r["lineTotal"] for r in rows)
        bhit = sum(r["branchHit"] for r in rows)
        btot = sum(r["branchTotal"] for r in rows)
        line_txt = f"{hit * 100.0 / tot:.1f}%" if tot else "—"
        branch_txt = f"{bhit * 100.0 / btot:.1f}%" if btot else "—"
        verdict = "达标" if not cov.get("under") else f"**不达标 {cov['under']} 项**"
        lines.append(f"| 覆盖率（{len(rows)} 个业务类） | 行 {line_txt}（阈值 {cov.get('line')}%）· "
                     f"分支 {branch_txt}（阈值 {cov.get('branch')}%）→ {verdict} |")
        if cov.get("note"):
            lines.append(f"| 覆盖率备注 | {cov['note']} |")

    ok = sum(1 for k, _s, _a in TOOL_ROWS if str(payload["tools"].get(k, "")).startswith("成功"))
    lines.append(f"| 检查器 | {ok}/{len(TOOL_ROWS)} 成功"
                 + ("（未跑成的项见附录「执行状态」，本轮结论为 BLOCKED）" if tool_failed else "") + " |")
    lines.append(f"| 计数 | 阻断 {s['blocking']} · 建议 {s['warning']} · "
                 f"未分类 {s['unmapped']} · 范围外 {s['outOfScope']} · "
                 f"承接缺口 T{s['gapT']} A{s['gapA']} |")
    if payload.get("blocked"):
        lines.append(f"| 前置阻断 | {len(payload['blocked'])} 条（见下方） |")
    lines.append("")


def find_it_run(payload):
    """从相关文档定位变更目录，读 `qa/run.json`。

    报告是整条链的最后一份产物，读者拿它决定能不能合入。而「集成测试验没验过需求」
    这件事只写在 `qa/run.json` 里——不读进来，报告就只能说代码合规，说不了测试可信。
    """
    for f in (payload.get("related") or {}).get("files") or []:
        p = Path(f)
        if p.name != "test.md":
            continue
        run = p.parent / "qa" / "run.json"
        if not run.exists():
            return {"state": "missing", "path": str(run)}
        try:
            data = json.loads(run.read_text(encoding="utf-8-sig"))
        except Exception as e:  # noqa: BLE001
            return {"state": "unreadable", "path": str(run), "error": str(e)}
        data["state"] = "ok"
        return data
    return None


def render_it_review(lines, payload):
    it = find_it_run(payload)
    lines.append("### 1.5 集成测试验收\n")
    if it is None:
        lines.append("> 未提供 `test.md`，定位不到变更目录下的 `qa/run.json`，本节无内容。\n")
        return
    if it.get("state") == "missing":
        lines.append("> **未提供**：变更目录下没有 `qa/run.json`，本轮没有「测试是否验过需求」的依据。")
        lines.append("> 集成测试未经 `aac-it-review` 验收时，上方 `PASS` 只覆盖代码层面的合规性。\n")
        return
    if it.get("state") == "unreadable":
        lines.append(f"> **无法解析** `qa/run.json`：{it.get('error')}\n")
        return

    blockers = it.get("blockers") or []
    lines.append("| 项 | 结果 |")
    lines.append("|---|---|")
    lines.append(f"| 对账 | {it.get('verdict')} · 第 {it.get('round')} 轮 · "
                 f"{it.get('total')} 条用例 · 阻断项 {len(blockers)} |")
    manual = it.get("manual") or {}
    if manual:
        samples = manual.get("samples") or []
        names = "、".join(str(s.get("tc")) for s in samples)
        lines.append(f"| 抽样 | {len(samples)} 条：{names} |")
        cp = manual.get("counterProof") or {}
        red = "已变红" if cp.get("red") is True else "**未变红**"
        kept = "已恢复" if cp.get("restored") is True else "**未恢复**"
        lines.append(f"| 反证 | {cp.get('tc') or '未记'} · {red} · {kept} |")
    else:
        lines.append("| 抽样 / 反证 | **未留痕**（`qa/manual-review.json` 不存在，或未随对账一起写入） |")
    lines.append("")


BLOCKED_ADVICE = (
    (r"缺少产物 ([\w.\-]+)，(\w+) 未成功执行",
     "检查工具 {1} 没产出报告",
     "让开发在工程根执行一次 mvn verify，然后重跑本技能。工具没跑起来时，"
     "它负责的那几条规定这一轮没有任何证据。"),
    (r"宪法已变更",
     "公司规定改过了，但登记表还是旧的",
     "现在判出来的结果可能依据的是旧版规定。让维护规定的人核对差异、更新登记表后再审。"),
    (r"档案指向的宪法不存在",
     "登记表里写的公司规定文件找不到",
     "确认 constitution.md 是否被改名或移走；改回原路径，或更新登记表里的路径。"),
    (r"档案缺失|缺少评审档案",
     "工程没有登记表，不知道这家公司的规定有哪些",
     "先做一次接入：把宪法条款逐条登记到 constitution-map.json。没有登记表，"
     "审查只能给人判，机器一条都查不了。"),
    (r"覆盖率",
     "这次没有可用的覆盖率数据",
     "让开发跑一次带测试的构建（mvn verify），等覆盖率报告生成后再审。"),
    (r"解析失败",
     "工具的报告文件读不出来，可能只写了一半",
     "重新跑一次构建让报告完整生成；反复失败就先把这份报告删掉重跑。"),
)


def explain_blocked(text):
    """把前置阻断翻成（发生了什么, 该谁做什么）。技术原文仍保留在报告里。"""
    for pat, what, who in BLOCKED_ADVICE:
        m = re.search(pat, text)
        if m:
            return what.format(*m.groups(), ""), who
    return "审查需要的一份材料没到位", "按下面的技术细节补齐后重跑"


def render_action(lines, payload):
    """第一屏之后紧跟「你现在要做什么」。

    报告的第一读者常常不做后端：他们只需要知道三件事——要不要改代码、
    谁去改、不改会怎样。条款编号与文件行号在附录里，不在这一段。
    """
    st = payload["status"]
    s = payload["summary"]
    lr = (payload.get("lReview") or {}).get("clauses") or []
    l_total = len(payload.get("reviewTargets", {}).get("L") or [])
    m_total = len(payload.get("reviewTargets", {}).get("M") or [])
    l_done = len(lr)
    registered = [c for c in lr if c.get("registered")]
    gaps = payload.get("gaps") or {}
    gap_n = len(gaps.get("T") or []) + len(gaps.get("A") or [])

    lines.append("## 你现在要做什么\n")

    if st == "BLOCKED":
        lines.append("**这不是代码质量问题。** 检查没跑成，所以这一轮既不能说通过，"
                     "也不能说有问题——报告里没有任何可用的判断。\n")
        for b in (payload.get("blocked") or []):
            what, who = explain_blocked(b)
            lines.append(f"- **{what}**  \n  {who}  \n  <sub>技术细节：{b}</sub>")
        lines.append("\n补齐后重跑本技能即可，不需要改代码。\n")
        return

    if st == "FAIL":
        aud = {}
        for i in payload["items"]:
            if i["category"] == "blocking":
                for tag in audience_of(i).split("/"):
                    aud[tag] = aud.get(tag, 0) + 1
        if aud:
            face = " / ".join(f"{k} {v}" for k, v in sorted(aud.items(), key=lambda kv: -kv[1]))
            lines.append(f"**需要有人改代码。** 共 {s['blocking']} 处，按文件位置粗分：{face}"
                         f"（影响面是推断，只用于安排先后）。\n")
        else:
            lines.append(f"**需要有人改代码。** 共 {s['blocking']} 处。\n")
        lines.append("- 每处「违反了什么规定 + 在哪个文件」，见 **附录 A**；"
                     "规定的原文在 `constitution.md`，附录按章节排，可以直接对过去")
        lines.append("- 改完重跑本技能。改动若碰到业务逻辑、SQL、接口返回，"
                     "**先重跑 `aac-it-review` 再重跑本技能**——否则测试结论是旧代码的，等于没验")
        lines.append("- 如果某条其实是规定写得不对（与架构文档冲突、判不了、过严），"
                     "不要改代码迁就：走「规则要改的时候」那一节，由你拍板改规定\n")
        return

    # PASS
    todo = []
    if l_total > l_done:
        todo.append(f"**还有 {l_total - l_done} 条规定没人读过**（共 {l_total} 条）："
                    f"这类规定机器查不出来，只能人读代码判断。两条路选一条——"
                    f"让人补读一轮（报告 1.3 列了是哪几条），"
                    f"或者在交接里写明「只验了机器能查的部分」")
    if registered:
        ids = "、".join(c["id"] for c in registered[:6])
        todo.append(f"**{len(registered)} 处是有意为之的偏离**（{ids}）：代码确实不符合规定，"
                    f"设计里已经签字接受。不用改代码，但规模或前提变了要重新评估")
    if m_total:
        todo.append(f"**{m_total} 条规定只能由人判断**（流程、命名习惯这类）："
                    f"技能不收集结论，需要评审会点名确认")
    if gap_n:
        todo.append(f"**{gap_n} 条规定目前没人负责检查**：不是这次的问题，"
                    f"是工程缺检查手段，补上之后每轮会自动少")

    if todo:
        lines.append("**不需要改代码。** 但下面这些不等于「已通过」，是还没人处理：\n")
        lines += [f"- {t}" for t in todo]
    else:
        lines.append("**没有遗留事项**，本轮检查与人工判断都已完成。\n")

    lines.append("- 合入前还有一步不在这份报告里：把本次变更记进 "
                 "`.aac/engineering/changes.md`（改了什么、动了哪些规定、什么时候合入）。"
                 "漏了它，下次变更没人知道上一次动过什么。\n")


def render_md(payload, path):
    lines = []
    st = payload["status"]
    sec = section_order(payload)
    prof, sc = payload["profile"], payload["scope"]
    tool_failed = any(not str(v).startswith("成功")
                      for k, v in payload["tools"].items() if k != "scanSkipped")

    verdict_text = {
        "PASS": "可以进入下一阶段。",
        "FAIL": f"有 {payload['summary']['blocking']} 处代码不符合公司规定，必须先改，改完重跑。",
        "BLOCKED": "本轮没有结论：检查工具没跑起来，不是代码的问题。补齐材料后重跑。",
    }.get(st, st)

    # 语义审查没做完时，PASS 只能覆盖机器可判的部分。这一句放在结论下面，
    # 是因为很多人只读第一屏——1.3 写了的，第一屏也要写。
    _l_total = len(payload.get("reviewTargets", {}).get("L") or [])
    _l_done = len((payload.get("lReview") or {}).get("clauses") or [])
    if st == "PASS" and _l_total and _l_done < _l_total:
        # 写成"10/102 未完成"会被读成"102 条里还差 10 条"，意思正好反了。
        verdict_text = (verdict_text.rstrip("。")
                        + f"（仅机器可判部分；语义审查已完成 {_l_done} 条 / 共 {_l_total} 条，"
                          f"余 {_l_total - _l_done} 条见 1.3）。")

    scope_text = sc["mode"] + (f" / {sc['module']}" if sc["module"] else "")
    if sc["mode"] == "diff":
        scope_text += f" / {len(sc['files'])} 个变更文件"

    lines.append("# 代码审查报告\n")
    lines.append(f"## 结论：{st}\n")
    lines.append(f"**{verdict_text}**\n")

    # 轮次与上一轮对比：多轮报告并排躺在目录里时，第一句就要能回答
    # "这是第几次、比上次好了还是差了"，否则读者只能靠文件名猜。
    rnd = payload.get("round")
    prev = payload.get("previous") or {}
    basis = (f"{prof['constitution'].get('file', 'constitution.md')}"
             f"（{prof['clauseCount']} 条）")
    if rnd:
        head = f"第 {rnd} 轮"
        if prev.get("status"):
            head += (f"（上一轮 {prev['status']}，阻断 {prev.get('blocking', '?')} "
                     f"→ {payload['summary']['blocking']}）")
        lines.append(f"**{head}** · 范围 {scope_text} · 基准 {basis} · {payload['stamp']}\n")
    else:
        lines.append(f"**范围 {scope_text} · 基准 {basis} · {payload['stamp']}**\n")

    lines.append(f"<sub>目标：{payload['target']} · 档案：{prof['file']}"
                 f" · 宪法 sha256 {str(prof['constitution'].get('sha256'))[:8]}</sub>\n")

    docs = payload.get("docs") or []
    if docs:
        lines.append("相关文档：" + " · ".join(f"`{d}`" for d in docs) + "\n")

    render_action(lines, payload)
    render_attention(lines, payload, sec)
    render_gate(lines, payload, tool_failed)
    render_it_review(lines, payload)

    lines.append("## 二、检查器执行状态\n")
    lines.append("| 检查器 | 阶段 | 结果 | 产物 |")
    lines.append("|---|---|---|---|")
    for name, stage, artifact in TOOL_ROWS:
        lines.append(f"| {name} | {stage} | {payload['tools'].get(name, '未执行')} | {artifact} |")
    if payload["tools"].get("scanSkipped"):
        lines.append(f"\n> {payload['tools']['scanSkipped']}（档案未声明对应策略，不是通过）")
    lines.append("")

    lines.append("## 附录 A 阻断项明细（MUST / MUST_NOT）\n")
    blocking = [i for i in payload["items"] if i["category"] == "blocking"]
    if not blocking:
        lines.append("无\n")
    else:
        groups = {}
        for i in blocking:
            groups.setdefault(i.get("section") or "未分章", []).append(i)
        # 章节跟宪法顺序，组内按条款号自然序：读者按编号就能对上宪法，不用在报告里找
        for section, group in sorted(groups.items(), key=lambda kv: sec.get(kv[0], 99)):
            group = sorted(group, key=lambda i: (clause_key(i.get("clause")),
                                                 i.get("file") or "", i.get("line") or 0))
            lines.append(f"### {section}\n")
            lines.append("| 条款 | 位置 | 证据 |")
            lines.append("|---|---|---|")
            # 同一处违规常被多个工具同时命中（Checkstyle + PMD），逐条列会把报告撑成重复行。
            # 按 条款+位置 合并，工具名并进证据列，明细仍完整保留在 JSON。
            merged = {}
            for i in group:
                k = (i["clause"] or f"{i['tool']}/{i['rule']}", i["file"], i["line"])
                slot = merged.setdefault(k, {"tools": [], "msgs": []})
                if i["tool"] not in slot["tools"]:
                    slot["tools"].append(i["tool"])
                msg = i["message"].replace("|", "\\|").replace("\n", " ").strip()
                if msg and msg not in slot["msgs"]:
                    slot["msgs"].append(msg)
            for (tag, file, line), slot in list(merged.items())[:200]:
                loc = f"{file}:{line}" if line else file
                ev = "；".join(slot["msgs"])[:220]
                lines.append(f"| {tag} | {loc} | [{'/'.join(slot['tools'])}] {ev} |")
            lines.append("")

    lines.append("## 附录 B 警告项\n")
    warnings = [i for i in payload["items"] if i["category"] == "warning"]
    if not warnings:
        lines.append("无\n")
    else:
        lines.append("| 条款 | 位置 | 提示 |")
        lines.append("|---|---|---|")
        for i in warnings[:200]:
            loc = f"{i['file']}:{i['line']}" if i["line"] else i["file"]
            msg = i["message"].replace("|", "\\|").replace("\n", " ")[:200]
            lines.append(f"| {i['clause'] or '-'} | {loc} | {msg} |")
        lines.append("")

    unmapped = [i for i in payload["items"] if i["category"] == "unmapped"]
    lines.append("## 附录 C 未分类告警\n")
    if not unmapped:
        lines.append("无\n")
    else:
        # 按规则聚合：逐条列会把报告撑成噪音墙，聚合后按条数排优先级
        agg = {}
        for i in unmapped:
            key = (i["tool"], i["rule"])
            entry = agg.setdefault(key, {"count": 0, "files": set(), "samples": []})
            entry["count"] += 1
            entry["files"].add(i["file"])
            if len(entry["samples"]) < 3:
                loc = f"{i['file']}:{i['line']}" if i["line"] else i["file"]
                entry["samples"].append(loc)
        lines.append("工具报了但档案里没有条款承接，按条数聚合（不阻断）。"
                     "处置二选一：规则删掉，或档案补映射。\n")
        lines.append("| 工具 | 规则 | 条数 | 文件数 | 示例位置 |")
        lines.append("|---|---|---|---|---|")
        for (tool, rule), entry in sorted(
                agg.items(), key=lambda kv: (kv[0][0], -kv[1]["count"], kv[0][1])):
            sample = "<br>".join(s.replace("|", "\\|") for s in entry["samples"])
            lines.append(f"| {tool} | {rule} | {entry['count']} | {len(entry['files'])} | {sample} |")
        lines.append("")

    lines.append("## 附录 D 定点审查（L 类条款）\n")
    l_all = payload.get("reviewTargets", {}).get("L") or []
    l_rows = (payload.get("lReview") or {}).get("clauses") or []
    rel = set((payload.get("related") or {}).get("clauses") or [])
    stray = list((payload.get("related") or {}).get("unknown") or [])

    na_ids = {r.get("id") for r in l_rows if r.get("verdict") == "不适用"}
    judged = {r.get("id") for r in l_rows
              if r.get("verdict") in ("符合", "违反", "无法判定")}
    pending = [c for c in l_all if c not in na_ids and c not in judged]

    if stray:
        lines.append(f"> **引用错误**：spec / test 里出现档案中不存在的条款号 "
                     f"{'、'.join(stray)}。这些引用不参与排序，先修正再按本附录取单。\n")

    if not l_rows:
        # 留空会被读成"都符合"。没做就是没做，必须写明，并说清 PASS 的边界。
        lines.append(f"> **未审查**：本轮有 {len(l_all)} 条 L 类条款需要语义审查，目前没有结论。")
        lines.append(f"> 上方的 `{payload['status']}` 只代表机器可判的部分，"
                     f"不代表这 {len(l_all)} 条已经符合。\n")
    else:
        bad = [r for r in l_rows if r.get("verdict") not in ("符合", "不适用")]
        na_part = (f"（其中不适用 {len(na_ids)} 条，须写明本次为何没碰这条）"
                   if na_ids else "")
        lines.append(f"> 已审 {len(judged) + len(na_ids)} 条{na_part}，"
                     f"待审 {len(pending)} 条。"
                     f"其中需处理 {len(bad)} 条（违反 / 无法判定）。"
                     f"每条都带 `文件:行` 证据；没有证据的『符合』不成立。\n")
        lines.append("| 条款 | 结论 | 证据 | 说明 |")
        lines.append("|---|---|---|---|")
        for r in sorted(l_rows, key=lambda r: clause_key(r.get("id"))):
            ev = str(r.get("evidence") or "—").replace("|", "\\|")
            note = str(r.get("note") or "").replace("|", "\\|")
            lines.append(f"| {r.get('id')} | {r.get('verdict')} | `{ev}` | {note} |")
        lines.append("")

    if pending:
        hot = [c for c in pending if c in rel]
        rest = [c for c in pending if c not in rel]
        lines.append(f"**待审（{len(pending)} 条）**\n")
        if hot:
            lines.append(f"本次 spec / test 引用（{len(hot)} 条，先审这批）："
                         + "、".join(hot) + "\n")
        if rest:
            lines.append(f"其余（{len(rest)} 条）：" + "、".join(rest) + "\n")

    lines.append("## 附录 E 人工确认清单（M 类条款）\n")
    # M 类按分工就该由人在评审时点名，本技能不提供判定入口，也不收集结论。
    # 写清这一点，读者才不会等一个永远不会出现的机器结论。
    lines.append("> 以下条款不在本阶段判定，评审时逐条点名。本报告不收集其结论。\n")
    if not payload["reviewTargets"]["M"]:
        lines.append("无\n")
    else:
        for c in payload["reviewTargets"]["M"]:
            meta = payload["clauses"].get(c, {})
            lines.append(f"- [ ] {c} {meta.get('title', '')}")
        lines.append("")

    lines.append("## 附录 F 承接缺口\n")
    gaps = payload["gaps"]
    if not gaps["T"] and not gaps["A"]:
        lines.append("无。所有标为 T / A 的条款都有手段在管。\n")
    else:
        lines.append("这些条款被标为机器可判，但没有规则或结构用例归到它。"
                     "要么补手段，要么改判为 L / M，不允许静默留着。\n")
        if gaps["T"]:
            lines.append("**T 类无工具承接**\n")
            lines.append("| 条款 | 条款要点 | 档案给的审查提示 |")
            lines.append("|---|---|---|")
            for g in gaps["T"]:
                lines.append(f"| {g['id']} | {g['title'][:60]} | {g['hint'] or '—'} |")
            lines.append("")
        if gaps["A"]:
            lines.append("**A 类未绑结构用例**\n")
            for g in gaps["A"]:
                lines.append(f"- {g['id']} {g['title'][:60]}")
            lines.append("")

    unbound = payload.get("reviewTargets", {}).get("unbound") or []
    if unbound:
        lines.append(f"**未声明判定手段**（{len(unbound)} 条）："
                     f"{'、'.join(unbound)}。不进 L / M 清单，也不参与核查；"
                     f"若非约束条款，请在档案里写明，避免与漏写混淆。\n")

    # 覆盖率逐类数字是"查证用"的，不是"阅读用"的：前排只留汇总，明细沉到最后
    cov = payload.get("coverage")
    if cov is not None:
        lines.append("## 附录 G 覆盖率明细\n")
        lines.append(f"阈值（档案声明）：行 {cov.get('line')}% / 分支 {cov.get('branch')}%，"
                     f"统计范围 {cov.get('scope')}；不达标 {cov.get('under')} 项\n")
        if cov.get("declaredScope") and cov["declaredScope"] != cov["scope"]:
            lines.append("> 档案声明按变更范围统计，但没有变更文件清单，已退化为全量判定\n")
        if cov.get("classes"):
            lines.append("| 类 | 行覆盖 | 分支覆盖 |")
            lines.append("|---|---|---|")
            # 按行覆盖率从低到高：最该补的排最前
            for r in sorted(cov["classes"], key=lambda x: x["line"]):
                bp = "—" if r["branch"] is None else f"{r['branch']}%"
                lines.append(f"| {r['class']} | {r['line']}%（{r['lineHit']}/{r['lineTotal']}）"
                             f" | {bp} |")
            lines.append("")

    # 显式写 CRLF：报告的主要读者在 Windows，LF-only 在部分编辑器里会整篇挤成一行
    with open(path, "w", encoding="utf-8", newline="\r\n") as fh:
        fh.write("\n".join(lines))


if __name__ == "__main__":
    sys.exit(main())
