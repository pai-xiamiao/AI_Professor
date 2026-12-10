#!/usr/bin/env python3
"""aac-code-review 编排器。

它只做三件事，判断不在这里：
  1. 把四项检查器按正确顺序跑起来（其中一步无法用命令行参数完成，见 new_review_pom）
  2. 校验每项真的产出了报告（退出码 0 不等于检查跑了）
  3. 把工具原始输出交给 collect.py 归条款、出报告

退出码：0=PASS 1=FAIL 2=BLOCKED

为什么不把这些插件直接写进工程 pom.xml：
  - 技能不改被审工程，写进 pom 就是改工程；
  - PMD 规则集在技能目录里，写进 pom 只能用绝对路径（换机器失效）或复制一份（两份分叉）；
  - pom 里 failOnViolation 只能是真或假，拿不到"跑了但不阻断构建"这个中间态。
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# 版本集中维护，与 references/tooling.md 的表格对应
CS_PLUGIN = "3.6.0"
PMD_PLUGIN = "3.26.0"
SB_PLUGIN = "4.8.6.6"
# JaCoCo 0.8.11 以下无法分析 Java 21 字节码
JACOCO_PLUGIN = "0.8.13"
# PMD 7.7.0（插件默认）缺少规则集用到的 6 条规则，必须覆盖
PMD_ENGINE = "7.17.0"

# 与 collect.py 的 TOOL_ROWS 对应，改一处要同步另一处
ARTIFACTS = {
    "checkstyle": "target/checkstyle-result.xml",
    "pmd": "target/pmd.xml",
    "compile": "target/classes",
    "spotbugs": "target/spotbugsXml.xml",
    "jacoco": "target/site/jacoco/jacoco.xml",
    "archunit": "target/surefire-reports",
}

SKILL_ROOT = Path(__file__).resolve().parent.parent
CONFIG_DIR = SKILL_ROOT / "config"
COLLECT_PY = Path(__file__).resolve().parent / "collect.py"


def say(msg="", color=""):
    print(msg, flush=True)


def find_mvn(target):
    """优先用 PATH 上的 mvn；mvnw 首次运行要下载整套发行版，审查场景不值得等。"""
    mvn = shutil.which("mvn")
    if mvn:
        return mvn
    for name in ("mvnw.cmd", "mvnw"):
        p = target / name
        if p.exists():
            return str(p)
    return None


def sha256_of(path):
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def check_prerequisites(target, profile_path):
    """只查"跑不起来"和"跑出来也无意义"两类。某条条款该怎么判、报告怎么写，不在脚本里决定。"""
    blocked = []
    if not (target / "pom.xml").exists():
        blocked.append("缺少 pom.xml（本技能只支持 Maven）")

    for name in ("checkstyle.xml", "pmd.xml", "spotbugs-exclude.xml", "rule-registry.json"):
        if not (CONFIG_DIR / name).exists():
            blocked.append(f"技能规则文件缺失 config/{name}")

    profile = None
    if not profile_path.exists():
        blocked.append(
            f"缺少评审档案 {profile_path}。生成方式见 references/constitution-mapping.md："
            "抽条款 → 判 T/A/L/M → 绑手段"
        )
    else:
        try:
            profile = json.loads(profile_path.read_text(encoding="utf-8"))
        except Exception:
            blocked.append(f"评审档案不是合法 JSON：{profile_path}")

    if profile is not None:
        const = profile.get("constitution") or {}
        const_name = const.get("file") or "constitution.md"
        const_path = target / const_name
        if not const_path.exists():
            blocked.append(f"档案指向的宪法不存在：{const_name}")
        else:
            want = (const.get("sha256") or "").lower()
            # 基准变了，判出来的结论没有意义，必须先重做映射
            if want:
                real = sha256_of(const_path)
                if real != want:
                    blocked.append(
                        f"宪法已变更（sha256 {real[:8]} ≠ 档案 {want[:8]}）。"
                        "先跑 extract_clauses.py --check，再更新档案"
                    )

    need_arch = False
    need_coverage = False
    if profile:
        clauses = profile.get("clauses") or []
        need_arch = any("A" in (c.get("judge") or []) for c in clauses)
        cov = (profile.get("scanPolicies") or {}).get("coverage")
        if isinstance(cov, dict):
            need_coverage = bool(cov.get("enabled"))

    # 没有结构用例时 ArchUnit 会以"Tests run: 0"静默通过：约束的唯一手段缺失
    if need_arch:
        test_root = target / "src" / "test"
        found = list(test_root.rglob("*ArchitectureTest.java")) if test_root.exists() else []
        if not found:
            blocked.append(
                "档案有 A 类条款，但缺少 src/test/**/*ArchitectureTest.java。"
                "先跑 probe_structure.py 取事实，再按档案登记的 auNN 与 references/archunit-spec.md "
                "写包级依赖断言（分层方向、域间环、跨域只走 Service）"
            )

    return blocked, need_arch, need_coverage


def new_review_pom(target, ruleset):
    """生成带 review profile 的临时 POM。

    maven-pmd-plugin 的 rulesets 参数没有 user property，-Dpmd.rulesets 会被静默忽略
    并退回内置规则集。规则集与 PMD 引擎版本都只能经 POM 注入。
    """
    pom_path = target / "pom.xml"
    text = pom_path.read_text(encoding="utf-8")
    profile = f"""  <profiles>
    <profile>
      <id>review</id>
      <build><plugins><plugin>
        <groupId>org.apache.maven.plugins</groupId>
        <artifactId>maven-pmd-plugin</artifactId>
        <version>{PMD_PLUGIN}</version>
        <configuration><rulesets><ruleset>{ruleset}</ruleset></rulesets></configuration>
        <dependencies>
          <dependency><groupId>net.sourceforge.pmd</groupId><artifactId>pmd-java</artifactId><version>{PMD_ENGINE}</version></dependency>
          <dependency><groupId>net.sourceforge.pmd</groupId><artifactId>pmd-core</artifactId><version>{PMD_ENGINE}</version></dependency>
        </dependencies>
      </plugin></plugins></build>
    </profile>
  </profiles>
"""
    idx = text.rfind("</project>")
    if idx < 0:
        raise RuntimeError("pom.xml 结构异常，找不到 </project>")
    out = target / ".review-pom.xml"
    out.write_text(text[:idx] + profile + text[idx:], encoding="utf-8")
    return out


def run_tool(mvn, pom, args, log_dir, name, target, artifact_key=""):
    """跑一条 Maven 命令，并校验它真的产出了东西。

    退出码 0 只说明 Maven 没崩：SpotBugs 无字节码、ArchUnit 无测试类时都会以 0
    退出且不出报告。产出缺失一律按失败处理，否则会以"完成"的外观冒充通过。
    """
    out_log = log_dir / f"{name}.out.log"
    err_log = log_dir / f"{name}.err.log"
    print(f"-> {name} ...", end="", flush=True)
    # Maven 会把 SLF4J 之类警告写到 stderr，用文件句柄接收，不走管道，避免缓冲死锁
    with open(out_log, "wb") as fout, open(err_log, "wb") as ferr:
        proc = subprocess.run([mvn, "-f", str(pom), *args], cwd=str(target),
                              stdout=fout, stderr=ferr)
    if proc.returncode != 0:
        print(f" 失败(exit={proc.returncode})")
        return {"name": name, "ok": False, "code": proc.returncode}
    if artifact_key:
        artifact = target / ARTIFACTS[artifact_key]
        if not artifact.exists():
            print(f" 无产物({artifact})")
            return {"name": name, "ok": False, "code": 0}
    print(" 完成")
    return {"name": name, "ok": True, "code": 0}


def run_checkers(target, mvn, need_arch, need_coverage, log_dir, skip):
    """按顺序执行检查器。

    顺序有依赖：SpotBugs 读字节码，必须先 compile；覆盖率要全量 test，与
    archunit 的 -Dtest 过滤互斥，两者都要时只跑全量——surefire 报告里同时含
    结构用例结果，不必跑两遍。
    """
    results = []
    # --force 下工程可能连 pom 都没有，此时没有可执行的检查器
    if not (target / "pom.xml").exists():
        return results
    cs_cfg = (CONFIG_DIR / "checkstyle.xml").resolve()
    sb_cfg = (CONFIG_DIR / "spotbugs-exclude.xml").resolve()
    review_pom = None

    try:
        review_pom = new_review_pom(target, str((CONFIG_DIR / "pmd.xml").resolve()))

        if not skip["checkstyle"]:
            goal = f"org.apache.maven.plugins:maven-checkstyle-plugin:{CS_PLUGIN}:checkstyle"
            results.append(run_tool(
                mvn, target / "pom.xml",
                ["-q", goal,
                 f"-Dcheckstyle.config.location={cs_cfg}",
                 "-Dcheckstyle.output.file=target/checkstyle-result.xml",
                 "-Dcheckstyle.consoleOutput=false",
                 "-Dcheckstyle.includeTestSourceDirectory=true",
                 "-Dcheckstyle.failOnViolation=false"],
                log_dir, "checkstyle", target, "checkstyle"))

        if not skip["pmd"]:
            goal = f"org.apache.maven.plugins:maven-pmd-plugin:{PMD_PLUGIN}:pmd"
            results.append(run_tool(
                mvn, review_pom,
                ["-q", "-P", "review", goal,
                 "-Dpmd.includeTests=true", "-Dpmd.failOnViolation=false"],
                log_dir, "pmd", target, "pmd"))

        if not skip["spotbugs"]:
            compiled = run_tool(mvn, target / "pom.xml", ["-q", "compile", "-DskipTests"],
                                log_dir, "compile", target, "compile")
            results.append(compiled)
            if compiled["ok"]:
                goal = f"com.github.spotbugs:spotbugs-maven-plugin:{SB_PLUGIN}:spotbugs"
                results.append(run_tool(
                    mvn, target / "pom.xml",
                    ["-q", goal,
                     f"-Dspotbugs.excludeFilterFile={sb_cfg}",
                     "-Dspotbugs.effort=Default",
                     "-Dspotbugs.threshold=Medium",
                     "-Dspotbugs.failOnError=false"],
                    log_dir, "spotbugs", target, "spotbugs"))

        if need_coverage:
            goal = f"org.jacoco:jacoco-maven-plugin:{JACOCO_PLUGIN}"
            results.append(run_tool(
                mvn, target / "pom.xml",
                ["-q", f"{goal}:prepare-agent", "test", f"{goal}:report",
                 "-Dmaven.test.failure.ignore=true"],
                log_dir, "jacoco", target, "jacoco"))
        elif need_arch:
            results.append(run_tool(
                mvn, target / "pom.xml",
                ["-q", "test", "-Dtest=*ArchitectureTest",
                 "-DfailIfNoTests=false", "-Dmaven.test.failure.ignore=true"],
                log_dir, "archunit", target, "archunit"))
    finally:
        if review_pom and review_pom.exists():
            try:
                review_pom.unlink()
            except OSError:
                print(f" [WARN] 临时 pom 未能删除，可手动清理: {review_pom}")

    return results


def diff_scope(target):
    """变更文件只决定"哪些违规阻断"，范围外的违规照常列出。"""
    def git(*args):
        try:
            out = subprocess.run(["git", "-C", str(target), *args],
                                 capture_output=True, text=True)
            return out.stdout.splitlines() if out.returncode == 0 else []
        except OSError:
            return []

    files = git("diff", "--name-only", "HEAD") + git("ls-files", "--others", "--exclude-standard")
    return sorted({f for f in files if f.endswith(".java")})


def main():
    # 不设 description：argparse 按字符数而非显示宽度折行，中文会把 description
    # 挤到 usage 末尾。用途看模块 docstring 与 --target 的说明。
    ap = argparse.ArgumentParser(
        formatter_class=lambda prog: argparse.HelpFormatter(prog, width=120))
    ap.add_argument("--target", default=".", help="目标工程根目录，须含 pom.xml")
    ap.add_argument("--scope", default="diff", choices=["diff", "all", "module"])
    ap.add_argument("--module", default="")
    ap.add_argument("--out-dir", default="", help="报告目录，缺省 <target>/.aac/engineering")
    ap.add_argument("--profile", default="", help="评审档案，缺省 <target>/constitution-map.json")
    ap.add_argument("--with-commit", action="store_true", help="额外检查分支与 commit 格式")
    ap.add_argument("--force", action="store_true",
                    help="前置缺项时仍执行检查器（存量工程体检）。结论仍是 BLOCKED")
    ap.add_argument("--skip-checkstyle", action="store_true")
    ap.add_argument("--skip-pmd", action="store_true")
    ap.add_argument("--skip-spotbugs", action="store_true")
    args = ap.parse_args()

    target = Path(args.target).resolve()
    if not target.exists():
        say(f"[BLOCKED] target not found: {args.target}")
        return 2

    out_dir = Path(args.out_dir).resolve() if args.out_dir else target / ".aac" / "engineering"
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    # 工具原始输出是中间产物，放 target 下随 clean 丢弃
    log_dir = target / "target" / "review-logs" / stamp
    log_dir.mkdir(parents=True, exist_ok=True)

    # 固定文件名：目录里第一眼看到的就是当前结论。历史轮次进 history/，可追溯但不占视线。
    history_dir = out_dir / "history"
    out_json = out_dir / "review-latest.json"
    out_md = out_dir / "review-latest.md"

    # 轮次 = 历史份数 + 1；上一轮用于报告头写"阻断 8 → 0"
    history = sorted(history_dir.glob("review-*.json")) if history_dir.exists() else []
    round_no = len(history) + 1
    previous = history[-1] if history else None

    profile_path = Path(args.profile).resolve() if args.profile else target / "constitution-map.json"
    blocked, need_arch, need_coverage = check_prerequisites(target, profile_path)

    mvn = find_mvn(target)
    if not mvn:
        blocked.append("找不到 mvn 或 mvnw")

    if blocked:
        level = "[WARN]" if args.force else "[BLOCKED]"
        say(f"{level} 前置校验未通过：")
        for b in blocked:
            say(f"  - {b}")
        say("")
        say("直白说：这次审查没做成，不是代码有问题——缺的是审查要用的材料或工具。")
        say("  按上面几项补齐后重跑即可；报告会写明缺什么、谁去补。")
        if not args.force:
            (out_dir / "review-latest.blocked.txt").write_text(
                "\n".join(blocked), encoding="utf-8")
            return 2
        say("  已指定 --force：继续执行检查器，但结论保持 BLOCKED")

    say("== aac-code-review ==")
    say(f"目标: {target}")
    say(f"范围: {args.scope} {args.module}")
    say(f"报告: {out_dir}")

    skip = {
        "checkstyle": args.skip_checkstyle,
        "pmd": args.skip_pmd,
        "spotbugs": args.skip_spotbugs,
    }
    results = run_checkers(target, mvn, need_arch, need_coverage, log_dir, skip)

    failed = [r for r in results if not r["ok"]]
    if failed:
        # 不立即退出：仍要出报告，让读者看到"哪一项没跑成"
        say("[WARN] 有检查器未成功执行，结论将标为 BLOCKED：")
        for f in failed:
            say(f"  - {f['name']} exit={f['code']}")
        say(f"  日志: {log_dir}")
        say("  直白说：有工具没跑起来，这一轮结论无效，不是代码有问题。"
            "多数情况是构建失败或产物没生成，看日志最后几十行。")

    files = diff_scope(target) if args.scope == "diff" else []
    if args.scope == "diff" and not files:
        say("[INFO] diff 范围无 Java 变更")
    scope_file = log_dir / "scope.json"
    scope_file.write_text(json.dumps({
        "mode": args.scope, "module": args.module,
        "files": files, "forced": bool(args.force),
    }, ensure_ascii=False), encoding="utf-8")

    cmd = [sys.executable, str(COLLECT_PY),
           "--target", str(target),
           "--profile", str(profile_path),
           "--out-json", str(out_json),
           "--out-md", str(out_md),
           "--scope-file", str(scope_file),
           "--stamp", stamp,
           "--round", str(round_no)]
    if previous:
        cmd += ["--previous", str(previous)]
    if args.with_commit:
        cmd.append("--with-commit")

    # 同目录下的相关文档，读者不用再猜契约与用例在哪
    docs = [n for n in ("spec.md", "test.md") if (out_dir / n).exists()]
    if docs:
        cmd += ["--docs", ",".join(docs)]

    # spec / test 引用的条款排到 L 类清单前面先审，只影响阅读顺序，不减少审查义务
    related = [str((out_dir / n).resolve()) for n in ("spec.md", "test.md")
               if (out_dir / n).exists()]
    if related:
        cmd += ["--related", ",".join(related)]

    code = subprocess.run(cmd).returncode

    # latest 会被下一轮覆盖，history 里的这份不会
    history_dir.mkdir(parents=True, exist_ok=True)
    for src, suffix in ((out_json, "json"), (out_md, "md")):
        if src.exists():
            shutil.copy2(src, history_dir / f"review-{stamp}.{suffix}")

    # 前置缺项或检查器失败时只能是 BLOCKED，不允许因汇总跑通而变 PASS
    if (blocked or failed) and code == 0:
        code = 2

    say()
    say(f"第 {round_no} 轮 · 报告: {out_md}")
    say(f"数据: {out_json}")
    say(f"历史: {history_dir}")
    return code


if __name__ == "__main__":
    sys.exit(main())
