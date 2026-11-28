# Fixes: skill-feedback

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261127-c501 | 2026-11-27 | 20261127-ssaiev-0fe3, 20261127-ssaiev-3181, 20261127-ssaiev-b644, 20261127-ssaiev-3006, 20261127-ssaiev-9e8b, 20261127-ssaiev-06eb, 20261127-ssaiev-0851 |  | Times with the UTC offset; add --found test; close --reason verified --proof; fixed needs logged --ids; INDEX.md per skill and for the log; check and check --repair for stale entries; values over a limit refused instead of cut |
| F-20261127-4cef | 2026-11-27 | 20261127-ssaiev-e8d9 |  | The check option is named --repair (shipped in 33ccfd8) |
| F-20261127-78fc | 2026-11-27 | 20261127-ssaiev-62ae |  | check <skill>: only that skill's folder, records and INDEX.md |
| F-20261127-96eb | 2026-11-27 | 20261127-ssaiev-3d72 |  | close applies the package's fixes to the record before checking its status, and takes --package like summary and check |
