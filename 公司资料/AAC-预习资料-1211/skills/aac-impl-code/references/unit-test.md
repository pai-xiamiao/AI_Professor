# 单元测试怎么写

单测证明的是「这段逻辑算得对」，不是「接口能通」。接口行为归集成测试，两者不互相顶替。

核心方法只有一条：**先把分支列成清单，再照清单写用例**。想到哪写到哪，覆盖率一定补不齐。

示例用 JUnit 5 + Mockito。方法本身与框架无关：先列分支清单、边界取上限与上限 + 1、Mock 只包外部适配器。工程用别的测试框架时按工程的写，这几条不变。

## 一、从 spec 抽分支清单

打开 spec，按四类扫一遍，边扫边写表：

| 来源 | 抽什么 | 举例 |
|---|---|---|
| §4 流程 | 每个判断点 | 「名称已存在 → 抛 409」 |
| §3 字段表 | 每处约束的边界 | `name` 长度 1–80：写 `""`、`"a"`、80 字、81 字 |
| §2 错误表 | 每个 reasonCode 的触发条件 | `KNOWLEDGE_BASE_NAME_DUPLICATED` |
| §2 分页参数 | 越界与非法值 | `page=0`、`pageSize=101` |

清单写完，用例数就定了。**清单里没有的分支不要为凑覆盖率去写**——spec 没规定的行为，测了也没人认。

一个判断点通常要两条：条件成立、条件不成立。只测成立的那条，等于只证明了一半。

## 二、一个完整例子

分支：更新时名称撞上别人要报错，撞上自己不算冲突（同一实体改描述）。

```java
class KnowledgeBaseServiceTest {

    private final KnowledgeBaseMapper mapper = mock(KnowledgeBaseMapper.class);
    private final KnowledgeBaseService service =
            new KnowledgeBaseService(mapper, new KnowledgeBaseConverter());

    @Test
    void update_whenNameTakenByOther_throwsDuplicated() {
        // given：这个名字属于 id=2 的另一条记录
        when(mapper.selectById(1L)).thenReturn(entity(1L, "原名"));
        when(mapper.selectCount(any())).thenReturn(1L);

        // when / then：断言异常类型与错误码，不断言消息文案
        BusinessException ex = catchThrowableOfType(
                () -> service.update(1L, new KnowledgeBaseUpdateRequest("重名", null)),
                BusinessException.class);
        assertThat(ex.getReason()).isEqualTo(ErrorReason.KNOWLEDGE_BASE_NAME_DUPLICATED);
    }

    @Test
    void update_whenNameUnchanged_doesNotReportConflict() {
        when(mapper.selectById(1L)).thenReturn(entity(1L, "原名"));
        when(mapper.selectCount(any())).thenReturn(0L);   // 排除自身后没有同名

        KnowledgeBaseResponse resp = service.update(
                1L, new KnowledgeBaseUpdateRequest("原名", "新描述"));

        assertThat(resp.description()).isEqualTo("新描述");
    }
}
```

这段示例体现四条约定：

- 构造函数直接注入依赖，不起 Spring 容器——单测跑得快才有意义。
- 断言落在**返回值与错误码**上，不比对日志、不校验 SQL 文本。
- 一个用例只证明一件事，名字里带 `when..._returns/throws...`。
- 不写 `verify(mapper).update(...)` 这种交互断言，除非该交互本身就是需求（如「不得重复查询」）。

## 三、Mock 到哪一层

宪法规定了边界：本层 Service 与业务逻辑不 Mock，外部适配器可 Mock。

| 被测对象 | 可 Mock | 不可 Mock |
|---|---|---|
| Service | Mapper、对象存储客户端、模型客户端 | 同域的另一个 Service、转换器 |
| Converter | 无（纯函数，直接构造入参） | — |
| 过滤器 / 拦截器 | 下游 Service | 请求上下文构造 |

Mock 一个不存在的交互，测试仍然会绿——它只证明 Mock 被调用过。宁可少 Mock，让真实对象跑起来。

## 四、放在哪、叫什么

位置 `src/test/java`，与被测类同包；类名 `{被测类}Test` 后缀，方法名遵循档案 `scanPolicies.tests.methodPattern`。

`*Test` 由 surefire 执行，`*IT` 由 failsafe 执行。**单测写成 `*IT` 会被当集成测试，覆盖率统计不到**，这是最常见的漏统计原因。

## 五、覆盖率口径

门禁只算业务类。以下不进分母，由档案 `scanPolicies.coverage.exclude` 声明：

- 请求与响应记录、实体
- 启动类、配置类
- 第三方生成的代码

低于阈值时的正确反应是**补用例**，不是改阈值、也不是把类加进 `exclude`。后者会把门禁改成形式，下一个人接手时看到的是「覆盖率达标」和一堆没测过的分支。

行覆盖与分支覆盖要一起看：分支 100 行 100 但 `if` 只走过一边，是常见的假达标。

## 六、常见错法

| 现象 | 问题 | 改法 |
|---|---|---|
| 一个用例里断言五件事 | 失败时不知道哪条断了 | 拆成五个 |
| 只测 happy path | 分支覆盖率上不去，异常分支没人证明 | 按第一节清单补反向用例 |
| 断言异常消息全文 | 改文案就红，与行为无关 | 断言异常类型与错误码 |
| 用 `Thread.sleep` 等异步 | 慢且不稳 | 轮询等待直到条件成立或超时 |
| 单测里连真实数据库 | 变成集成测试，还依赖环境 | 换 Mock，或移到 `*IT` |
| 为了覆盖率写 `assertNotNull(service)` | 行覆盖涨了，逻辑没验证 | 删掉，补真实分支 |

## 七、自检

```bash
mvn -q test
mvn -q org.jacoco:jacoco-maven-plugin:0.8.13:prepare-agent test org.jacoco:jacoco-maven-plugin:0.8.13:report
```

看 `target/site/jacoco/index.html`：红色行就是没走到的分支，逐行对照第一节的清单。清单上有的必须变绿，清单上没有的可以留红——但要能说清为什么不在 spec 里。
