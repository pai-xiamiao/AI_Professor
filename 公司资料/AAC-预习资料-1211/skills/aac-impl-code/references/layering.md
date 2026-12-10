# 每层只做自己那层的事

> 本文是 Java + Spring 的一种**参考分层**，不是技能的强制要求。工程用六边形、按功能分包、甚至没有 Controller 时，按工程约定来；不变的只有判断标准——每层只做自己那层的事。

判断一段代码放错没放错，只用一问：**去掉其他层，这段逻辑还成立吗？**

## Controller

只做四件事：绑入参、校验格式、调 Service、包信封。返回类型必须是统一信封。

| 反例 | 问题 |
|---|---|
| `public List<ItemVO> list()` | 前端拿到裸数组，`success` / `message` 全丢，与其他接口不一致 |
| `try { ... } catch (Exception e) { return ApiResponse.error(e.getMessage()); }` | 入口层自建错误响应，绕过全局处理器，日志级别与脱敏都失控 |
| `if (user.getRole() != ADMIN) return ...;` | 业务判断写进入口层，换个入口就要重写一遍 |
| 把 `@Transactional` 加在 Controller 方法上 | 事务边界跟着 HTTP 层走，Service 被别处复用时没有事务 |

Controller 的方法体理想情况只有一行：`return ApiResponse.success(service.xxx(...));`。

## Service

业务判断、权限、事务、异常都在这里。

| 反例 | 问题 |
|---|---|
| 返回 `null` 表示"没找到" | 调用方分不清"没找到"和"忘了设值"，且无法带 reasonCode |
| `catch (Exception e) { log.error(...); }` 后继续返回成功 | 失败被吞，前端以为成功 |
| 写方法没加 `@Transactional` | 多表写入其中一步失败，前面已提交 |
| 读方法加了 `@Transactional` | 无谓地占连接，长查询会把连接池拖住 |
| 事务方法里调远程接口或发消息 | 远程慢一点，事务就变长事务，且回滚不回滚远程副作用 |
| `throw new RuntimeException("参数错误")` | 全局处理器只能归为系统异常，日志级别错、reasonCode 缺失 |

异常只抛业务异常（携带 reasonCode）。技术异常包装后上抛，不原样穿透。

## Mapper

单表 CRUD 用条件构造器；复杂查询写 XML，参数只用 `#{}`。

| 反例 | 问题 |
|---|---|
| `@Select("SELECT * FROM t WHERE name = '${name}'")` | 注入风险；`SELECT *` 还会让加字段后行为漂移 |
| 在 Service 里 for 循环逐条查 | N+1，数据量一上来就超时 |
| 把业务过滤条件拼进 XML 的 `if` 里 | 条件随调用方变化，SQL 变得不可预测，也无法索引 |

## DTO

Request 与 Response 都是对外形状，与实体分开。

| 反例 | 问题 |
|---|---|
| 实体直接作为入参或出参 | 库表加个内部字段就自动暴露给前端；校验注解也会污染实体 |
| Response 复用实体，多返回了 8 个字段 | 前端能读到不该读的数据，且无法独立演进 |
| 用 `Map<String, Object>` 当返回 | 字段名与类型失去约束，前端只能猜 |
| 手写 `BeanUtils.copyProperties` | 字段名一改就静默丢值，编译期发现不了 |

字段少时直接 `new XxxResponse(...)`；字段多时写显式转换方法，让编译期帮你检查。

## 实体

与表一一对应，只放字段与访问器。

- `@TableName` / `@TableId` 显式声明，不靠命名推断
- jsonb 列用 `String` 承载时，要配好类型处理器，否则写进去的是带转义的字符串
- 枚举以 `name()` 存字符串
- 不在实体里放业务方法，也不要塞 `@Transient` 的计算字段当接口出参

## 错误码

集中定义，业务代码只引用常量。

| 反例 | 问题 |
|---|---|
| 业务代码里写 `"QUESTION_INVALID"` 字面量 | 拼错不报错，前端收到无法识别的码 |
| 两种处置方式共用一个码 | 前端只能按消息文本分支，改文案就崩 |
| 一个码对应多种场景 | 排查时无法区分 |

HTTP 状态与 reasonCode 的对应关系在 spec 的错误表里，实现时保持一致：spec 说 400 就不要返 409。

## 事务

- 只有写方法加，且写 `rollbackFor = Exception.class`
- 事务方法不要是 `private`，也不要同类自调用（代理不生效）
- 事务内不做远程调用、不投递消息
- 超过 5 秒的写路径要拆，长事务会锁住行

## 分页

请求 `page` / `pageSize`，响应 `items` / `total`；`pageSize` 有上限，缺省值写在参数上。

```java
@GetMapping
public ApiResponse<HistoryResponse> history(
        @RequestParam(defaultValue = "1") @Min(1) Integer page,
        @RequestParam(defaultValue = "20") @Max(100) Integer pageSize) {
```

`total` 为 0 时返回空列表，不要返回 `null`。

## 日志

- 入口层不打业务日志，全局处理器负责异常日志
- 业务异常用 WARN，系统异常用 ERROR，校验失败用 INFO
- 日志里不出现令牌、密码、完整身份证号；SQL 参数只记录条件，不记录值
- 不用 `System.out`，不用字符串拼接拼日志

## 自测时最容易漏的两处

1. **错误分支没走**：只测了 200，403 与 400 从没触发过。spec 的错误表里有几行，就该有几次手工验证。
2. **信封没对**：手工调一次接口，比对 `success` / `data` / `message` 三个字段，以及空结果时 `data` 是 `null` 还是 `[]`——这与 spec 不一致时，前端一定要改代码。
