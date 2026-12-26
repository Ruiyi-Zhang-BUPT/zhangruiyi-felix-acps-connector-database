# 01: 只读 SELECT 查询纵切：DSN 解析 → sqlite3 → 列/行摘要 → runtime 装载

**What to build:** 第一发 tracer bullet：manifest 声明 `deerflow.database.query`；解析 `DATABASE_URL` 打开本地 SQLite，执行单条只读 SELECT，支持 `params` 绑定与 `max_rows` 截断，返回 columns/rows/row_count/truncated；缺 DSN 或不支持的 DSN 抛 `CAPABILITY_UNAVAILABLE`；manifest 可被共享 runtime loader 装载。

**Blocked by:** None (can start immediately)

**Status:** done

- [x] `load_manifests` 成功装载 manifest，`connector_id == deerflow.database`、`capability_count == 2`、`capabilities()` 与 manifest 一致。
- [x] `sqlite:///` DSN 与纯文件路径均可读取本地 SQLite；SELECT 返回 `columns`、`rows`、`row_count`、`truncated`。
- [x] `?` 占位符 + `params` 绑定生效；末尾分号可容忍；只读 CTE `WITH ... SELECT` 可执行。
- [x] `max_rows`（1–1000，默认 100）截断时 `truncated=true`；超限/非整数抛 `ConnectorInputError`。
- [x] 缺 `DATABASE_URL`、空值、文件不存在、`:memory:`、其它 scheme 抛 `ConnectorUnavailableError`（`code=CAPABILITY_UNAVAILABLE`）。
