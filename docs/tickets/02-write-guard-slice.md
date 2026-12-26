# 02: 写入与多语句防护：语句门 + mode=ro + query_only + authorizer

**What to build:** 给只读查询加纵深防护：语句门拒绝非 SELECT/WITH/白名单 PRAGMA、多语句与注释；SQLite 以 `mode=ro` 打开并启用 `query_only`；authorizer 拒绝写入动作、ATTACH、事务与危险 PRAGMA；所有拒绝都不得改动数据库文件。

**Blocked by:** 01-read-only-select-slice.md

**Status:** done

- [x] INSERT/UPDATE/DELETE/DDL/DROP/ALTER/ATTACH/DETACH/VACUUM/REINDEX/EXPLAIN 均抛 `ConnectorError` 且无写入。
- [x] `SELECT 1; DELETE ...`、`SELECT 1; SELECT 2` 与含 `--`/`/* */` 的 SQL 被拒绝。
- [x] `WITH ... DELETE/INSERT` 被 authorizer 拒绝；`PRAGMA writable_schema/journal_mode/query_only=OFF` 被拒绝。
- [x] 所有拒绝场景运行后，独立连接验证 users 行仍为 Ada/Grace、表仍为 audit_log/users。
- [x] `SELECT load_extension('evil.so')` 被拒绝，不返回成功。
