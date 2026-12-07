from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    SimpleDocTemplate, Paragraph, Spacer, PageBreak, Table, TableStyle, KeepTogether
)

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "output/pdf/AI全栈任务系统_公司课程精华教材.pdf"
OUTPUT.parent.mkdir(parents=True, exist_ok=True)

FONT = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
pdfmetrics.registerFont(TTFont("CN", FONT))

INK = colors.HexColor("#18324A")
BLUE = colors.HexColor("#0B7285")
LIGHT = colors.HexColor("#E8F4F5")
MUTED = colors.HexColor("#5A6B78")
WARM = colors.HexColor("#FFF4DF")
LINE = colors.HexColor("#CAD7DE")

styles = getSampleStyleSheet()
styles.add(ParagraphStyle(name="CNTitle", fontName="CN", fontSize=25, leading=34, textColor=INK, alignment=TA_LEFT, spaceAfter=10))
styles.add(ParagraphStyle(name="CNSub", fontName="CN", fontSize=12, leading=19, textColor=MUTED, spaceAfter=6))
styles.add(ParagraphStyle(name="PageTitle", fontName="CN", fontSize=20, leading=27, textColor=INK, spaceAfter=9))
styles.add(ParagraphStyle(name="Section", fontName="CN", fontSize=11.5, leading=17, textColor=BLUE, spaceBefore=5, spaceAfter=3))
styles.add(ParagraphStyle(name="Body", fontName="CN", fontSize=10.3, leading=16.2, textColor=INK, spaceAfter=5))
styles.add(ParagraphStyle(name="Small", fontName="CN", fontSize=8.3, leading=12.5, textColor=MUTED, spaceAfter=3))
styles.add(ParagraphStyle(name="TableHead", fontName="CN", fontSize=10.3, leading=16.2, textColor=colors.white, spaceAfter=0))
styles.add(ParagraphStyle(name="CNCode", fontName="CN", fontSize=8.8, leading=13.5, textColor=INK, leftIndent=5*mm, rightIndent=5*mm, borderColor=LINE, borderWidth=.5, borderPadding=6, backColor=colors.HexColor("#F7F9FA"), spaceAfter=6))
styles.add(ParagraphStyle(name="Question", fontName="CN", fontSize=10, leading=15.5, textColor=INK, leftIndent=5*mm, rightIndent=5*mm, borderColor=colors.HexColor("#E7BE72"), borderWidth=.6, borderPadding=6, backColor=WARM, spaceBefore=3, spaceAfter=5))
styles.add(ParagraphStyle(name="Cover", fontName="CN", fontSize=34, leading=46, textColor=INK, alignment=TA_LEFT, spaceAfter=16))
styles.add(ParagraphStyle(name="CoverSub", fontName="CN", fontSize=15, leading=24, textColor=BLUE, spaceAfter=12))

def P(text, style="Body"):
    return Paragraph(text, styles[style])

def page_box(label, text, color=LIGHT):
    t = Table([[P(label, "Section"), P(text, "Body")]], colWidths=[29*mm, 130*mm])
    t.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), color),
        ("BOX", (0,0), (-1,-1), .6, LINE),
        ("VALIGN", (0,0), (-1,-1), "TOP"),
        ("LEFTPADDING", (0,0), (-1,-1), 7),
        ("RIGHTPADDING", (0,0), (-1,-1), 7),
        ("TOPPADDING", (0,0), (-1,-1), 5),
        ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    return t

def footer(canvas, doc):
    canvas.saveState()
    canvas.setStrokeColor(LINE)
    canvas.line(22*mm, 16*mm, 188*mm, 16*mm)
    canvas.setFont("CN", 8)
    canvas.setFillColor(MUTED)
    canvas.drawString(22*mm, 10.5*mm, "AI全栈任务系统 · 公司课程精华教材 · 2026-11-24")
    canvas.drawRightString(188*mm, 10.5*mm, str(doc.page))
    canvas.restoreState()

pages = [
{
"unit":"单元一　可靠的数据与 API", "title":"1. 先画出一次请求的边界",
"problem":"前端提交任务后，系统做了哪些动作？如果只说“调用接口、写数据库”，排错时仍找不到问题发生在哪一层。",
"mechanism":"把链路分成五个可观察边界：接收输入、建立服务端身份、校验业务条件、提交数据库事务、返回稳定结果。每个边界都应有明确输入、输出和失败类型。分层不是为了文件好看，而是为了让错误有归属。",
"example":"POST /tasks 收到 title 与 source_id；服务端从已校验凭据取得 user_id；应用服务检查资料归属；数据库创建 task；响应返回 task_id、status 与可公开错误。日志用同一个 request_id/task_id 贯穿。",
"boundary":"不要把 HTTP 200 当成业务成功，也不要让客户端提交 role 决定权限。框架校验通过，只说明数据形状可接受，不说明用户有权操作这份资料。",
"check":"先不看答案：若数据库已提交，但响应在网络中丢失，客户端重试会发生什么？请标出它跨过了哪些边界。",
"source":"课件映射：AFABoot p34（项目结构、REST、数据访问与配置分层）。补充：[O-F2]。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"2. 输入校验与业务规则的分工",
"problem":"字符串长度正确、枚举合法，仍可能创建一条不该存在的任务。原因是“格式正确”和“业务允许”属于两层判断。",
"mechanism":"请求模型负责类型、必填项、长度和基本格式；业务服务负责状态迁移、资源归属和跨对象条件；数据库约束守住最后的不变量。三层可以有少量重复，因为它们面对的失败入口不同。",
"example":"请求模型拒绝空 title；业务服务拒绝普通用户为他人资料创建任务；数据库外键拒绝不存在的 source_id，唯一约束拒绝同一 operation_id 重复执行。API 把这些失败映射为稳定、可测试的错误。",
"boundary":"不要在路由函数中堆满 SQL 与权限判断。也不要只依赖前端禁用按钮，因为请求可以绕过界面直接发送。数据库错误不能原样泄露内部表名和连接信息。",
"check":"为“只有任务所有者可以查看任务”分别写出：请求层、业务层、数据库层各能做什么，哪一层负责最终授权？",
"source":"课件映射：AFABoot p34。补充：[O-F2]、[O-P2]。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"3. 服务端身份与资源归属",
"problem":"如果 API 接受 user_id 或 role 并直接相信它，调用者可把自己改成审批者。身份边界必须在业务数据进入之前建立。",
"mechanism":"本轮使用预置凭据：服务端验证凭据后映射出 user_id 与 role；业务对象记录 owner_id；每次读取和修改都用服务端身份检查归属。授权判断需要绑定具体资源与具体动作。",
"example":"普通用户凭据映射为 U1，只能读取 owner_id=U1 的 task。审批者凭据映射为 A1，可批准待审动作，但批准记录必须写入 approver_id、task_id 与 action_digest。",
"boundary":"这是本地教学场景的简化身份，不包含注册、密码找回、令牌轮换或企业单点登录。它仍必须证明客户端 role 字段不能提升权限。",
"check":"构造一个最小越权用例：U1 提交 task_id 属于 U2，同时把 role 写成 approver。预期在哪一步被拒绝？留下什么日志才够排错？",
"source":"课件映射：AFABoot p13（配置边界）、p44–46（流程与审计概念）。计划约束：总计划 2.2。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"4. 任务 ID 是跨层契约",
"problem":"没有稳定任务 ID 时，前端状态、日志、数据库记录、RAG 结果和 Agent 检查点无法可靠关联。",
"mechanism":"任务 ID 在创建时生成，随后成为跨层关联键。请求 ID 描述一次 HTTP 尝试，任务 ID 描述一项业务工作，操作 ID 描述一次需要去重的副作用。三者生命周期不同。",
"example":"同一任务查询可能产生多个 request_id；一次任务可能经历多次恢复，但 task_id 不变；模拟工具动作使用 operation_id，重试时仍相同，数据库唯一约束据此去重。",
"boundary":"不要拿时间戳或用户输入标题当主键。UUID 能降低碰撞风险，却不能自动提供幂等；幂等还需要稳定键、结果复用和并发竞争下的数据库约束。",
"check":"画一张三行表：request_id、task_id、operation_id 各由谁生成、持续多久、用于回答什么问题。",
"source":"课件映射：AFABoot p40（全局序列号作为内部案例，只取“稳定标识”思想）。补充：[O-P2]、[O-P4]。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"5. 表、主键与唯一约束",
"problem":"应用代码先查询“有没有”，再插入，两个并发请求仍可能同时看到“没有”。不变量必须落到能仲裁竞争的位置。",
"mechanism":"主键标识一行；外键保护引用存在；非空约束保护必需值；唯一约束保护业务中“不允许重复”的键。数据库在并发写入时统一仲裁，比单进程内存判断可靠。",
"example":"tasks(id, owner_id, status)；tool_actions(id, task_id, operation_id UNIQUE, result)。用 INSERT ... ON CONFLICT DO NOTHING 竞争创建，再按同一键读取既有结果。若使用普通 INSERT 触发唯一错误，当前事务会进入失败状态，必须回滚或回到 savepoint 后才能查询。",
"boundary":"唯一约束只覆盖定义的键。操作键应绑定服务端验证的 owner 与业务动作，并核对同键参数；否则另一用户可能复用键读到不属于自己的 task_id。数据库去重也不等于任意外部 API 能做到恰好一次。",
"check":"“同一用户一天只能创建一个同类任务”应使用什么唯一键？时区、撤销和补发会怎样改变这个规则？",
"source":"补充：[O-P2]、[O-P4]。课件中 OBASE p30 的约束比较仅作为比较维度，不采用 2017 产品能力结论。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"6. 事务保护共同成立的不变量",
"problem":"任务状态改成 completed，但结果行没写入；或动作记录已写，审批状态却没更新。半完成状态会让恢复逻辑失真。",
"mechanism":"事务把必须共同成功的一组数据库修改包装为一个提交单元。提交前的中间状态对其他事务不可见；失败时回滚。先写出业务不变量，再决定事务边界。",
"example":"完成任务时，同一事务内写 result、更新 task.status、记录 completed_at。任何一步失败都不提交。模拟工具动作的唯一记录也在数据库事务内完成。",
"boundary":"事务只保护同一数据库事务覆盖的修改。它不会自动撤回已经发送的邮件、HTTP 调用或文件上传。跨边界副作用需要幂等键、补偿或可核对状态。",
"check":"把“批准后调用外部工具并记录结果”拆成数据库内和数据库外两部分。指出一次崩溃可能落在哪些缝隙。",
"source":"补充：[O-P1]。课件映射：OBASE p10（WAL、提交和故障条件只取机制，不采产品承诺）。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"7. 并发更新会丢失谁的意图",
"problem":"两个请求都读到 pending，一个取消，一个批准。若它们只按 id 更新，后提交者可能覆盖前者决定。",
"mechanism":"把期望的旧状态放进更新条件：UPDATE ... WHERE id=? AND status='pending'。受影响行数为 0 时，说明状态已变化，需要返回冲突并重新读取。更严格的隔离级别是工具，不替代业务冲突规则。",
"example":"批准接口只允许 pending→approved；取消接口只允许 pending→cancelled。两个请求竞争时，数据库只接受一个状态迁移，另一个得到 409，而不是悄悄覆盖。",
"boundary":"Read Committed 下，每条语句看到开始时的已提交快照；并发更新等待后会重新检查条件。不要凭“用了事务”就推断所有读改写都无冲突。",
"check":"写出一条带旧状态条件的 SQL，并说明为什么只检查 status 而不检查 action_digest 可能仍批准了已经变化的动作。",
"source":"补充：[O-P3]。课件映射：JAVA并发 p15–16（可见性与原子性概念迁移，数据库语义另行核验）。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"8. 重试为什么可能重复执行",
"problem":"客户端超时并不说明服务端失败。服务端可能已经提交，只是响应丢失；盲目重试会创建两条任务或执行两次动作。",
"mechanism":"把结果分成明确失败、明确成功和结果未知。结果未知时，重试要携带同一个幂等键；服务端原子地创建或读取该键对应的结果。",
"example":"客户端生成 create_task_key；服务端把经验证的 owner_id、动作类型和 key 作为去重范围。用 ON CONFLICT DO NOTHING 后按同一键读取原 task_id，并核对请求参数摘要；同键参数变化则拒绝。对模拟工具同理保存 operation_id 与完成结果。",
"boundary":"普通 INSERT 违反唯一约束后不能在同一失败事务里直接查询，需回滚或使用 savepoint。幂等键需要容量和保留策略；真实外部工具若不支持幂等，仍有无法完全消除的窗口。",
"check":"列出三个失败点：提交前、提交后响应前、响应后客户端未记录。每个点重试时应观察到什么？",
"source":"课件映射：AFABoot p46（重试与恢复语义案例）。补充：[O-P2]、[O-P4]。"
},
{
"unit":"单元一　可靠的数据与 API", "title":"9. 一个可验证的后端闭环",
"problem":"“接口能跑”不足以证明可靠。需要一条小链路同时覆盖正常、权限、冲突和恢复证据。",
"mechanism":"最小闭环：迁移创建表；API 创建和查询任务；服务端身份限制归属；测试覆盖正常创建、越权、重复键和并发状态冲突；日志可用 task_id 定位。",
"example":"先用一条 curl 或测试创建任务，再用另一用户查询得到 404/403；相同幂等键重复创建仍返回同一 task_id；两个状态迁移只有一个成功；最后在新数据库重跑迁移和测试。",
"boundary":"这仍不是生产认证、审计平台或高并发压测。阶段证据要保存命令、版本、测试结果和本人解释，不因 AI 生成代码而自动通过。",
"check":"先写本人预测：四个测试各验证哪个不变量？若删除唯一约束，哪个测试应该失败？然后再运行。",
"source":"综合本单元。正式考核另用未预演修改，本页问题不是保留题。"
},
{
"unit":"单元二　并发与容量", "title":"10. 并发、并行与等待",
"problem":"把“同时处理很多请求”理解为“很多 CPU 同时计算”，容易把 I/O 等待、线程和协程混成一件事。",
"mechanism":"并发描述多个任务在时间上交错推进；并行描述同一时刻在多个执行资源上运行。Web 服务的大量时间在等待网络或数据库，并发可以利用等待间隙；CPU 密集计算需要独立进程、原生扩展或外部任务系统。",
"example":"FastAPI 请求 A 等数据库时，事件循环可推进请求 B；若 A 在事件循环中执行一秒纯 CPU 计算，B 也会被拖延。把阻塞 I/O 放到线程池可释放事件循环，但线程池自身仍有容量。",
"boundary":"async 不会让 CPU 计算自动并行，也不会把阻塞库变成非阻塞。并发结构增加取消、超时、共享状态和排错成本，只在等待或吞吐需求存在时使用。",
"check":"给出三个操作：异步 HTTP、同步文件读取、向量计算。分别说明它们会在哪里等待或占用 CPU。",
"source":"课件：JAVA并发 p3–5。补充：[O-Y1]、[O-F1]。"
},
{
"unit":"单元二　并发与容量", "title":"11. 原子性、可见性与互斥",
"problem":"看见最新值不代表“检查后修改”不可分割。课件对 volatile 的简化表述需要加上复合操作边界。",
"mechanism":"可见性回答一个执行者何时能观察到另一个执行者的写入；原子性回答一组操作是否会被中间观察或交错；互斥用同一把锁让临界区一次只有一个执行者。Java 的 volatile 建立特定可见性和顺序关系，但 count++ 仍是复合操作。",
"example":"两个 OS 线程读取 count=0，再各写 1，最终可能是 1。Python 的 threading.Lock 可保护同一进程内的线程临界区；asyncio.Lock 只协调同一事件循环中的协程任务，不用于 OS 线程同步。数据库行需要数据库事务、条件更新或数据库锁。",
"boundary":"Java 内存模型的“主内存/工作内存”是规范层抽象，不应画成每个变量都有固定物理副本。不要把一种语言的内存语义直接翻译到另一种语言。",
"check":"解释为什么“变量最新可见”仍不能保证库存扣减正确。分别给出内存内和数据库内的保护方法。",
"source":"课件：JAVA并发 p14–16、p49。核验：[O-J1]、[O-Y3]、[O-Y6]。"
},
{
"unit":"单元二　并发与容量", "title":"12. 线程池同时管理工作者和队列",
"problem":"线程数固定并不等于系统容量受控。无界队列可以一直积压，直到延迟或内存先崩溃。",
"mechanism":"线程池至少要同时考虑工作者数、队列容量、任务时长、到达速率、超时、拒绝策略与关闭。负载长期超过处理能力时，任何缓冲最终都会满。",
"example":"4 个线程，每个任务平均 2 秒，粗略服务能力约 2 个任务/秒。请求持续以 10 个/秒进入，队列每秒增加约 8 个。扩大无界队列只会推迟失败并增加等待时间。",
"boundary":"课件 p23 的 fixed pool 使用无界 LinkedBlockingQueue，maximumPoolSize 不会帮它在排队时扩容。线程越多也未必越快，数据库连接、下游容量和上下文切换会成为瓶颈。",
"check":"为一个只允许 10 个并发模型调用的服务，设计入口限制和过载响应。说明为什么不能只把线程池改成 100。",
"source":"课件：JAVA并发 p22–27、Socket OIO p32–35。核验：[O-J3]。"
},
{
"unit":"单元二　并发与容量", "title":"13. 阻塞调用会冻结事件循环",
"problem":"在 async 函数里调用同步 SDK、time.sleep 或大文件读取，语法看似异步，运行时仍会阻塞整个事件循环线程。",
"mechanism":"协程只在 await 到可挂起操作时让出执行权。阻塞函数不让出；可用框架的同步路径、asyncio.to_thread 或明确的执行器隔离。隔离之后仍要限制线程和任务数。",
"example":"模型 SDK 只有同步接口时，把它封装为普通 def 依赖或放入受控线程池；异步数据库驱动可直接 await。测试用一个慢调用加一个快速健康检查，观察后者是否被拖延。",
"boundary":"to_thread 适合隔离阻塞 I/O，不保证普通 Python CPU 密集工作并行加速。取消协程也不一定能停止已经在线程里运行的底层调用。",
"check":"先预测：在 async 路由中 time.sleep(2) 与 await asyncio.sleep(2) 对另一个请求有什么不同？再用并发测试核对。",
"source":"补充：[O-Y1]、[O-Y2]、[O-F1]。课件 NIO 的非阻塞思想只作概念桥梁。"
},
{
"unit":"单元二　并发与容量", "title":"14. FastAPI 的 def 与 async def",
"problem":"机械地把所有路由改成 async def，可能把同步阻塞库塞进事件循环；机械地全用 def，又可能失去原生异步库的好处。",
"mechanism":"当所调用库提供 awaitable 接口时使用 async def；当主要调用同步阻塞库时，可用普通 def 让框架在线程池执行。直接调用的普通辅助函数不会因为位于 FastAPI 项目中而自动进入线程池。",
"example":"async def 路由 await 异步 HTTP 与异步数据库；同步 PDF 解析函数由受控同步边界调用。用依赖注入隔离模型适配器，使测试可替换为固定响应。",
"boundary":"选择基于调用链，不基于“异步更先进”。混合边界要用压测和超时验证；线程池耗尽时普通 def 路由同样会排队。",
"check":"检查一个候选路由，从最内层 I/O 库向外标注哪些调用真正可 await，哪些会阻塞。由此决定路由形式。",
"source":"补充：[O-F1]、[O-Y1]。"
},
{
"unit":"单元三　I/O 与网络边界", "title":"15. 流、缓冲区与有效数据",
"problem":"缓冲区容量是 4096，不代表每次读取都有 4096 字节。忽略实际返回长度会把旧数据或空位当成新消息。",
"mechanism":"流提供有序字节；读取操作返回这次实际得到的长度。缓冲区用 position、limit、capacity 描述当前位置、有效边界与总容量。写入后切换为读取模式时，limit 应指向有效数据末尾。",
"example":"读取返回 n=137，只处理 buffer[0:137]。Java NIO 的 flip 把 limit 设为当前 position，再把 position 归零；Python 中常用 bytes 长度或 memoryview 切片表达同一边界。",
"boundary":"旧课件把传统流概括成“一次一个字节”，容易误解；InputStream 也支持字节数组读取。Buffer 机制可迁移，具体 API 不需在 Python 主线照搬。",
"check":"若第二次读取只返回 10 字节，却解码整个 4096 字节数组，会出现哪些错误？如何写一个最小复现？",
"source":"课件：NIO p6–10、p17–25，OIO p8、p17、p30。核验：[O-J5]、[O-J6]。"
},
{
"unit":"单元三　I/O 与网络边界", "title":"16. TCP 传的是字节流，不是消息",
"problem":"发送端调用两次 send，接收端不保证得到两次对应的 recv。两条消息可能合并，一条消息也可能拆开。",
"mechanism":"应用协议必须定义消息边界：固定长度、长度前缀、分隔符，或关闭连接表示结束。接收端维护累积缓冲区，循环解析完整消息，并保留下一条消息的多余字节。",
"example":"四字节大端长度 + JSON 负载。先循环读满 4 字节得到 N，再循环累积 N 字节。一次 recv 若得到 N 字节外加下一条消息开头，剩余字节留在缓冲区。",
"boundary":"课件 Socket 示例用 readLine/换行隐含分帧；换行必须经过转义或禁止出现在载荷中。HTTP 已定义自己的消息规则，业务 API 通常不需要自行设计裸 TCP 协议。",
"check":"设计一个测试，把两条消息拼在一次写入，再把一条消息拆成三次写入；解析器都应得到相同两条结果。",
"source":"课件：Socket OIO p9–17。补充：[O-Y5]。"
},
{
"unit":"单元三　I/O 与网络边界", "title":"17. 就绪通知不等于一次读写完成",
"problem":"Selector 告诉你“现在可以尝试”，不承诺读到完整消息，也不承诺一次 write 写完所有字节。",
"mechanism":"非阻塞通道的 read/write 可能返回 0 或部分长度。写端在本次可写回调中推进缓冲区；若返回 0 且仍有剩余，交还控制权并等待下一次可写通知，不能原地忙等。读端累积并按协议解析。",
"example":"SocketChannel 可写时尝试写，返回 128，但缓冲区还剩 900 字节；保留 position 并继续注册写就绪，稍后再写。读取返回 0 不是连接结束，-1 才表示流结束。",
"boundary":"旧 NIO Socket 课件混用了“非阻塞”和“异步”。Selector 是就绪通知模型；完成通知型异步 I/O 是另一种抽象。FastAPI 主线理解机制即可，不实现 Java Selector 服务器。",
"check":"指出以下状态的区别：连接就绪、读到部分请求、请求解析完成、业务处理完成、响应写完。为何需要分别记录？",
"source":"课件：NIO p15、p17–25；NIO Socket p15、p20、p23、p31。核验：[O-J4]。"
},
{
"unit":"单元三　I/O 与网络边界", "title":"18. 超时后常常是结果未知",
"problem":"连接超时、读取超时和业务超时发生在不同阶段。只返回一个“超时”会丢失故障定位和重试决策所需的信息。",
"mechanism":"分别设置连接、首字节、总体调用和业务截止时间；记录超时阶段与下游请求标识。超时只说明等待方没在期限内拿到结果，不证明对方没有执行。",
"example":"调用模型 30 秒超时：连接未建立可安全重试的概率较高；请求已发出但响应超时，服务端可能已计费或执行。重试使用同一请求键，并限制次数、退避和总截止时间。",
"boundary":"课件中“默认一直等待”和“唯一错误是超时”都过于绝对。DNS、连接拒绝、重置、协议错误、取消与资源耗尽都要分类。自己生成相同请求键不能保证模型供应商去重或免重复计费；必须以供应商明确契约为准，未支持时记录为结果未知并限制重试。",
"check":"为数据库、模型调用、模拟工具分别列出：超时后是否可直接重试、需要什么稳定标识、如何确认旧请求结果。",
"source":"课件：Socket OIO p20、p26；NIO Socket p16。项目映射：AFABoot p46。"
},
{
"unit":"单元四　韧性与配置", "title":"19. 限流与熔断解决不同问题",
"problem":"入口流量过大和下游持续失败都会让系统变慢，但保护动作不同。把两者混用会造成错误恢复。",
"mechanism":"限流控制进入系统或某资源的并发/速率，保护容量；熔断根据近期失败或慢调用暂停下游请求，给依赖恢复时间，并走明确降级。两者都需要观察窗口、阈值和恢复策略。",
"example":"模型适配器最多 10 个并发，超出返回 429 或排入有界队列；若模型连续失败超过阈值，短时间直接返回“服务暂不可用”，半开阶段只放少量探测请求。",
"boundary":"限流不能修复下游故障；熔断不能替代总容量管理。阈值必须基于服务目标和真实数据，本轮只实现最小超时与错误分类，不扩展完整治理平台。",
"check":"判断四个场景该用限流、熔断、超时还是幂等：突发 1000 请求、下游 90% 报错、单次调用卡住、客户端重复提交。",
"source":"课件：AFABoot p25–26。内部平台能力未验证，只取概念。"
},
{
"unit":"单元四　韧性与配置", "title":"20. 配置也有边界和版本",
"problem":"把数据库地址、业务阈值、密钥和代码默认值混在一个文件中，会让环境差异难以复现，也让敏感信息进入仓库。",
"mechanism":"区分运行资源配置、技术治理配置和业务配置；记录生效版本与来源；敏感值通过环境或密钥机制提供；启动时校验必需项，并在日志中只输出非敏感摘要。",
"example":"DATABASE_URL 属于运行环境；MODEL_TIMEOUT 属于技术策略；MAX_SOURCE_SIZE 属于业务规则。测试使用独立配置；启动信息记录应用版本、迁移版本和非敏感配置指纹。",
"boundary":"动态配置带来审计、回滚和一致性成本。本轮项目先用显式配置与重启生效，不为展示“高级”而增加配置中心。内部课件描述的平台能力与当前版本需公司另行确认。",
"check":"把项目的 8 个配置项分成三类，并标出哪些不能写入日志、哪些变更需要重新跑测试。",
"source":"课件：AFABoot p13、p27、p34。"
},
{
"unit":"单元五　容器与可复现交付", "title":"21. 镜像是包，容器是运行实例",
"problem":"把容器说成“小虚拟机”会掩盖进程、镜像层、主机内核和持久数据之间的边界。",
"mechanism":"镜像是只读分层包，包含应用和运行依赖；容器是从镜像启动的隔离进程及其可写层。停止或删除容器不应成为数据备份方案。",
"example":"FastAPI 镜像固定 Python 和依赖；启动容器时注入配置并连接 PostgreSQL。数据库数据放在受管理卷或外部服务，日志输出到标准输出并由运行环境收集。",
"boundary":"课件 p5 的资源百分比、启动时间和集群规模缺少测试条件，不纳入结论。macOS 上 Docker Desktop 还通过虚拟化环境运行 Linux 容器，不能用 Linux 主机直觉覆盖所有环境。",
"check":"删除 API 容器后，哪些东西应保留，哪些会消失？镜像、容器可写层、数据库卷、外部数据库分别说明。",
"source":"课件：K8S与Docker p6–8、p18。补充：[O-D2]。"
},
{
"unit":"单元五　容器与可复现交付", "title":"22. 构建命令与启动命令",
"problem":"把安装依赖放到每次容器启动，或把环境密钥烘进镜像，都会破坏可重复性和安全边界。",
"mechanism":"RUN 在构建镜像时执行并形成层；CMD 提供默认启动命令或参数；ENTRYPOINT 定义主要可执行程序。优先使用 exec 形式，让应用成为 PID 1 并正确接收终止信号。",
"example":"构建阶段安装锁定依赖并复制代码；运行阶段使用非 root 用户，ENTRYPOINT 启动服务，CMD 给出默认参数。开发环境可覆盖 CMD；必要时 --entrypoint 也能覆盖入口。",
"boundary":"课件 p21 的“ENTRYPOINT 不可变”错误。ADD 不是 COPY 的简单升级，远程 URL、自动解压和缓存语义会增加意外行为；普通文件优先 COPY。",
"check":"解释 RUN pip install、CMD [\"--port\",\"8000\"] 与 ENTRYPOINT [\"uvicorn\",...] 分别何时执行。",
"source":"课件：K8S与Docker p19–23。核验：[O-D1]。"
},
{
"unit":"单元五　容器与可复现交付", "title":"23. 持久数据需要独立恢复路径",
"problem":"镜像可重建不代表数据可恢复。docker export 也不会打包挂载卷内容，误用会产生一份看似完整的空备份。",
"mechanism":"应用镜像、运行配置、数据库模式和业务数据分别管理。业务数据用数据库自己的备份/恢复工具；卷是持久位置，不等于备份；恢复流程必须实际演练。",
"example":"代码与 Dockerfile 在版本库；迁移脚本重建模式；pg_dump 产生逻辑备份，恢复到新数据库后运行关键测试；记录备份时间、数据库版本和校验结果。",
"boundary":"课件 p20 把 docker save 和 export 的参数写成逗号分隔多对象，且未提示卷不包含在 export 中。镜像 save 不能替代数据库备份。",
"check":"设计一次恢复演练：从空数据库开始，恢复后用哪三条查询或测试证明任务、结果和动作去重记录一致？",
"source":"课件：K8S与Docker p20、p28–30。核验：[O-D2]、[O-D3]、[O-D4]、[O-P5]。"
},
{
"unit":"单元五　容器与可复现交付", "title":"24. 最小发布证据",
"problem":"“在我电脑上能跑”缺少环境、命令、版本和失败信息，暂停几天后连自己也难以恢复。",
"mechanism":"发布证据至少包括版本标识、依赖锁定、配置样例、迁移命令、启动命令、测试命令、健康检查和最近验证结果。诊断顺序从状态、日志、配置和依赖开始。",
"example":"在空目录按 README 创建环境、启动 PostgreSQL、运行迁移、启动 API、执行测试。记录 git 标识或交付版本、Python/PostgreSQL 版本、命令与结果。失败时保留最小复现。",
"boundary":"本轮干净本地环境可作为核心证据；额外 Docker 封装和新建 CI 是条件选项。Kubernetes get/describe/logs 的观察思路可借鉴，但不进入本轮实作。",
"check":"把“系统启动失败”拆成四个可独立验证的问题，每个问题写一条命令或可观察结果。",
"source":"课件：K8S与Docker p35；AFABoot p44–46。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"25. 时序图用于暴露失败窗口",
"problem":"文字流程常把“写动作记录”和“保存流程完成状态”压成一步，真正的崩溃窗口因此被隐藏。",
"mechanism":"时序图按参与者和时间顺序画消息。用 alt 表示批准/拒绝，用 opt 表示可选步骤，用 loop 表示受控重试。把数据库提交、外部副作用和检查点分别画出。",
"example":"API→图执行器→审批中断；审批者→恢复；执行器→工具数据库提交 action；故障注入；新进程→检查点恢复→按 operation_id 查询既有 action→标记完成。",
"boundary":"图不是装饰，也不需要覆盖所有类。只画当前核心困难及失败点。课件对关联箭头和组合菱形有不严谨表述，正文不依赖这些符号规则。",
"check":"在上述时序中插入三个故障点，并写出每个点恢复后允许出现的数据库行数与任务状态。",
"source":"课件：StarUML p13、p17、p19–24；AFABoot p46。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"26. 状态、审批与恢复必须绑定动作",
"problem":"若审批只绑定 task_id，等待期间动作参数被修改，旧批准可能授权了审批者从未看过的新动作。",
"mechanism":"待审批状态保存规范化动作及摘要；批准记录绑定 task_id、动作摘要、审批者和时间。恢复时服务端重新校验审批者、任务归属与摘要；动作变化使旧批准失效。",
"example":"待执行动作是 {type:'publish', document_id:'D1'}，生成 action_digest。前端修改为 D2 后摘要改变，恢复接口拒绝沿用旧批准，回到待审批。",
"boundary":"图状态持久化不等于业务授权。纯内存检查点不能证明进程重启恢复；检查点恢复也不能自动保证副作用只执行一次。",
"check":"列出恢复请求中必须由服务端重新读取的四项数据。哪些值可以由客户端提交但不能被信任？",
"source":"课件映射：AFABoot p46。补充：[O-L1]、[O-L2]。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"27. 副作用之前和之后都可能重放",
"problem":"流程节点可能在恢复时从头重跑。若副作用位于可重放代码中且没有稳定键，就会重复执行。",
"mechanism":"把副作用包装成可核对操作：稳定 operation_id 绑定任务与动作摘要；数据库唯一约束仲裁；重复调用返回既有结果。用 ON CONFLICT DO NOTHING 后查询，或在普通唯一错误后先回滚/savepoint，再查。故障注入覆盖“动作已提交、流程完成尚未保存”。",
"example":"第一次恢复插入 tool_actions 后立即终止进程。第二次恢复用同一 operation_id 执行 ON CONFLICT DO NOTHING，再读取并核对原结果，随后推进任务终态。断言表中只有一行。",
"boundary":"该结论只适用于受控的本地数据库模拟动作。真实支付、邮件或第三方 API 需要对方幂等支持、对账与补偿，不能承诺任意副作用恰好一次。",
"check":"先写崩溃后的原始判断：第二次恢复会经过哪些节点、哪条约束阻止重复、若查询旧结果失败应停在哪个状态。",
"source":"补充：[O-L2]、[O-P2]、[O-P4]。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"28. 日志用于检验假设",
"problem":"“系统报错了”不是可行动信息。排错需要先提出能被证伪的假设，再收集最少证据。",
"mechanism":"结构化日志至少带时间、级别、事件名、request_id/task_id、阶段、错误分类和安全摘要。先画数据流，找出最后一个已知成功边界，再构造最小复现。",
"example":"现象：恢复后任务停在 running。假设 A：检查点未提交；B：动作唯一冲突未处理；C：状态更新事务回滚。分别查询 checkpoint、tool_actions 和 task 状态，并用测试重放。",
"boundary":"不要记录令牌、完整私密文档或数据库连接串。日志数量不是质量；没有稳定事件名和关联 ID 的大量文本仍难以检索。",
"check":"针对一个 500 错误，先写三条按可能性排序的假设，每条指定一项能支持或否定它的证据，再看日志。",
"source":"课件：JAVA并发 p40–42（诊断工具思想）、K8S与Docker p35、AFABoot p44–46。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"29. 性能结论必须带比较条件",
"problem":"旧课件包含“12 倍性能差距”“某锁性能更好”“容器固定节省比例”等结论，但缺少可比环境或已随版本变化。",
"mechanism":"性能比较至少说明工作负载、数据规模、并发、硬件、软件版本、配置、预热、重复次数、指标和误差。先定义要优化的用户结果，再做对照。",
"example":"比较两个检索方案：固定同一语料和冻结的开发对照集，记录召回、引用正确率、拒答、P95 延迟和成本。选定方案后才运行未见验收集；若根据验收结果继续调整，另取等价未见集复核。",
"boundary":"OBASE p18 两组应用服务器数量和内存不同，不能把差异单独归因于数据库；2017 能力表也不能代表 2026 版本。内部平台功能图同样需要版本与环境确认。",
"check":"拿一个“方案 B 快 30%”的结论，列出你在采纳前必须追问的六个条件。哪项缺失会让结论完全不可用？",
"source":"课件案例：OBASE p18、p30；JAVA并发 p37、p45；K8S与Docker p5。"
},
{
"unit":"单元六　建模、恢复与评价", "title":"30. 从解释到创造的最小闭环",
"problem":"读完教材或做出演示不等于掌握。需要在受控范围中证明解释、实现、修改、排错和选择。",
"mechanism":"每期只考 1–2 项核心能力。本人先留下机制解释、修改方案和故障假设；再实现受控功能；接受未预演小变化；用日志和测试定位故障；最后定义标准、比较方案并说明取舍。",
"example":"针对“重复恢复不重复动作”：解释崩溃窗口；实现稳定键与唯一约束；把动作参数改为多一种类型；诊断故意删除冲突处理后的失败；比较数据库去重、内存标记与外部幂等。",
"boundary":"本教材的自检问题用于学习，不是正式保留题。AI 可以提示与协作，但 AI 直接给出的答案不能单独作为本人证据。中断后从最近可运行版本和唯一下一步继续。",
"check":"挑一个本周真实问题，按五类证据各写一句“通过时能观察到什么”。若一小时做不完，先拆出一个独立实验。",
"source":"依据：AGENTS.md、总计划 2.2。"
}
]

assert len(pages) == 30

story = []
story += [Spacer(1, 28*mm), P("AI 全栈任务系统", "Cover"), P("公司课程精华与必要基础", "CoverSub"),
          P("面向 Python · FastAPI · PostgreSQL · LangGraph 主线", "CNSub"), Spacer(1, 16*mm),
          page_box("用途", "从 10 份公司后端课件中提炼可迁移的工程机制，并补入理解任务系统所需的最小前置。正文 30 页，来源与纠错另附。"), Spacer(1, 6*mm),
          page_box("阅读方式", "按当前问题每次选读 1–2 个一页主题，用 20–30 分钟阅读并口头预测。首次编写并发测试或执行恢复演练另用 1 小时集中块。无需线性通读，不使用打卡。", WARM), Spacer(1, 6*mm),
          page_box("证据边界", "教材由 AI 整理，不能证明学习者已经掌握。核心能力仍须保留本人原始解释、未预演修改、故障诊断与取舍证据。"),
          Spacer(1, 18*mm), P("第一轮 · 2026-11-24", "CNSub"), PageBreak()]

story += [P("阅读地图", "CNTitle"), P("六个单元围绕同一条任务链展开。先由真实问题触发阅读，再回到项目验证。", "CNSub")]
toc = [
    ["单元", "正文页", "要解决的问题"],
    ["一　可靠的数据与 API", "1–9", "输入、身份、约束、事务、并发更新与幂等"],
    ["二　并发与容量", "10–14", "并发/并行、共享状态、线程池、事件循环与 FastAPI"],
    ["三　I/O 与网络边界", "15–18", "有效数据、TCP 分帧、部分读写与超时"],
    ["四　韧性与配置", "19–20", "限流、熔断、配置分类与版本"],
    ["五　容器与可复现交付", "21–24", "镜像/容器、启动、持久数据与发布证据"],
    ["六　建模、恢复与评价", "25–30", "时序图、审批、重放、日志、性能与五类证据"],
]
t = Table([[P(str(c), "TableHead" if i == 0 else "Body") for c in r] for i, r in enumerate(toc)], colWidths=[43*mm, 23*mm, 96*mm])
t.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,0),INK),("TEXTCOLOR",(0,0),(-1,0),colors.white),("GRID",(0,0),(-1,-1),.5,LINE),("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
story += [t, Spacer(1, 8*mm), P("建议使用顺序", "Section"), P("第一期先读 1–9、13–14、24、28、30；第二期按问题回读 8、18–20、28–30；第三期重点读 25–28。容器单元仅在需要干净环境复现时进入。"), P("每次选读 1–2 个一页主题，用 20–30 分钟阅读、口头解释和预测。首次编写并发测试、恢复演练或正式实现另用 1 小时集中块。若当前项目没有触发该问题，先跳过。"), PageBreak()]

for i, item in enumerate(pages, 1):
    story += [P(item["unit"], "CNSub"), P(item["title"], "PageTitle"),
              P("真实问题", "Section"), P(item["problem"]),
              P("机制", "Section"), P(item["mechanism"]),
              P("任务系统中的小例子", "Section"), P(item["example"]),
              P("适用边界", "Section"), P(item["boundary"]),
              P("先独立回答", "Section"), P(item["check"], "Question"),
              P("来源　" + item["source"], "Small"),
              P(f"正文 {i}/30", "Small"), PageBreak()]

appendices = [
 ("附录 A　来源标记说明", [
  ("公司课件", "[C-课件名 p页码] 表示原演示文稿的一基页码。正文采用的是机制摘要，不复制整页。旧 PPT 经 LibreOffice 转成 PPTX 后读取 XML；原生 PPTX 按 presentation.xml 的真实顺序读取。"),
  ("官方补充", "[O-代码] 表示官方文档。它用于纠正、限定或补齐课件，而非扩展成百科课程。核验日期均为 2026-11-24。"),
  ("内部现况", "AFA/AFABoot/OBASE 的功能图和产品能力只作为内部设计案例。当前版本、上线范围、公司标准和环境均未由本资料确认。"),
  ("未采用内容", "XML 无正文、只有图片或只有图表坐标的页面未据此作结论。旧 PDF 转换存在中文缺失，未用作事实来源。")]),
 ("附录 B　公司课件精华索引（一）", [
  ("JAVA并发编程", "p15 互斥与可见性；p16 volatile 边界；p23 线程池生命周期与队列；p49 缩小锁范围。用于单元 2。"),
  ("JVM简介", "p21 TLAB 作为减少共享热点的案例；p24 可达性与引用类型。只保留辅助理解，不进入主线考核。"),
  ("K8S与Docker入门", "p6 镜像构建/传输/运行；p21 Dockerfile 指令；p35 状态、细节、日志与进入环境的诊断顺序。用于单元 5。"),
  ("OBASE简介201708", "p10 多副本、选主、WAL 与多数提交用于说明故障条件；p30 能力比较维度用于说明选型标准。产品数据不作为当前事实。"),
  ("AFA5培训&AFABoot培训", "p13 配置分类；p25 限流；p26 熔断；p34 项目结构；p46 暂停、恢复、重试与断点。用于单元 1、4、6。")]),
 ("附录 C　公司课件精华索引（二）", [
  ("NIO", "p6 Channel/Buffer；p15 hasRemaining 循环；p17 position/limit/capacity；p22 flip。用于有效数据与部分写。"),
  ("OIO", "p8 字节/字符流；p17 缓冲与编码桥；p30 read 返回长度；p33 顺序/随机访问。"),
  ("基于NIO的Socket编程", "p15 部分读取；p20 Selector；p23 select 变体；p31 主循环。用于区分就绪与完成。"),
  ("基于OIO的Socket编程", "p9 连接生命周期；p13 流式接口；p26 accept 超时；p32 线程池。示例隐含换行分帧，正文已补边界。"),
  ("StarUML工具介绍", "p13 时序图组成；p17 消息类型；p19–24 交互片段；p30 类图。正文只用时序图表达故障窗口。")]),
 ("附录 D　官方来源（一）", [
  ("[O-P1]", "PostgreSQL 18 · Transactions · https://www.postgresql.org/docs/18/tutorial-transactions.html"),
  ("[O-P2]", "PostgreSQL 18 · Constraints · https://www.postgresql.org/docs/18/ddl-constraints.html"),
  ("[O-P3]", "PostgreSQL 18 · Transaction Isolation · https://www.postgresql.org/docs/18/transaction-iso.html"),
  ("[O-P4]", "PostgreSQL 18 · INSERT / ON CONFLICT · https://www.postgresql.org/docs/18/sql-insert.html"),
  ("[O-P5]", "PostgreSQL 18 · SQL Dump · https://www.postgresql.org/docs/18/backup-dump.html"),
  ("[O-F1]", "FastAPI · Concurrency and async/await · https://fastapi.tiangolo.com/async/"),
  ("[O-F2]", "FastAPI · Request Body · https://fastapi.tiangolo.com/tutorial/body/")]),
 ("附录 E　官方来源（二）", [
  ("[O-Y1]", "Python 3.12 · Developing with asyncio · https://docs.python.org/3.12/library/asyncio-dev.html"),
  ("[O-Y2]", "Python 3.12 · Coroutines and Tasks · https://docs.python.org/3.12/library/asyncio-task.html"),
  ("[O-Y3]", "Python 3.12 · asyncio Synchronization Primitives · https://docs.python.org/3.12/library/asyncio-sync.html"),
  ("[O-Y4]", "Python 3.12 · gc — Garbage Collector interface · https://docs.python.org/3.12/library/gc.html"),
  ("[O-Y5]", "Python 3.12 · Socket Programming HOWTO · https://docs.python.org/3.12/howto/sockets.html"),
  ("[O-Y6]", "Python 3.12 · threading Lock Objects · https://docs.python.org/3.12/library/threading.html#lock-objects"),
  ("[O-J1]", "Java SE 21 · JLS Chapter 17 Threads and Locks · https://docs.oracle.com/javase/specs/jls/se21/html/jls-17.html"),
  ("[O-J2]", "Java SE 21 · Exchanger · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/Exchanger.html"),
  ("[O-J3]", "Java SE 21 · ThreadPoolExecutor · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/util/concurrent/ThreadPoolExecutor.html"),
  ("[O-J4]", "Java SE 21 · SocketChannel · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/channels/SocketChannel.html"),
  ("[O-J5]", "Java SE 21 · InputStream · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/io/InputStream.html"),
  ("[O-J6]", "Java SE 21 · Buffer · https://docs.oracle.com/en/java/javase/21/docs/api/java.base/java/nio/Buffer.html")]),
 ("附录 F　官方来源（三）", [
  ("[O-D1]", "Dockerfile reference · https://docs.docker.com/reference/dockerfile/"),
  ("[O-D2]", "Docker volumes · https://docs.docker.com/engine/storage/volumes/"),
  ("[O-D3]", "docker container export · https://docs.docker.com/reference/cli/docker/container/export/"),
  ("[O-D4]", "docker image save · https://docs.docker.com/reference/cli/docker/image/save/"),
  ("[O-K1]", "Kubernetes components · https://kubernetes.io/docs/concepts/overview/components/"),
  ("[O-L1]", "LangGraph persistence · https://docs.langchain.com/oss/python/langgraph/persistence"),
  ("[O-L2]", "LangGraph interrupts · https://docs.langchain.com/oss/python/langgraph/interrupts"),
  ("[O-J7]", "Oracle JDK GC Guide · Class Metadata / PermGen removal · https://docs.oracle.com/en/java/javase/25/gctuning/other-considerations.html#GUID-9C1D93D0-2919-4D49-B236-C12F738D7DFA"),
  ("[O-J8]", "Oracle JDK 21 Migration Guide · CMS removed in JDK 14 · https://docs.oracle.com/en/java/javase/21/migrate/removed-tools-and-components.html"),
  ("[O-U1]", "OMG UML 2.5.1 specification · §§11.2.3, 11.5.4 · https://www.omg.org/spec/UML/2.5.1/PDF")]),
 ("附录 G　纠错与限定（一）", [
  ("错误", "JAVA并发 p36 称 JDK6 后 Exchanger 支持一次多线程交换。官方 API 仍定义为每次在两个线程间配对；多线程可共享同一交换器，但每次交换不是多方屏障。[O-J2]"),
  ("错误", "K8S与Docker p21 称 ENTRYPOINT 不可变。Docker 官方说明运行时可用 --entrypoint 覆盖。[O-D1]"),
  ("错误/命令", "K8S与Docker p20 给 docker export 传入逗号分隔多个容器。官方命令面向单个容器，而且不导出挂载卷内容。[O-D3]"),
  ("过时", "JVM p22 的永久代在 JDK 8 已移除并由元空间承担类元数据；p32 的 CMS 在 JDK 14 已移除。[O-J7][O-J8]"),
  ("过度泛化", "JVM p24 称几乎没有主流语言使用引用计数。CPython 使用引用计数并以循环垃圾回收补充。[O-Y4]"),
  ("表述不严谨", "NIO p13 容易让人以为一次 write 完成全部输出；SocketChannel 官方契约允许只写部分甚至返回 0。[O-J4]")]),
 ("附录 H　纠错与限定（二）", [
  ("缺少条件", "JAVA并发 p37 的‘Lock 性能更好’缺少 JDK、竞争模式和基准；只保留可中断、超时、公平与 Condition 等可验证差异。[O-J1]"),
  ("缺少条件", "K8S与Docker p5 的资源、启动时间和集群规模固定对比没有负载与硬件条件，不采纳数字。p27 的单一 master 也不应作为生产硬限制。[O-K1]"),
  ("缺少条件", "OBASE p10 的‘少于三台损坏不丢数据不停服务’缺少节点数、副本放置、故障域、同步进度和多数派条件。"),
  ("不可比", "OBASE p18 的数据库性能比较使用不同应用服务器数量和内存，不能把 12 倍差异单独归因于数据库。"),
  ("历史快照", "OBASE p30 能力表来自 2017；AFA p44–46 是内部产品/蓝图材料。均不作为 2026 现况或上线保证。"),
  ("UML符号", "StarUML p34 把关联写成总带箭头；规范允许可导航、不可导航或未指定。p36 的共享/组合菱形应位于表示整体的聚合端。正文只采用时序图所需符号。[O-U1]")]),
 ("附录 I　取舍与后续资料", [
  ("本册保留", "约束、事务、并发、I/O、网络边界、容量、配置、容器、建模、恢复和评价。这些能直接帮助任务系统设计与排错。"),
  ("本册压缩", "JVM GC 细节、Java 并发类族、完整 Socket 编程、Kubernetes 资源清单、内部产品操作。它们不是当前岗位主线。"),
  ("本册未覆盖", "RAG 切分/检索/引用评测、模型结构化输出、LangGraph API 实作。公司课件没有足够可靠内容，后续按项目问题使用官方资料另做短单元。"),
  ("阅读停止条件", "能用自己的话解释当前问题，并能预测一个小实验结果时停止阅读，转入实现。若解释失败，只补对应页，不重读整册。"),
  ("中断恢复", "记录读到的主题、尚未回答的问题和项目中的下一动作。暂停一两天后先运行最近版本，再继续唯一下一步，不补课时。")])
]

for title, rows in appendices:
    story += [P(title, "CNTitle"), P("本附录用于追溯和纠偏，不要求背诵。", "CNSub")]
    for label, text in rows:
        story += [page_box(label, text, LIGHT if "错误" not in label else WARM), Spacer(1, 3*mm)]
    story += [PageBreak()]

doc = SimpleDocTemplate(str(OUTPUT), pagesize=A4, leftMargin=22*mm, rightMargin=22*mm, topMargin=20*mm, bottomMargin=22*mm, title="AI全栈任务系统：公司课程精华与必要基础", author="AI Professor")
doc.build(story, onFirstPage=footer, onLaterPages=footer)
print(OUTPUT)
