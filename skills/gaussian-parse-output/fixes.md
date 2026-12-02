# Fixes: gaussian-parse-output

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261201-c51d | 2026-12-01 | 20261201-ssaiev-12d8, 20261201-ssaiev-0bde, 20261201-ssaiev-40d7 |  | parse_charges reads only the last full Hirshfeld block to its Tot row (Q-CM5 only with a CM5 column); the summary's Saved Files lists only the files written; geometry via molio, .com via gaussian_input.com_text |
