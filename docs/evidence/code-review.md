# Two-axis code review — zhangruiyi-felix-acps-connector-database

Fixed point: the initial commit (`HEAD`), so the reviewed change set is the whole tree. This pass ran after the TDD green state.
Method: two fresh-context reviewers, Standards axis and Spec axis, reviewed independently; findings were aggregated here without reranking across axes. Both reviewers verified the manifests load through `load_manifests(..., aic_salt="0x1234")`, `capabilities()` equals the manifest, the test counts, and the clean tree.

## Standards

- Hard violations: none.
- Cross-cutting (J13): `_NoRedirect`, the urllib request block, `_LOOPBACK_HOSTS` and the three exception classes are near-verbatim across the HTTP repos. Accepted trade-off: independent repos must be installable/versioned alone; the safety logic is small and covered by the same tests in each repo.
- Judgement calls: J5 authorizer allows every `SQLITE_FUNCTION` and `SQLITE_READ` (no bypass found; an explicit function allowlist would be tighter); J6 `params: null` is treated as `[]` though the schema says array; J7 `_cell(value)` also encodes BLOB -> base64 and non-finite float -> null (name narrower than behaviour); J8 `_run_query(sql, params, max_rows)` three always-together arguments. Left as-is.
- Real bugs: none. Layered read-only defence verified: 21 hostile statements rejected with DB unchanged; `load_extension` denied.
- Verdict: **PASS** (0 hard violations, 0).

## Spec

- Missing/partial requirements: none.
- Scope creep: extra `list_tables` plus `params`/`max_rows`/CTE/PRAGMA beyond the minimum — benign and spec'd.
- Implemented wrong: none; statement gate + `mode=ro` + `query_only` + authorizer hold and tests confirm the DB is unchanged.
- Doc-accuracy findings fixed: loader command path; README/acceptance/research claimed a loopback HTTP fixture/auth/signature for a connector that uses tmp SQLite files (wording corrected).
- Verdict: **PASS**.

## Summary

Standards: 0 hard violations; 2 low real bugs across the five repos (hubspot, github `_limit`), both fixed with regression tests. Spec: 0 missing mandatory requirements; only documentation/verification-command accuracy findings, all fixed.
