# Research — deerflow.database

## 问题

如何用 Python 标准库 sqlite3 安全地实现只读查询（防写、防多语句、防危险 PRAGMA）？原 DeerFlow `database` 插件声明了什么？

## 一手来源

- SQLite 官方文档：URI filenames（`mode=ro`）— https://www.sqlite.org/uri.html
- SQLite 官方文档：PRAGMA query_only — https://www.sqlite.org/pragma.html#pragma_query_only
- Python 官方文档：sqlite3.Connection.set_authorizer — https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.set_authorizer
- DeerFlow 能力目录（本工作区）：`deerflow-enterprise/source/deer-flow/backend/packages/harness/deerflow/capabilities/builtin.json` 中 `database` 条目（原目录插件声明，source 指向 genai-toolbox；无 in-tree tool schema）。
- 用户任务约定：SQLite 文件/DSN via `DATABASE_URL`，只允许 SELECT/PRAGMA 安全限制，防写/多语句，返回列+rows 摘要。

## 调研结论（固定在 0.1.0 的行为）

- SQLite URI filename 支持 `?mode=ro`，打开后引擎层拒绝写入；`PRAGMA query_only=ON` 再提供连接级只读开关。
- Python `sqlite3` 的 `set_authorizer` 能在 prepare 阶段按动作码拒绝写操作与危险 PRAGMA（实测 `writable_schema`、`journal_mode`、`ATTACH`、CTE 里的 DELETE 均被拒）。
- `sqlite3.Connection.execute` 只接受一个语句，但为清晰报错仍在语句门里拒绝正文中的 `;`（末尾一个分号容忍）。
- `load_extension` 在默认未启用扩展加载的连接上也被拒绝；authorizer 也会拒绝该函数（实测）。
- `sqlite_master` 可枚举用户表/视图：`SELECT name, type FROM sqlite_master WHERE type IN ('table','view') AND name NOT LIKE 'sqlite_%'`。
- 原 DeerFlow `database` 条目只声明“连接 PostgreSQL、MySQL 等，查询与分析业务数据”，没有 in-tree schema；本项目按用户要求以 SQLite 只读实现落地，并在 README/spec 明确边界。

## 方法说明

本仓库由独立 connector 项目承接 DeerFlow 原 `builtin.json` 的 `database` 能力（用户 R-05：每个 connector 新立项）。
API 事实取自 provider 官方文档与原 DeerFlow 参考实现（`deerflow-enterprise/source/deer-flow/backend/packages/harness/deerflow/capabilities/` 下的 `business.py` 与 `builtin.json`）；
测试全部离线（HTTP 类 connector 用本地 loopback fixture，database connector 用临时 SQLite 文件），不依赖真实凭据或外网。此文件只记录调研结论，不包含任何协议实现。
