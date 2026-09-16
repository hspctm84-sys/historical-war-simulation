# S3 Guju observation packet review — V2

Status: **reviewed input packet; historical claims source-checked; simulation mappings remain explicit assumptions**.

## Source-backed fields

- Calibration personnel target `100000` comes from the checked `高麗史 卷94 列傳7 姜邯贊` passage reporting the Khitan invasion force as `兵號十萬`.
- Holdout `expected_status = routed` is supported by the checked `高麗史節要 卷3, 顯宗十年 2月` Guju account describing the Khitan army fleeing north and suffering its severest defeat.
- The source expression for surviving personnel is preserved as `僅數千人`; it is not rewritten to match current simulation output.

## Explicit operationalizations / assumptions

1. Mapping the historical campaign/battle sequence onto simulation `step=1` for calibration and `step=8` for holdout is a reconstruction assumption.
2. `僅數千人` has no exact point value. The holdout range `[1000, 9999]` is a deliberately broad operationalization of “only several thousand,” used to expose residual mismatch rather than hide it. It is **not** asserted as a verbatim historical numerical range.

Accordingly, `unsupported_assumptions = 2` is retained in the observation packet. No historical grid coordinate is asserted because the checked textual sources do not provide one.

## Independent-source distinction

The Liao-side `遼史` record checked through the National Institute of Korean History records an unfavorable engagement/losses at the Tea/Tuo rivers. It is retained as independent evidence and is **not automatically collapsed** into the Goryeo-side Guju survivor-count claim. Reconciliation of exact engagement identity/chronology remains a separate historical-analysis task.

## Gate rule

If the simulation fails the holdout personnel bound, the historical observation remains unchanged and the difference is written to the S3 residual/uncertainty report. Parameter selection must be frozen before holdout evaluation.
