# Candidate 4 bound-account I4 readback

Read actual `candidate-4/round-4/bound-account` outputs and acceptance harness. Independently recalculated Decimal goldens and checked retained JSON artifacts only; no tests, services or production verifiers executed by reviewer.

The completed harness reports PASS, 2026-10-16 04:20:32–04:20:35 UTC, source SHA `5c7e1546d8e3f2c21725f13819f3a70c5a58736657bde59cd0dd5ff1dd5dfdfb`. Declared synthetic PORTFOLIO target is 2,900 SH.600000 at 10.78, explicitly bound to a matching LOCAL_SIM account with 100,000.00 cash.

Independent arithmetic: purchase gross 31,262.00; cumulative commission 9.38, paid 5.00 on the first 100 shares and 4.38 on the remaining 2,800. Later 100-share sale at 11.78 has gross 1,178.00, commission 5.00, stamp 0.59 and FIFO cost 1,083.00. Realized PnL 89.41; cash 69,901.03; remaining 2,800 shares cost 30,188.38. Marked at 11.78, market value is 32,984.00 and NAV 102,885.03. These values match the retained account/fill/lot and monthly snapshots, not merely manual-golden.json.

Checked exactly three unique execution IDs and their integer-cent fees in native evidence. The harness asserts the repeated first fill returns the same fill ID and leaves the entire lifecycle response unchanged. Final retained facts substantiate no fourth fill; the transient before/after equality relies on the executed harness assertion and PASS receipt, since separate transient state files were not exported. Likewise the unrelated manual exit followed by attempted new target consumption is checked for explicit SIMULATION_UNRELATED_ACCOUNT_CHANGE by the harness; the result records that assertion passed.

Both native and integrated snapshot SHA and canonical-text SHA match their retained independent anchors. Integration embeds the exact native package. Report index has exactly RESEARCH and ACCOUNT_MONTHLY, matching the selected research report and the actual nonempty account monthly report. Account history contains one monthly report, with the expected NAV and null monthly_return. No research return was substituted into account valuation or a complete period return.

This closes the specific missing bound-order→actual fills/fees→partial manual exit→nonempty account report→integrated evidence journey. It does not replay all CONT47 liability, corporate-action or PendingExit permutations and does not establish real data rights, real forward days, Windows or live authority. Final release acceptance and the backend scoped-reuse contract decision remain separate.
