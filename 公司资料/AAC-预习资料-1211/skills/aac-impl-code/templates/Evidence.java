package %BASE_PACKAGE%.support;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.SerializationFeature;

import java.io.IOException;
import java.io.UncheckedIOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.time.Instant;
import java.util.LinkedHashMap;
import java.util.Map;

/**
 * 证据落盘工具。用例把断言依据写到 {@code <变更目录>/qa/evidence/{TC-ID}/}，供对账脚本核对。
 *
 * 为什么落盘而不是打日志：断言要有依据。日志会被忽略、被截断、被改写，
 * 落盘文件是执行时的快照，事后可复核，也能被 check_tc.py 判"声明了却没交"。
 *
 * 目录不许放 target/：对账前常要先 mvn clean，跑一次就把上一轮证据清空。
 *
 * 用法：
 *   Evidence ev = Evidence.of("TC-ORD-001");
 *   ev.query("before", "order_count", SQL_COUNT_BY_USER, countBefore, uid);
 *   ...
 *   ev.query("after", "order_count", SQL_COUNT_BY_USER, countAfter, uid)
 *     .json("response", body).flush();
 *
 * 优先用 {@link #query}（带 SQL 与参数，可复算），而不是 {@link #value}（只有值，
 * 分不清是查出来的还是照着期望抄的）。
 *
 * 配置：failsafe 的 argLine 里传 {@code -Dqa.evidence.dir=.aac/{change_id}/qa/evidence}，
 * 与 check_tc.py 的推断路径一致。不传则落 .aac/evidence，多个变更并行时会串。
 */
public final class Evidence {

    private static final ObjectMapper MAPPER = new ObjectMapper()
            .enable(SerializationFeature.INDENT_OUTPUT);

    private static final Path ROOT = Path.of(
            System.getProperty("qa.evidence.dir", ".aac/evidence"));

    private final String tcId;
    private final Map<String, Map<String, Object>> phases = new LinkedHashMap<>();

    private Evidence(String tcId) {
        this.tcId = tcId;
    }

    public static Evidence of(String tcId) {
        return new Evidence(tcId);
    }

    /** 记一个键值，phase 取 before / after / meta 等，决定落到哪个文件。 */
    public Evidence value(String phase, String key, Object value) {
        phases.computeIfAbsent(phase, k -> new LinkedHashMap<>()).put(key, value);
        return this;
    }

    /** 记一条查询结果，附带 SQL 与参数，复核者能照着重放。 */
    public Evidence query(String phase, String name, String sql, Object result, Object... args) {
        Map<String, Object> entry = new LinkedHashMap<>();
        entry.put("sql", sql);
        entry.put("args", args);
        entry.put("result", result);
        entry.put("at", Instant.now().toString());
        return value(phase, name, entry);
    }

    /** 保存任意对象的 JSON 表示，如响应体。 */
    public Evidence json(String name, Object payload) {
        write(name.endsWith(".json") ? name : name + ".json", toJson(payload));
        return this;
    }

    public Evidence text(String name, String content) {
        write(name, content);
        return this;
    }

    /** 把捕获的快照一次性写盘。忘记调用等于没交证据。 */
    public void flush() {
        phases.forEach((phase, content) -> write(phase + ".json", toJson(content)));
    }

    private String toJson(Object payload) {
        try {
            return MAPPER.writeValueAsString(payload);
        } catch (IOException e) {
            throw new UncheckedIOException("证据序列化失败: " + tcId, e);
        }
    }

    private void write(String name, String content) {
        try {
            Path dir = ROOT.resolve(tcId);
            Files.createDirectories(dir);
            Files.writeString(dir.resolve(name), content == null ? "" : content, StandardCharsets.UTF_8);
        } catch (IOException e) {
            throw new UncheckedIOException("证据写入失败: " + tcId + "/" + name, e);
        }
    }
}
