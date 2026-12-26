# zhangruiyi-felix-acps-connector-database

ACPs-native connector，重写 DeerFlow `builtin.json` 的 `database` 能力：对本地 SQLite 执行只读 SQL 查询并返回列与行摘要（写防护纵深）。
原 MCP-only 能力重写为 ACPs 原生 connector；本仓库不包含任何 MCP/A2A 协议实现、SDK 或端点。

- Connector id: `deerflow.database`
- Manifest: `acps-connector.json`（schema `acps-r-connector/v0.2`，api_version `acps-r-connector-api/v0.2`）
- Entrypoint: `acps_connector_database:CONNECTOR`
- Version: `0.1.0`
- Provider AIC: `1.2.156.3088.1.1.34C2.478BDF.3GF546.0JU4`（默认 AIC salt `0x1234` 下可校验）

## 用途

只读 SQL 查询。配置 `DATABASE_URL` 指向本地 SQLite 文件，`query` 能力执行单条 `SELECT` / `WITH ... SELECT` / 白名单只读 `PRAGMA`，`list_tables` 列出用户表与视图。写入、多语句、注释、ATTACH 与非白名单 PRAGMA 一律拒绝。原 DeerFlow 的 `database` 插件面向 PostgreSQL/MySQL 等（原为外置 plugin，无 in-tree schema）；本项目按用户要求在 ACPs 原生 connector 中先支持 SQLite 文件/DSN 的只读查询。

## 安装

要求 Python >= 3.12；运行时零第三方依赖（仅标准库）。

```bash
python -m pip install .          # 或 pip install -e .
```

安装后 entrypoint 模块 `acps_connector_database` 在 runtime 的 Python 环境中可 import；也可不安装，只要 `PYTHONPATH=<repo>/src`。

## 环境变量

凭据只在 connector 进程环境中读取，**不**作为 payload 字段、不写入结果或错误消息。

| 变量 | 必填 | 说明 |
|---|---|---|
| `DATABASE_URL` | 是 | `sqlite:////abs/path.db`、`sqlite:///relative.db` 或本地 SQLite 文件路径；拒绝 `:memory:`、查询参数与其它数据库 scheme |

缺必填变量时 `invoke` 抛 `ConnectorUnavailableError`：`code == "CAPABILITY_UNAVAILABLE"`，消息以 `CAPABILITY_UNAVAILABLE:` 开头；不发出任何请求，不假成功。

## Capabilities

| capability id | allowed_purposes | max_data_class | allow_raw_sensitive | retention_days |
|---|---|---|---|---|
| `deerflow.database.query` | data.analytics.read, ops.reporting | sensitive_personal | false | 7 |
| `deerflow.database.list_tables` | data.schema.inspect, ops.reporting | internal | false | 7 |

- `capabilities()` 返回与 manifest `capabilities` 完全一致的 list（runtime loader 逐字段对比）。
- 声明的 purpose 用于 runtime 的 purpose 匹配；capability 自身不返回 allow/deny，也不读写 consent/audit store。
- invoke 只接受声明的字段；未知 capability、未知字段、错误类型、越界值抛 `ConnectorInputError`（`ConnectorError` 且是 `ValueError`）。
- 错误类型：`ConnectorError(RuntimeError)` 为基类；`ConnectorInputError(ConnectorError, ValueError)` 为输入/契约错误；`ConnectorUnavailableError(ConnectorError)` 表示凭据/配置缺失。

## 行为

- `deerflow.database.query(sql, params?, max_rows=100)`：执行单条只读 SQL；`max_rows` 1–1000（默认 100）；返回 `{"columns": [...], "rows": [[...], ...], "row_count": n, "truncated": bool}`。
- 用 `?` 占位符与 `params` 绑定值；`params` 最多 100 个 string/number/boolean/null；不把用户值拼进 SQL。
- 允许 `SELECT`、`WITH ... SELECT` 与只读 PRAGMA 白名单：`table_info`、`table_xinfo`、`table_list`、`index_list`、`index_info`、`index_xinfo`、`foreign_key_list`、`database_list`（仅函数式/无参数形态）。
- 写防护纵深：① 语句门（仅一个语句；只容忍一个末尾分号，拒绝其余分号；拒绝 `--`、`/*`、`*/`；仅 SELECT/WITH/白名单 PRAGMA）；② 文件用 SQLite `mode=ro` URI 打开并 `PRAGMA query_only=ON`；③ SQLite authorizer 只放行 SELECT/READ/FUNCTION/RECURSIVE 与白名单 PRAGMA。
- `deerflow.database.list_tables`：返回 `{"tables": [{"name": ..., "type": "table"|"view"}, ...]}`，排除 `sqlite_%` 内部表；只读。
- 结果里的 BLOB 以 `base64:<...>` 字符串返回；非有限浮点转 null；`rows` 是值数组（与 `columns` 按位置对应）。
- 只支持本地 SQLite 文件；`DATABASE_URL` 缺失/为空、文件不存在、其它 scheme（postgresql、mysql 等）或 `:memory:` 抛 `ConnectorUnavailableError`。

## 保证边界

- 语句门把字符串字面量中的分号或注释标记也视为违规（偏保守的安全取舍）；需要字面量时用 `params` 绑定。
- `truncated=true` 表示还有更多行（只读取 `max_rows+1` 行判断），不会改写 SQL 追加 LIMIT。
- 该 connector 不是 PostgreSQL/MySQL 驱动；旧 DeerFlow 插件指向的外置工具链不在本仓库实现范围内。
- 只实现上表能力，不扩展到 provider 的其它 API。
- 不读写 runtime 的 consent/audit store；`invoke` 抛错由 runtime fail-closed 记 `CAPABILITY_UNAVAILABLE`/错误审计，不产生 allow。
- 凭据只从环境变量读取；错误消息不包含 webhook URL、token 或 secret。
- 本地 `tmp_path` 下的 SQLite 文件 fixture 验证只读查询、写防护与错误语义，**不等于**真实外部调用成功；真实数据源验证状态见 `docs/acceptance/README.md`。
- `provider_aic` 使用默认 salt `0x1234` 可校验的示例 AIC；若部署的 runtime 使用不同 `ACPS_AIC_SALT`，需按该 salt 重新签发并更新 manifest（由部署方处理，本仓库不修改 runtime）。
- 版本 `0.1.0` 为初始实现；升级 manifest 属于新 commit，runtime 不热加载。

## 测试

```bash
python -m pytest -o addopts= -q
```

共享 runtime loader 契约测试（`tests/test_runtime_contract.py`）在 `acps_refactored` 可 import 时运行，否则 `importorskip`：

```bash
PYTHONPATH=src:<path-to-acps-refactored>/src python -m pytest -o addopts= -q tests/test_runtime_contract.py
```

TDD 红→绿记录在 `docs/evidence/red.txt` 与 `docs/evidence/green.txt`（测试先写、实现后写；红跑为 `ModuleNotFoundError`，绿跑为本仓库全部测试通过）。

## 与共享 runtime 的注册

```bash
export ACPS_CONNECTOR_SPECS="$(pwd)/acps-connector.json"      # 冒号分隔的绝对路径
export PYTHONPATH="$(pwd)/src:<path-to-acps-refactored>/src"
python -m acps_refactored.native_runtime
```

runtime 启动时经 `acps_refactored.native_runtime.connector_contract.load_manifests` 校验 schema/api_version/字段/`connector_id` 前缀/`provider_aic`/entrypoint import，并对比 `capabilities()` 与 manifest；任何不一致 exit 2（fail-closed）。本仓库不修改 runtime 源码，不自行启动网络服务。

## 文档

- [`docs/research.md`](docs/research.md) — 一手来源调研与固定下来的 API 事实
- [`docs/spec.md`](docs/spec.md) — to-spec 规格（Problem/Solution/User Stories/Decisions/Testing/Out of Scope）
- [`docs/tickets/`](docs/tickets/) — 纵切票据（What to build / Blocked by / AC）
- [`docs/evidence/red.txt`](docs/evidence/red.txt)、[`docs/evidence/green.txt`](docs/evidence/green.txt) — TDD 证据
- [`docs/acceptance/README.md`](docs/acceptance/README.md) — 本地验收与真实外部调用缺口
- [`CHANGELOG.md`](CHANGELOG.md)

## License

Apache-2.0，见 [`LICENSE`](LICENSE)。
