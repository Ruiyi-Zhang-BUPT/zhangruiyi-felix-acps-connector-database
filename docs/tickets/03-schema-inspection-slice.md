# 03: 模式探查：list_tables 与只读 PRAGMA

**What to build:** 在同一只读连接栈上增加 `deerflow.database.list_tables` 与只读 PRAGMA 白名单：列用户表/视图（排除 sqlite_ 内部表）、允许 `PRAGMA table_info('users')` 等只读探查。

**Blocked by:** 01-read-only-select-slice.md

**Status:** done

- [x] `list_tables` 返回 `{"tables": [{"name","type"}...]}`，包含 users/audit_log（table）与 active_users（view），不含 sqlite_% 内部表。
- [x] `PRAGMA table_info('users')` 返回 cid/name/type/notnull/dflt_value/pk 六列与 3 行，证明只读 PRAGMA 白名单可用。
- [x] 非白名单 PRAGMA 与带 `=` 的 PRAGMA 赋值形态被拒绝；`list_tables` 拒绝未知字段。
- [x] manifest 中两个能力都声明 ≥2 个 purposes 与合法字段；`capabilities()` 与 manifest 一致。
