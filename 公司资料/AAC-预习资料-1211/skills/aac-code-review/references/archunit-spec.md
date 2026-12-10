# ArchUnit 规则生成引导

本文只回答一件事：`ARCHITECTURE.md` 里的整体架构约束，怎么落成结构用例，以及失败怎么归到条款。

规则清单属于工程，不属于技能。用例是**目标工程的测试代码**，不放本技能目录。

## 一、边界：只断言包

判据一句话：**断言对象是「包与包之间」还是「包里的东西」。前者归 ArchUnit，后者不归。**

| 断言对象 | 归属 | 例子 |
|---|---|---|
| 包与包之间的依赖方向 | ArchUnit | `controller` 不得依赖 `mapper` |
| 切片（业务域）之间的依赖与环 | ArchUnit | 域间不得循环依赖 |
| 某个类落在哪个包、叫什么后缀 | 不归 | `*Controller` 必须在 `controller` 包 |
| 方法签名、注解属性、字段修饰符 | 不归 | GET 不带请求体、`@Transactional` 带 `rollbackFor` |
| 调用了哪个 API 或第三方类 | 不归 | 禁 `Executors`、禁 JPA、禁 MD5 |

理由是结构用例的价值在于「结构变形时红」。包内细节在每次重构都会触发，规则很快变成噪音，团队第一反应是把它关掉；而这些细节本来就有更贴近的工具——命名归 Checkstyle 或语义审查，签名与 API 归 PMD / SpotBugs，跨文件写法归文本扫描。用包级工具做方法级的事，两边都不称职。

唯一需要在断言里点到类名的场景是「跨域只能依赖对方 Service」这类关系约束：ArchUnit 的链式 API 表达不了「源与目标分属不同域」，只能读依赖目标。此时断言的仍是依赖关系，不是类内部结构。

**判断规则该不该写，先问它会不会因为一次普通重构而红。** 会，就不写。

## 二、四步

### 第 1 步：取事实

```
python scripts/probe_structure.py --target <工程根> --out-dir .aac/engineering
```

产出 `.aac/engineering/structure-{ts}.md`（人读）与同名 JSON（机读）。它只陈述事实，不含判定，也不推荐编号：

| 段落 | 用来回答 |
|---|---|
| 包清单 | 这个项目真的有 `controller`/`service`/`mapper` 吗？层叫 `service` 还是 `application`？ |
| 包间依赖边 | 谁依赖谁、多少处、哪些类。断言里的包名从这里取 |
| 按目录段分组 | 按第 0 / 1 / 2 段各切一次，各给出跨组依赖与环。哪一段是「域」由架构文档决定 |
| 其余事实 | 只有 `package-info` 的空包、无 `package` 声明的文件、指不到内部包的 import |

**不要跳过这一步。** 文档写「controller → service → mapper」，代码里实际有哪些边，只有这张表能回答。文档与边表对不上时先补文档或修代码，再写规则——照着一份过期的文档写完，首跑全红，等于用测试证明文档过期。

包名不常规不用改脚本：它不带层词表，`api/application/store` 与 `controller/service/mapper` 读法相同。

### 第 2 步：从 `ARCHITECTURE.md` 抽整体架构规则

读「目录结构」与「结构规则」两段（示例工程是 §四、§五）。能落成结构用例的只有五类：

| 文档里的表述 | 断言形态 | 要点 |
|---|---|---|
| 依赖单向：`controller → service → mapper`，入口不得直接依赖数据层 | 包依赖：`noClasses().that().resideInAPackage("..controller..").should().dependOnClassesThat().resideInAnyPackage("..mapper..")` | 包名取探针报告里的真实名 |
| 反向不得上溯：业务层不依赖入口层、数据层不依赖上层 | 包依赖，方向相反 | 与上一条成对写，单向才成立 |
| 业务域之间不得循环依赖 | 切片：`slices().matching("{base}.(*)..").should().beFreeOfCycles()` | `(*)` 捕获域，域增减时规则自动跟上 |
| 域之间只走对方 Service，不得依赖对方 mapper 或 entity | 自定义条件：源与目标跨域时，目标包名不得落在 `mapper` / `model.entity` | 链式 API 表达不了跨域，必须读依赖目标 |
| `common` / `engine` 等非业务包不得反向依赖业务域 | 包依赖，域清单从探针第 0 段的取值枚举 | 枚举真实域，别用否定式包名 |

文档里常见的另一类句子——类名后缀、注解完整、统一返回结构、GET 无请求体、禁用某个 API——**不要写进结构用例**。它们的去处：

| 表述 | 去处 |
|---|---|
| 类名后缀、包内目录职责 | 命名规范（Checkstyle 能判大小写与形式，后缀语义靠语义审查） |
| 统一响应结构、入参校验注解 | 语义审查（`L` 类条款） |
| 禁用 API、禁用第三方库 | PMD / SpotBugs / 文本扫描（`scanPolicies.api`、`dependencies.forbidden`） |
| 事务注解属性、线程池构造参数 | 语义审查（`L` 类条款） |

抽完与档案对一遍：

| 情况 | 动作 |
|---|---|
| 文档有，宪法也有对应条款 | 直接写，编号登记到该条款 |
| 文档有，宪法没有 | 结构约束也是约束：先补宪法条款（走治理），再登记。不想补就在文档里注明「约定，不进审查」，不要写一条没有条款可归的用例 |
| 宪法有 `A` 类条款、文档没写 | `ARCHITECTURE.md` 漏了结构说明，补文档。否则这条条款永远是「承诺了但没人执行」 |

没有 `ARCHITECTURE.md` 时：用探针的包清单与分组表，加宪法「工程结构」章节，按同一张表抽。两者都没有，说明工程还没定结构——先定结构，不要拿测试去猜。

### 第 3 步：编号与登记

`auNN` 是**项目内的槽位**，不是全局编号：同一个 `au03`，在这个工程可能是「域间环」，在另一个工程可能是「engine 不反向依赖」。语义由档案登记的条款决定。

- 首次接入从 `au01` 起顺序分配。分配后不许改义——改了，历史报告就再也对不上。删掉的编号不复用。
- **一个编号一条用例。** 一条规则要拆几段断言，就拆成几条用例、各占一个号（`au04` / `au04b`），不要在一个 `@Test` 里 `check()` 五次：失败只报「架构违规」，看不出是哪一条。
- 只在整体架构范围内分配编号。细节约束不进这个编号池，也不占号。
- 必须在档案里登记 `"rules": ["archunit/auNN"]`，一条规则登记到一条条款；一条条款需要多条规则时登记多个编号。
- **不要依赖关注点兜底。** 注册表不给架构编号建索引——同一编号在不同工程指不同规则，兜底会归错条款。未登记的失败进报告「未分章」，`unmappedErrorBlocking` 打开时按阻断计。

### 第 4 步：写测试

落位与命名是**硬契约**，不是风格建议：

```
{target}/src/test/java/{base-package-path}/architecture/ArchitectureTest.java
```

- 类名以 `ArchitectureTest` 结尾 —— `review.py` 用 `-Dtest=*ArchitectureTest` 过滤
- 方法名 `auNN_描述` —— `collect.py` 靠 `auNN` 前缀把失败归到档案里登记该编号的条款。名字不带前缀，报告里就只剩一条无归属的 error
- `because(...)` 里写档案用的条款号，报告与档案才对得上号

> `auNN_` 前缀与很多团队要求的「方法_场景_期望」命名冲突，此处以 `auNN` 为准，`scanPolicies.tests` 的命名检查对这类方法应豁免（`collect.py` 已内置豁免）。不要为了满足命名把编号挤到中间（如 `controller_au02_xxx`），映射会失效。

包级断言只有三种写法，覆盖全部整体架构规则。示例中的编号与条款号都是占位，实际以档案登记为准：

```java
@AnalyzeClasses(packages = "{base-package}", importOptions = ImportOption.DoNotIncludeTests.class)
class ArchitectureTest {

    // ① 包依赖：两个方向各一条。方向反了不报，单向才成立
    @Test
    void au02_entryMustNotTouchDataLayer() {
        noClasses().that().resideInAPackage("..controller..")
                .should().dependOnClassesThat().resideInAnyPackage("..mapper..")
                .because("C-0xx 入口层只做协议转换，不碰数据层")
                .check(IMPORTED);
    }

    // ② 切片：环检测。用 (*) 捕获域，规则自动适配域的数量
    @Test
    void au03_noDomainCycle() {
        slices().matching("{base-package}.(*)..").should().beFreeOfCycles()
                .because("C-0xx 业务域之间不得循环依赖")
                .check(IMPORTED);
    }

    // ③ 自定义条件：跨域关系。断的仍是依赖，不读类内部
    @Test
    void au04_crossDomainOnlyViaService() {
        classes().that().resideInAnyPackage(DOMAIN_PACKAGES)
                .should(new ArchCondition<JavaClass>("跨域只依赖对方 Service") {
                    @Override
                    public void check(JavaClass type, ConditionEvents events) {
                        String own = domainOf(type.getPackageName());
                        type.getDirectDependenciesFromSelf().forEach(dependency -> {
                            JavaClass target = dependency.getTargetClass();
                            String pkg = target.getPackageName();
                            boolean crossDomain = pkg.startsWith(ROOT + ".")
                                    && !domainOf(pkg).equals(own)
                                    && (pkg.contains(".mapper") || pkg.contains(".model.entity"));
                            events.add(new SimpleConditionEvent(type, !crossDomain,
                                    type.getName() + " 依赖了 " + target.getName()));
                        });
                    }
                })
                .because("C-0xx 业务域之间只通过对方 Service 交互")
                .check(IMPORTED);
    }
}
```

`DOMAIN_PACKAGES` 从探针第 0 段取值显式枚举，不要写成 `{base-package}.(*)..` 再排除 `common`——否定式包名会把新增的非业务包一起放进来。

## 三、首跑预期与分流

规则合格与否，看首跑结果。预期按边表自己判，不由脚本给结论：

| 预期 | 判据 | 动作 |
|---|---|---|
| **绿** | 边表里没有违反该条款的边 | 直接落成用例。这类规则价值最高：锁住当前正确的状态 |
| **红** | 边表里已经有违反的边 | 先分是代码违规还是规则过严，见下方分流 |
| **待判** | 包名看不出，要读代码 | 说明这条不属于包级断言，回第 2 步换去处 |

**红的分流**（按出现频率排序）：

1. **代码真违规** → 修代码，不要改规则。典型：入口层直接调数据访问层，或某个域把另一个域的 mapper 注入进来。
2. **规则过严** → 改规则。典型：`..service..` 同时命中 `service` 与 `service.impl`，把实现类也当成跨域调用方；层名用的是 `application`，规则却写死 `service`。
3. **结构本身不同** → 改规则。项目没有 `mapper` 层而是 `store`，那就把包名换掉，而不是硬要求存在 `mapper`。

**文档里有、你没写的规则也要记账。** 在用例类顶部注释一行说明跳过理由（如「engine 不反向依赖：本工程 engine 为空包」）。否则下一个人只看到几条用例，无从判断是写全了还是漏了。

## 四、冻结清单

分两种情况，不要混：

| 工程 | 首跑红了怎么办 |
|---|---|
| 新工程（从零建、尚未上线） | **禁止冻结**。红了就是修代码，一条都不许登记 |
| 存量工程（已有大量历史代码） | 允许冻结，但条目须逐条登记到 `architecture/frozen.txt`，注明为何不能当场修，只减不增 |

`FreezingArchRule` 用起来很顺手，也最容易把约束做废：它把「当前所有违规」记成基线，从此任何新增违规都只是「基线内」。存量工程用它可以作为过渡，新工程用它是自残。

## 五、反模式

| 写法 | 为什么不行 |
|---|---|
| 断言命名、注解、方法签名、禁用 API | 越界。属细节约束，该红的时候不红，不该红的时候天天红 |
| `classes().should().bePublic()` 这类全局断言 | 一个项目几百条误报，规则当天被注释掉 |
| 一条 `@Test` 里 `check()` 五次 | 失败只报「架构违规」，定位成本高 |
| 断言私有方法数量、字段顺序、方法数量 | 实现细节，重构就红，与宪法无关 |
| 包名写死 `com.acme.rag.controller` | 换根包即失效。用 `..controller..` 或 `{base-package}.(*)..` |
| 用否定式包名表达「除业务域外」 | 新增的非业务包会被一起放进断言，规则悄悄失效 |
| 为了变绿改断言 | 见「与技能的关系」最后一条 |

## 六、与技能的关系

| 场景 | 行为 |
|---|---|
| 档案有 `A` 类条款、用例类不存在 | 技能判 `BLOCKED`（结构约束无人执行） |
| 用例全部通过 | 结构项视为合规 |
| 用例失败 | 失败信息里的 `auNN` 经档案映射到条款进报告，不重复判断 |
| 方法名不带 `auNN` 前缀 | 报告里落进「未分章」，等于没有条款归属 |
| 编号登记了但档案里查不到 | 同上；`unmappedErrorBlocking` 打开时算阻断 |
| 用例实现有误（断言写错） | 属用例缺陷，修用例；不得因「测试通过」反推代码合规 |

最后一条是这套机制最容易被玩坏的地方：**改断言让测试变绿**。评审时对 `architecture/` 目录的改动按「规范变更」对待——如果宪法有对应的治理条款（升版本、记影响面），走那条流程。
