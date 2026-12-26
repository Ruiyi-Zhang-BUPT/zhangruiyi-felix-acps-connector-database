# 04: 契约与失败语义：DSN 拒绝、输入校验与 runtime 装载

**What to build:** 把边界与失败语义固定下来：拒绝 `:memory:`/带查询串/其它数据库 scheme；全部非法输入在查询前失败；未知 capability 拒绝；共享 runtime loader 成功装载并可注册两个能力。

**Blocked by:** 01-read-only-select-slice.md

**Status:** done

- [x] `postgresql://`、`mysql://`、`:memory:`、`sqlite:///:memory:`、`sqlite:///`、带 `?mode=rw` 的 DSN 均抛 `ConnectorUnavailableError`。
- [x] 空 sql、过长 sql、`params` 非数组/非法元素、`max_rows` 非法、未知字段、非对象 payload 抛 `ConnectorInputError`。
- [x] 未知 capability 抛 `ConnectorInputError`；`capabilities()` 返回深拷贝。
- [x] 对 `src/` 与 `acps-connector.json` 的协议关键词扫描无命中；全量测试在 3.12 本地通过。
