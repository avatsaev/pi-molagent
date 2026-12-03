# Fixes: merge-data

| fix | date | problem ids | error removed | change |
|---|---|---|---|---|
| F-20261202-4b19 | 2026-12-02 | 20261127-ssaiev-f40c, 20261128-ssaiev-132d, 20261128-ssaiev-301c, 20261128-ssaiev-0d05, 20261128-ssaiev-ad9e, 20261128-ssaiev-3677, 20261128-ssaiev-d84d, 20261128-ssaiev-7889, 20261128-ssaiev-6c92, 20261128-ssaiev-169b, 20261128-ssaiev-4ad3, 20261128-ssaiev-856c, 20261128-ssaiev-2712, 20261128-ssaiev-05fc |  | merge.py writes charges as read, makes each molecule whole along its bonds, places an input from a box of other lengths as written, stops on new pairs under 0.5 A, an A box not inside B's, a --box shorter than an input, PairIJ or class2 Coeffs and bad option values, floors the cell index, prints B's input count and counts the contacts a longer box loses (ad24b1e) |
| F-20261203-430c | 2026-12-03 | 20261203-ssaiev-7c04 |  | Two inputs whose impropers are for different improper styles stop with a ValueError naming both; the style an input names after Improper Coeffs goes on to the merged file; check merge-data-18 |
