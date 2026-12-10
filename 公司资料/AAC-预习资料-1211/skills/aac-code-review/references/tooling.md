# 工具与命令

四类检查器统一由 `scripts/review.py` 调用。本文件说明各自命令、产物与调参入口。

脚本跨平台（Python 3.8+），只把下面几条命令按顺序串起来、校验产物是否存在，不含任何判断。任一项也可单独执行，再把产物交给 `collect.py` 汇总，结论口径一致。

## 编排参数

```
python scripts/review.py --target <工程根> [--scope diff|all|module] [--module <name>]
                         [--out-dir <目录>] [--profile <档案>] [--with-commit] [--force]
                         [--skip-checkstyle] [--skip-pmd] [--skip-spotbugs]
```

| 参数 | 缺省 | 说明 |
|---|---|---|
| `--target` | `.` | 工程根，须含 `pom.xml` |
| `--scope` | `diff` | `diff` 只对变更文件阻断，`all` 全量 |
| `--out-dir` | `<target>/.aac/engineering` | 报告目录 |
| `--profile` | `<target>/constitution-map.json` | 评审档案 |
| `--with-commit` | 关 | 额外查分支名与 commit 格式 |
| `--force` | 关 | 前置缺项仍执行检查器，结论仍 `BLOCKED` |
| `--skip-*` | 关 | 跳过单项，被跳过项在报告里记「未执行」 |

## 版本固定

插件与依赖版本集中在 `scripts/review.py` 顶部与目标工程 `pom.xml`，**不在正文散落**。当前基线：

| 工具 | 坐标 | 版本 |
|---|---|---|
| Checkstyle | `org.apache.maven.plugins:maven-checkstyle-plugin` | 3.6.0 |
| PMD | `org.apache.maven.plugins:maven-pmd-plugin` | 3.26.0 |
| PMD 引擎 | `net.sourceforge.pmd:pmd-java` / `pmd-core` | **7.17.0**（必须覆盖，见下） |
| SpotBugs | `com.github.spotbugs:spotbugs-maven-plugin` | 4.8.6.6 |
| ArchUnit | `com.tngtech.archunit:archunit-junit5` | 1.3.0（目标工程 test 依赖） |

首次运行若报"插件不存在"，先确认版本号在当前仓库可解析，再改脚本顶部常量，不要在命令行临时加版本。

### 为什么必须钉 PMD 7.17.0

`maven-pmd-plugin:3.26.0` 默认带 **PMD 7.7.0**，而 `config/pmd.xml` 用到 7.8+ 才有的规则（`UselessPureMethodCall`、`CollectionTypeMismatch`、`VariableCanBeInlined` 等）。不覆盖引擎版本会在加载规则集时报 `Unable to find referenced rule`，整条链路直接失败。

覆盖方式只能写在 POM 的插件 `<dependencies>` 里，命令行无法指定，所以脚本会在工程根临时生成 `.review-pom.xml`（复制原 POM + 注入 `review` profile），运行结束即删除。这是本技能唯一会写入目标目录的文件，且不改动原 `pom.xml` 与任何源码。

## 命令与产物

均以工程根为工作目录，配置用绝对路径，避免相对路径失效。

### Checkstyle

```
mvn -q org.apache.maven.plugins:maven-checkstyle-plugin:<ver>:checkstyle \
    -Dcheckstyle.config.location=<abs>/config/checkstyle.xml \
    -Dcheckstyle.output.file=target/checkstyle-result.xml \
    -Dcheckstyle.consoleOutput=false \
    -Dcheckstyle.includeTestSourceDirectory=true
```

产物：`target/checkstyle-result.xml`（`//file/error`）
用途：命名、导入、大括号、TODO 格式

### PMD

```
mvn -f .review-pom.xml -P review -q \
    org.apache.maven.plugins:maven-pmd-plugin:<ver>:pmd \
    -Dpmd.includeTests=true \
    -Dpmd.failOnViolation=false
```

产物：`target/pmd.xml`（`//file/violation`）
用途：重复字面量、空 catch、资源未关闭、复杂度、未使用代码、日志守卫

> **`-Dpmd.rulesets` 不存在。** `maven-pmd-plugin:3.26.0` 的 `rulesets` 参数没有 user property，命令行传了会被**静默忽略**（不回退、不报错，直接用插件内置规则集）。规则集只能通过 POM `<configuration>` 注入，因此必须走上面的临时 POM。踩过的坑：同一份代码用"两套规则集"跑出完全一样的数字，就是这个参数没生效。
>
> `config/pmd.xml` 内部排除了 `src/test`，所以 `-Dpmd.includeTests=true` 对测试代码不生效——测试代码目前只有 Checkstyle 覆盖。要把 PMD 也纳入测试，删掉规则集里的 `<exclude-pattern>.*/src/test/.*</exclude-pattern>`，并预期测试代码告警量显著上升。

### SpotBugs

```
mvn -q compile -DskipTests              # 必须先编译
mvn -q com.github.spotbugs:spotbugs-maven-plugin:<ver>:spotbugs \
    -Dspotbugs.excludeFilterFile=<abs>/config/spotbugs-exclude.xml \
    -Dspotbugs.effort=Default \
    -Dspotbugs.threshold=Medium \
    -Dspotbugs.failOnError=false
```

产物：`target/spotbugsXml.xml`（`//BugInstance`）
用途：NPE、并发、资源泄漏、硬编码凭据、XXE

> **必须先 `compile`。** SpotBugs 分析的是字节码；`target/classes` 为空时它"分析 0 个类"并以 **exit 0** 结束，既不产出报告也不报错——看起来一切正常，实际什么也没查。脚本会在该阶段前显式编译，编译失败则整个 SpotBugs 阶段标记失败。

### ArchUnit

```
mvn -q test -Dtest=*ArchitectureTest \
    -DfailIfNoTests=false \
    -Dmaven.test.failure.ignore=true
```

产物：`target/surefire-reports/*.xml`（`//testcase/failure`）
用途：依赖方向、跨域访问、注解契约、禁用 API

> `maven.test.failure.ignore=true` 是必须的：结构违规表现为测试失败，不能让构建在这里中断，否则拿不到报告。
>
> **目标工程的 surefire 必须 ≥ 2.22**（JUnit 5 支持）。低于该版本时用例会被静默跳过，输出 `Tests run: 0`，退出码仍是 0。脚本对 `target/surefire-reports` 做产物校验，这种情况判为失败而不是"完成"。Spring Boot 父 POM 默认满足；自建 POM 未继承父 POM 时需显式声明。
>
> 只有档案里出现 `A` 类条款时才跑这一项。没有结构条款就没有"结构检查未执行"这回事。

### JaCoCo

```
mvn -q org.jacoco:jacoco-maven-plugin:0.8.13:prepare-agent test \
       org.jacoco:jacoco-maven-plugin:0.8.13:report \
       -Dmaven.test.failure.ignore=true
```

产物：`target/site/jacoco/jacoco.xml`（`//class/counter[@type='LINE'|'BRANCH']`）
用途：单元测试覆盖率门禁，阈值与分母范围来自档案 `scanPolicies.coverage`

> 三个 goal 必须同一次调用：`prepare-agent` 通过 `argLine` 注入探针，只对同一 Maven 会话里的 `test` 生效；分两次执行会拿到空的 `jacoco.exec`，报告里全是 0%。
>
> 全量 `test` 与 ArchUnit 的 `-Dtest=*ArchitectureTest` 互斥。档案同时要求覆盖率与结构用例时只跑全量，`surefire-reports` 里两种结果都在，结构违规照常被解析——不要为此跑两遍测试。
>
> 插件版本钉在 `review.py` 顶部的 `JACOCO_PLUGIN`。低于 0.8.11 无法分析 Java 21 字节码，会报 `Unsupported class file major version`。
>
> 只有 `scanPolicies.coverage.enabled` 为真才跑这一项。
>
> **探针只在这里注入，工程 `pom.xml` 不得自绑 JaCoCo。** 两侧各绑一次会在同一 JVM 上挂两个 agent，报 `duplicate class definition for java.lang.$JaCoCo`，整轮构建失败且与代码无关。发现工程自带 `jacoco-maven-plugin` 时，先让实现方撤掉，再跑本命令——不要用 `-Djacoco.skip=true` 掩盖，那样注入的探针也一起失效，覆盖率恒为 0%。

## 源码扫描（collect.py）

扫描由档案的 `scanPolicies` 驱动：**策略块缺失即整组跳过**，并在报告里写明"未启用"。未启用不等于通过——它表示这份宪法没有对这类事提要求，或者档案漏抄了。

| 策略块 | 规则键 | 检查内容 |
|---|---|---|
| `java` | `scan/java.version` | `java.version` / `maven.compiler.release` 是否低于 `minVersion` |
| `dependencies` | `scan/dependencies.lock` | `LATEST`/`RELEASE`/范围号 |
| `dependencies` | `scan/dependencies.forbidden` | `forbiddenArtifacts` 里的依赖是否出现 |
| `dependencies` | `scan/dependencies.required` | `requiredArtifacts` 是否缺失 |
| `dependencies` | `scan/dependencies.build-tool` | `buildTool` 为 maven 时禁并存 Gradle |
| `api` | `scan/api.forbidden` | `forbiddenApis[].token` 在源码中的使用（跳过 import 与注释行） |
| `ddl` | `scan/ddl.name` / `.key` / `.audit` / `.comment` / `.index-prefix` / `.text-index` / `.fk` / `.procedure` | 建表语句的命名、主键、审计字段、注释、索引、外键、存储过程 |
| `sql` | `scan/sql.substitution` / `.select-star` | Mapper XML 里的 `${}` 与 `select *` |
| `config` | `scan/config.profile` | 激活 profile 与 `application-{profile}.yml` 是否成对 |
| `prompt` | `scan/prompt.inline` | Java 源码内多行长文本且含 Prompt 特征 |
| `tests` | `scan/tests.class-name` / `.method-name` / `.sleep` | 测试类后缀、方法命名、`Thread.sleep` |
| `coverage` | `jacoco/LINE` / `.BRANCH` / `EXCLUDE` / `TEST-FAILURE` | 变更类行/分支覆盖率、分母是否声明、单测是否失败 |
| `commit` | `scan/commit.branch` / `.message` | 分支名与 commit 格式（`enabled` 或 `-WithCommit` 才跑） |

另有两条不依赖策略块：

- `scan/archunit.exists` — 档案有 `A` 类条款却找不到 `*ArchitectureTest.java`
- `未分类告警` — 工具报了但档案没条款承接

这些扫描是**轻量兜底**，不做 AST 解析；命中即提示，误报按 `tool/rule` 在报告中单独归类，由人确认。`scan/api.forbidden` 是"禁某个 API"这类条款的唯一通用手段——静态规则集里通常没有对应规则，没有它就只能靠模型肉眼看了。

## 结构探针（probe_structure.py）

```
python scripts/probe_structure.py --target <工程根> [--out-dir <目录>]
```

产物：`.aac/engineering/structure-{ts}.md` + 同名 JSON（缺省目录，由 `--out-dir` 覆盖）。

它不是检查器，是**给 ArchUnit 规则生成提供事实**的独立工具，退出码恒为 0（除目标不存在）。输出四段：

| 段落 | 内容 |
|---|---|
| 包清单 | 每个包的类数、样例类型；只有 `package-info.java` 的包标出来 |
| 包间依赖边 | 工程内部包之间的 import 计数与样例类，全量在 JSON |
| 按目录段分组 | 按根包后的第 0 / 1 / 2 段各切一次，给出该段的取值分布、跨组依赖、组间环 |
| 其余事实 | 空包、无 `package` 声明的文件、指不到内部包的 import 数 |

三项有意的取舍：

- **不判定、不打分、不推荐规则编号。** 规则清单从评审档案里 `archunit/auNN` 的登记来，且只含包级依赖类的整体架构规则。脚本自带一套编号推荐时，会和档案的编号各说一套（`au03` 在一处是"跨域直连数据层"、在另一处是"域间环"），失败就会归错条款。
- **不带层词表。** 没有 `controller/service/mapper` 这类内置词，所以 `api/application/store`、`handler/usecase/gateway` 同样能读。哪一段是「域」由宪法表述决定，脚本只把三种切法都摆出来。
- **只认 `package` 与 `import` 声明**，不做 AST。代价是内部类的 import 会被算进"指不到内部包"，收益是不绑定框架——`@SpringBootApplication`、`@Transactional`、`@RequestMapping` 这类注解一概不看，换成 JAX-RS 或 Quarkus 结论不变。

## 规则集来源与取舍

`config/` 下三份规则集来自一个成熟商业工程的基线，保留其抑制机制与阈值设定，做了五处适配（均有实测依据，不是凭感觉砍）：

| 调整 | 原因 |
|---|---|
| 删除 Checkstyle 的 9 个 Javadoc 强制检查 | 多数宪法只要求"注释解释意图"，不要求 Javadoc；参考工程实测 408 条违规里 251 条是 Javadoc 类，其中 186 条是 `InvalidJavadocPosition` 误报（`/** */` 写在 record 组件上，是 record 的惯用写法） |
| Checkstyle 恢复扫描 `src/test` | 原规则集把测试整目录排除，导致"测试用断言而非打印"无人执行 |
| 补回 `TodoComment`、`System.out/err` 正则 | 原规则集无此两项，TODO 四要素与"禁打印"失去工具支撑 |
| 启用 `EI_EXPOSE_REP` / `EI_EXPOSE_REP2` 排除 | record/DTO 密集工程里 112 条 SpotBugs 告警有 108 条属此类，保留会淹没真实缺陷（`CT_CONSTRUCTOR_THROW`、`UPM_UNCALLED_PRIVATE_METHOD`） |
| 删除 3 条 PMD 规则 | `UseUtilityClass` 对 Spring 启动类必然误报；`GuardLogStatement` 对参数化日志 `log.warn("{}", x)` 也判未守卫；`LambdaCanBeMethodReference` 属个人偏好，无对错 |

另修正了原规则集两处在 PMD 7.17 下会直接加载失败的问题：`UnusedLabel` 已在 PMD 7 移除；`AvoidCatchingGenericException` 属 `design` 分类而非 `errorprone`，且无可配属性。

**参考工程量级**（209 个 Java 文件，用于判断新工程的数字是否异常，不是达标线）：

| 检查器 | 条数 | 说明 |
|---|---|---|
| Checkstyle | 22 | 全部可执行，无格式类噪音 |
| PMD | 124 | 其中 `AvoidCatchingGenericException` 40 为提示级（`GuardLogStatement` 的 88 条随规则移除） |
| SpotBugs | 4 | 排除 EI 系列后只剩真实项 |
| 扫描 | 26 | 测试命名 23（存量测试未按规范命名）、内联 Prompt 2、profile 1 |

## 验证基线

一个 4 类规模的外来探针工程（自带 7 条宪法、档案由三步流程生成）用于回归，覆盖"技能没见过的项目"这条路径：

| 环节 | 预期 | 实测 |
|---|---|---|
| 条款抽取 | 7 条，级别分布 MUST 6 / SHOULD 1 | 一致 |
| 档案自检 | 覆盖、关注点、规则键全合法，承接缺口 0 | 一致 |
| Checkstyle | 命中空 catch、`System.out` | 命中，归到对应条款 |
| PMD | 命中 `SystemPrintln`、`AvoidCatchingGenericException` | 前者归条款，后者进未分类（档案未绑定，符合设计） |
| SpotBugs | 无高危项，产物存在 | 产物存在、0 条 |
| 扫描 | 表名非 snake_case、缺表注释、`Executors`、`Thread.sleep` | 4 项全命中 |
| 合并渲染 | 同一处被两个工具命中时合并为一行 | 13 条明细渲染为 5 行 |
| 结论 | `FAIL`（有 MUST 违规），退出码 1 | 一致 |

探针同时验证了几个容易退化的行为：声明版本与实际 JDK 不符时编译失败，SpotBugs 阶段按产物缺失判失败（不会误读成代码问题）；未编译时 SpotBugs 会被产物校验拦下；surefire < 2.22 导致 `Tests run: 0` 会被判失败；Maven 写 stderr 不中断脚本。

## 失败与降级

| 现象 | 处理 |
|---|---|
| 插件/依赖下载失败（离线） | `BLOCKED`，报告写明缺哪个坐标 |
| 规则文件解析失败 | `BLOCKED`，指出文件与报错行 |
| 工具退出码 0 但产物缺失 | 视为失败（`BLOCKED`）。退出码 0 只说明 Maven 没崩，不说明检查跑了 |
| 档案缺失 / 非法 JSON / 与宪法哈希不一致 | `BLOCKED`，写明缺什么、怎么补 |
| ArchUnit 用例缺失（档案有 A 类条款） | `BLOCKED`，结构约束无人执行 |
| 单个检查器失败 | 继续汇总出报告，结论 `BLOCKED`，报告里标明"未执行" |
| `test-compile` 失败导致 ArchUnit 跑不了 | `BLOCKED`。这是目标工程测试自身编译不过，须先修测试 |
| Maven 向 stderr 写警告（SLF4J 等） | 不得中断。`review.py` 用文件句柄接收 stdout/stderr，不走管道，也不会把警告当成异常 |

## `-Force` 的语义

前置缺项（无档案、宪法哈希不符、无结构用例）时默认直接 `BLOCKED` 退出。加 `-Force` 会继续执行检查器，用于存量工程体检或规则调参，**但结论仍是 `BLOCKED`**，不会因为工具跑通就变 `PASS`。这是刻意设计：`-Force` 只放宽"要不要跑"，不放宽"能不能算通过"。

## 调参原则

默认规则集只保留能归到关注点的规则。新增规则的唯一入口是三步：先在 `config/rule-registry.json` 里找到或新增关注点，再改 `config/`，最后确认档案里绑定该关注点的条款确实该收这类告警。

未登记进注册表的规则不会阻断，只进报告第四节"未分类告警"（按规则聚合）。这份聚合表本身就是待办：条数高、又归不到任何关注点的规则，要么删，要么在注册表里补一个关注点。
