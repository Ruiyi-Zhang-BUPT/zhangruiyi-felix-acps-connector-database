# Spec — deerflow.database (acps_connector_database)

> 来源：DeerFlow 原 `builtin.json` / 原 in-tree 业务能力语义，以及 `docs/research.md` 记录的一手来源。
> 发布方式：本地仓库（独立项目，`main` 分支），未 push；票据在 `docs/tickets/`。

## Problem Statement

DeerFlow 的 `database` 能力原为指向外置工具链（PostgreSQL/MySQL 等）的目录插件，没有 ACPs 原生能力、没有 in-tree schema，也不受共享 runtime 的 consent/audit/policy 治理。用户要求原目录插件能力全部 ACPs 原生重写、拆为独立 connector 项目（R-04/R-05），且不能以删除/停用代替；同时要求在 connector 内提供 SQLite 文件/DSN 的只读 SQL 查询。

## Solution

提供独立 repo `zhangruiyi-felix-acps-connector-database`：manifest 声明 `deerflow.database.query` 与 `deerflow.database.list_tables`，用标准库 sqlite3 对本地 SQLite 执行只读查询（语句门 + mode=ro + query_only + authorizer 纵深防护）；缺 `DATABASE_URL` 抛 `CAPABILITY_UNAVAILABLE`；共享 runtime 经 `ACPS_CONNECTOR_SPECS` 装载并治理。

## User Stories

1. 作为数据分析者，我想对配置的本地 SQLite 数据库执行只读 SELECT，以便查看业务数据。
2. 作为数据分析者，我想拿到 `columns`、`rows`、`row_count` 与 `truncated`，以便可靠地展示结果与是否还有更多行。
3. 作为调用方，我想用 `params` 绑定 `?` 占位符，以便不把用户输入拼进 SQL。
4. 作为调用方，我想用 `max_rows`（1–1000，默认 100）限制返回行数，以便保护响应大小。
5. 作为调用方，我想使用只读 CTE（`WITH ... SELECT`），以便书写更复杂的分析查询。
6. 作为数据分析者，我想用白名单只读 PRAGMA（如 `table_info('users')`）查看表结构，以便理解模式。
7. 作为数据分析者，我想用 `list_tables` 看到用户表与视图（排除 sqlite_ 内部表），以便快速定位数据。
8. 作为安全审查者，我想让 INSERT/UPDATE/DELETE/DDL/ATTACH/VACUUM/REINDEX 等多语句与写操作全部被拒绝，且数据库文件不被改变。
9. 作为安全审查者，我想让危险 PRAGMA（writable_schema、journal_mode、query_only=OFF）与 CTE 包裹的写入被拒绝，以便只读保证不依赖单一检查。
10. 作为 runtime 使用者，我想在未配置 `DATABASE_URL`、文件不存在、使用 `:memory:` 或其它数据库 scheme 时收到 `CAPABILITY_UNAVAILABLE`，以便诚实失败。
11. 作为调用方，我想在 sql 为空、过长、含多语句/注释、params 非法、max_rows 越界或出现未知字段时收到 `ConnectorInputError`，以便在查询前失败。
12. 作为调用方，我想在 SQLite 拒绝查询（语法错误/无此表/authorizer 拒绝）时得到 `ConnectorError`，以便 runtime 记错误审计而不是成功。
13. 作为 runtime 装载方，我想让 manifest 通过 `ACPS_CONNECTOR_SPECS` + `load_manifests` 校验，以便能力目录出现两个 `deerflow.database.*` 能力且 `origin` 为 `deerflow.database`。
14. 作为集成者，我想在仓库内看到红→绿测试证据与本地 SQLite fixture 测试，以便不依赖外部数据库也能复核只读保证。

## Implementation Decisions

- 两个能力 id 固定为 `deerflow.database.query` 与 `deerflow.database.list_tables`（connector_id = `deerflow.database`）；只读。
- `DATABASE_URL` 解析仅接受 `sqlite:///` 前缀（三斜杠相对、四斜杠绝对）、纯本地文件路径；拒绝含 `?`/`#` 的 DSN、`:memory:`、其它 `scheme://`。
- 每次 invoke 新开只读连接（`path.as_uri() + "?mode=ro"`, `uri=True`），执行 `PRAGMA query_only=ON`，安装 authorizer，随后关闭连接；连接失败映射为 `ConnectorUnavailableError`。
- 语句门：去空白后去掉一个末尾 `;`；仍含 `;` 或 `--`/`/*`/`*/` 拒绝；首关键字仅 SELECT、WITH 与白名单 PRAGMA；PRAGMA 仅接受 `name` 或 `name('arg')` 形态且 name 在白名单。
- authorizer：放行 `SQLITE_SELECT`、`SQLITE_READ`、`SQLITE_FUNCTION`、`SQLITE_RECURSIVE`，以及白名单 PRAGMA；其余（含 INSERT/UPDATE/DELETE/DDL/ATTACH/TRANSACTION 等）一律 DENY。
- 返回形状 `{"columns", "rows", "row_count", "truncated"}`；行用 list-of-lists 与 columns 按位置对应；BLOB → `base64:` 字符串；非有限浮点 → null；默认 100 行、最大 1000 行。
- `params` 只接受 string/number/boolean/null 的数组（≤100 个）；`max_rows` 只接受非 bool 整数 1–1000。
- 错误分层：`ConnectorInputError`（输入/语句门/PRAGMA 白名单）、`ConnectorError`（SQLite 执行/authorizer 拒绝/无结果集）、`ConnectorUnavailableError`（缺 DSN/文件不存在/不支持 scheme；`code = CAPABILITY_UNAVAILABLE`，消息前缀）。
- 声明：`query` purposes `[data.analytics.read, ops.reporting]`、`sensitive_personal`、`allow_raw_sensitive=false`、retention 7 天；`list_tables` purposes `[data.schema.inspect, ops.reporting]`、`internal`、`allow_raw_sensitive=false`、retention 7 天。
- `capabilities()` 返回深拷贝；manifest 与模块内声明由测试断言一致。

## Testing Decisions

- 公共 seam：`CONNECTOR.capabilities()`、`CONNECTOR.invoke(capability_id, payload)`，以及 manifest + 共享 runtime `load_manifests`。只断言外部可观察行为：返回的列/行、异常类型与消息、数据库文件是否被改动。
- 本地 seam：pytest `tmp_path` 下的真实 SQLite 文件（`sqlite3` 建 users/audit_log/active_users），monkeypatch `DATABASE_URL`；测试结束后用独立连接检查数据未变。
- 覆盖：SELECT 列/行、末尾分号、参数绑定、只读 CTE、行上限与 truncated、白名单 PRAGMA、BLOB 编码、list_tables（表+视图）；21 类写/危险语句被拒且数据不变；非法 payload；缺/空/不存在/不支持 DSN；`capabilities()` 防篡改；manifest↔`capabilities()` 一致；共享 loader 装载。
- 预期值来自 fixture 的已知数据与 SQLite 文档（独立来源），不由被测代码计算。
- TDD 证据：`docs/evidence/red.txt`（实现前 `ModuleNotFoundError`）→ `docs/evidence/green.txt`（59 passed）。
- CI：GitHub Actions 在 Python 3.12 与 3.13 上运行测试；runtime 契约测试在未提供 `acps_refactored` 时 `importorskip`。

## Out of Scope

- 不支持 PostgreSQL/MySQL 等其它数据库（无驱动、无网络连接）。
- 不支持写操作、事务脚本、多语句、SQL 注释与 UDF/扩展加载。
- 不做结果缓存、查询超时中断（只依赖 SQLite 与单语句轻量查询）、跨页遍历。
- 不实现 consent/audit/policy（由共享 runtime 负责），不自行返回 allow/deny。
- 不包含任何非 ACPs 的协议服务端、SDK 或端点。

## Further Notes

- 真实外部数据库未提供：本地 SQLite fixture 只验证只读行为，不代表生产数据源可用。
- 只读保证是分层的：语句门 + `mode=ro` + `query_only` + authorizer；语句门偏保守（字面量中的分号/注释也拒绝）。
- `sensitive_personal` 是 query 能力声明上限；运行时如对结果做 MASK（allow_raw_sensitive=false），敏感值会被脱敏后才返回。
