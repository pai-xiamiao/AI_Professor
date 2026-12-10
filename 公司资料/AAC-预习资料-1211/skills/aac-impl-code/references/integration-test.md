# 集成测试怎么写

单测证明「这段逻辑算得对」，集成测试证明「接口按 spec 的行为跑通」。两者的分界不是 Mock 多少，而是**有没有走完整链路**：请求进网关、过拦截器、落事务、写库、再按信封返回，这条链上任何一环出错，只有集成测试看得见。

核心方法同样只有一条：**断言照着 `test.md` 的 `expected` 写，不照着代码的返回值写**。后者只能证明「代码目前是这样」。

示例用 JUnit 5 + Spring Boot Test + failsafe。四条要求与框架无关：走完整链路、一个 TC-ID 一个方法、断言只照预期、证据可复算。工程若不用 Spring 或不用 failsafe，注解与命令按工程的来，这四条不变。

## 一、从 test.md 取什么

| 取什么 | 用在哪 |
|---|---|
| §3.1 用例表的 `TC-ID` 与 `优先级` | 决定写哪些方法、先写谁 |
| 同一行的 `预期` | 直接决定断言，不要另想 |
| 同一行的 `证据` | `响应` / `响应+库` / `响应+库+日志`，决定要落哪些文件 |
| 同一行的 `数据准备` | 决定用 SQL 预置、环境变量还是固定值 |
| §3 开头的测试库与外部依赖 | 决定 `@ActiveProfiles` 与启动参数 |

`预期` 写成「正常」「成功」这类词的用例没法落码——那不是本次的问题，是计划的问题，回 `aac-test-plan` 改，不要在现场猜一个断言。

## 二、TC-ID 与方法一一对应

```java
@Test
@DisplayName("TC-ORD-001 创建订单-正流程")
void createOrderShouldPersist_TC_ORD_001() { ... }
```

- 方法名以 `_TC_{模块}_{编号}` 结尾：`TC-ORD-001` ↔ `_TC_ORD_001`，连字符换下划线。
- 编号至少三位（`001` 起），模块段只用字母与数字。写成 `_TC_ORD_1` 匹配不上——脚本的正则要求结尾是三位以上数字。
- 这是对账脚本**唯一**的锚点。它从 failsafe 报告的 `testcase/@name` 里提 TC-ID，提不到就判「无法归属」，与方法写得对不对无关。
- 一个 TC-ID 一个方法。合并后失败时定位不到是哪条，拆开后又多出计划里没有的用例。
- `@DisplayName` 只给人看，对账不依赖它。

## 三、类骨架

```java
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT)
@ActiveProfiles("it")
class OrderIT {

    @Autowired TestRestTemplate rest;
    @Autowired JdbcTemplate jdbc;

    @BeforeEach
    void clean() {
        jdbc.execute("DELETE FROM order_item");
        jdbc.execute("DELETE FROM orders");      // 按外键反向，子表先清
    }

    @Test
    void createOrderShouldPersist_TC_ORD_001() {
        // Arrange：按用例表「数据准备」列铺数，不用待测接口造
        int before = jdbc.queryForObject("SELECT count(*) FROM orders", Integer.class);

        // Act：真实 HTTP
        ResponseEntity<ApiResponse> resp = rest.postForEntity(
                "/api/order", new OrderRequest("U001", "P001"), ApiResponse.class);

        // Assert：响应 + 副作用
        assertThat(resp.getStatusCode().value()).isEqualTo(200);
        assertThat(resp.getBody().success()).isTrue();

        int after = jdbc.queryForObject("SELECT count(*) FROM orders", Integer.class);
        assertThat(after).isEqualTo(before + 1);
    }
}
```

四条要点：

- **`RANDOM_PORT` + 真实 HTTP**。注入 Controller 或 Service 直接调，会绕过序列化、拦截器、鉴权与事务代理——这些恰好是最容易出错的部分。
- **不注入被测 Service 来断言内部状态**。要证明的副作用落在库表、缓存或响应体上。
- **类名 `*IT`**。`*Test` 由 surefire 在 `test` 阶段跑，那时还没起服务；且产物落在 `surefire-reports`，对账脚本读不到。
- **类上不加 `@Transactional`**。理由见下一节。

## 四、绿灯不等于通过

这是本阶段最容易出错、且错得最安静的地方。**下面三个问题，每条用例都要答得上来；答不上来，绿的就是假绿。**

| 识别问题 | 命中表现 |
|---|---|
| 这条断言走过的每一环，生产上也会走吗？ | 测试级 `@Transactional` 验回滚 → 恒真；`RestAssuredMockMvc` 当真实 HTTP → 过滤器与线程模型全绕过；`@DataJpaTest` 默认 `replace=ANY` → 真实数据源被换成内嵌库；`any()` 放过参数构造 → 条件字段写错也不报；外部 API 真调 → 测的是对方可用性 |
| 断言执行那一刻，这个值已经定了吗？ | `RANDOM_PORT` 下配 `@Transactional` → 请求走容器线程，测试事务管不到，脏数据留在库里；异步或 MQ 没等消费完就查库；断言落在清理动作之后 |
| 如果这行代码坏了，哪条断言会红？ | 启动日志有 WARN/ERROR（条件装配被跳过、迁移部分失败、连接池降级）但测试全绿；异常断言断在 `RuntimeException`；只调一下不断言；桩返回恒等于期望 |

第一条里最常见、也最容易被证据列放大的是测试级事务：Service 的 `REQUIRED` 事务会并入测试已开的事务，异常只把事务标成 rollback-only，**回滚发生在测试方法结束时**。于是断言执行时扣减仍然可见，「库存恢复了」在任何情况下都通过——包括被测方法上根本没有事务注解的时候。`before` / `after` 快照在同一事务里取，也一样失真。

**验证方法**：临时删掉被测方法上的 `@Transactional`，这条用例必须变红。不红就是假绿。

## 五、测试依赖从哪来

`test.md` §3 写了本次的测试库与外部依赖，但「实际能不能起来」要到执行时才知道。三条路径，**走哪条必须写进交接**：

| 路径 | 前提 | 代价 |
|---|---|---|
| Testcontainers | 有 Docker（本机或 CI） | 单条十秒级，首跑拉镜像慢 |
| 本机实库 + 独立 schema | 无 Docker，本机能起库 | 不可重复：换机器或上 CI 就挂 |
| 同族嵌入式替身 | 都没有 | 有盲区，必须逐条写明 |

走第三条要写「非生产方言，以下行为未验」并列出移交真库的清单。**静默拿替身当生产方言，比不写更糟**——它产出的绿灯是假的。

能验与不能验的边界，看断言依赖什么：

| 断言依赖什么 | 替身能验 | 例 |
|---|---|---|
| 事务传播与回滚的最终状态 | 能 | 写订单失败后库存是否恢复 |
| 唯一约束是否真的拦住 | 能 | 重复订单号插入被拒 |
| SQL 方言特性 | 不能 | `jsonb` / `ARRAY` / `ON CONFLICT` / 排序大小写敏感性 |
| 具体错误码与异常层次 | 不能 | 驱动异常类型两边不同 |

**走第二条（本机实库）最大的风险不是不可重复，是连错了库**——测试连上开发库甚至生产库，还顺手清了数据。只在注解里写 `properties` 不够，会被 profile 或环境变量覆盖。三条必须同时满足：测试专属 profile（不改 `application.yml`）；库名带 `_ittest` 后缀，且该账号没有其它库的权限；启动时断言 `getMetaData().getURL()`。

## 六、证据怎么落

计划里「证据」列写了什么就交什么，对账脚本只判文件存在性：

| 证据列取值 | 必交文件 | 内容 |
|---|---|---|
| `响应` | `response.json` | 状态码与响应体 |
| `响应+库` | 加 `before.json` + `after.json` | 断言前后快照，缺一即无基线 |
| `响应+库+日志` | 再加 `app.log` / `test.log` | 与该用例相关的日志片段 |

落盘目录由系统属性 `qa.evidence.dir` 决定，通常配在 `pom.xml` 的 failsafe 里，指到 `.aac/{change_id}/qa/evidence`。**不配就落到别处**，对账时会报「每条用例都缺证据」——先查这个属性，不要先怀疑断言。

`before` 必须在 Act 之前取。事后补一个 before 等于没有基线：变化是不是这次请求造成的，就无从证明。

**值必须是查出来的，不是写上去的。** `Evidence.value(phase, key, 0)` 这种写法落盘的是字面量，文件照样存在、脚本照样判「证据完整」，但打开一看无法复算——它只是把断言里的期望值抄了一遍。要写 SQL、参数与真实结果：

```java
long before = jdbc.queryForObject("SELECT count(*) FROM orders WHERE user_id = ?", Long.class, uid);
// ... Act ...
long after  = jdbc.queryForObject("SELECT count(*) FROM orders WHERE user_id = ?", Long.class, uid);

Evidence.of("TC-ORD-001")
        .json("response", snapshot(resp))
        .query("before", "order_count", SQL_COUNT_BY_USER, before, uid)
        .query("after",  "order_count", SQL_COUNT_BY_USER, after,  uid)
        .flush();
```

`query` 会把 `sql` / `args` / `result` 一起写进去，复核者能照着重放。判据很简单：**把证据文件单独交给另一个人，他能不能复算出同一个结果。**

## 七、数据怎么准备

- 前置数据用 SQL 或 Repository 直接插，**不通过待测接口造**。用接口造数据，接口坏了两条用例一起挂，分不清是谁的错。
- 清理写在 `@BeforeEach`，必要时补 `@AfterEach`，按外键反向删。
- 随机数据要有清理规则或固定种子。第二次跑就挂的用例不可信。
- 计划里标「人工输入」的数据项，此时必须有值。没有就停下来问，不要临场改取数方式——改了就与定稿的计划不一致。

隔离手段三选一：

| 手段 | 适用 | 代价 |
|---|---|---|
| 测试方法 `@Transactional` 回滚 | 只有 `MOCK` 模式的 `@SpringBootTest` 与切片测试 | `RANDOM_PORT` 下失效 |
| `@Sql` / 精确 `DELETE` 清理 | 任何模式 | 要写清理语句，漏表就残留 |
| 每个测试类独立库名 | 需要并行、需要真提交的用例 | 启动更慢 |

## 八、环境不可用时

用例照写，跑不了的加 `@Disabled("原因")`，并在交接里列出未执行清单（TC-ID + 原因）。

三条不允许：

- 不允许因为连不上库就不写用例——不写，就不存在「未执行」这个状态，连判都没法判。
- 不允许把集成测试改写成单测来凑数——换了断言面，证明的已经不是同一件事。
- 不允许把环境问题写成「通过」。`mvn verify` 没跑成是未执行，不是通过。

## 九、常见错法

| 现象 | 问题 | 改法 |
|---|---|---|
| 只断状态码 | 计划声明 `响应+库` 却只断言 HTTP，库证据是假的 | 补库表前后快照断言 |
| 证据写字面量 | `value("before", "count", 0)` 落盘的是期望值，不是读数 | 改用 `query(...)`，带 SQL 与参数 |
| 断言 `>=`、`isNotNull` 兜底 | 这条断言永远不会失败，等于没有 | 写确定的期望值 |
| Mock 掉 Service | 断的是 Mock 的返回值 | 集成测试里 Mock 只出现在外部依赖边界 |
| 实际返回 200，spec 要求 409，改断言 | 给缺陷背书 | 改代码 |
| 用一个方法跑三条 TC | 失败时定位不到 | 拆开，各自带 `_TC_` 后缀 |
| 写了计划外的用例 | 预期没人审过，它通过只说明代码符合测试作者的想象 | 补进 `test.md` 走确认，或删掉；不要留在中间状态 |
| 测试之间互相依赖 | 单独跑这个类会挂 | 前置显式准备，不靠执行顺序 |
| `Thread.sleep` 等异步 | 慢且不稳 | 轮询等待，直到条件成立或超时 |
| 容器不是 `static` | 每个方法启停一次，单条十秒级 | 用 `static`；注掉它看测试是否还绿 |
| 起了用不到的容器 | 注掉这个 `@Container` 测试还绿，说明它什么都没验证 | 删掉 |

## 十、自检

```bash
mvn -q verify
mvn -q verify -Dit.test='OrderIT#createOrderShouldPersist_TC_ORD_001'   # 单条调试
```

逐项勾：

- [ ] 每个 P0 的 TC-ID 都有方法，方法名带 `_TC_` 后缀
- [ ] 类名 `*IT`，`verify` 能跑到，产物在 `failsafe-reports`
- [ ] 证据列含「库」的用例都有 `before.json` 与 `after.json`，且值是查出来的
- [ ] 三个识别问题每条都答得上：走过的链路是生产的、断言时点对、答得出「哪条会红」
- [ ] 验证回滚的用例**没有**用测试级 `@Transactional`
- [ ] 启动日志里的 WARN / ERROR 已排查
- [ ] 至少一条关键断言做过反证：临时改坏被测代码 → 目标用例变红 → 恢复后变绿
- [ ] 跑不了的用例加了 `@Disabled("原因")`，未执行清单已写进交接

对账与抽样复核不在这里做。计划与执行是否一致、断言是否真的照预期写，由 `aac-it-review` 独立判定——本节只保证锚点齐全、证据落盘、假绿自查过一遍。
