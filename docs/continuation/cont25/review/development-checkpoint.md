# CONT25 independent development checkpoint

This is developmental evidence, not final frozen-source acceptance. The independent reviewer changed only the new test file and review documents. Production source was changing during these runs; final source identity and a fresh verification run remain required.

## Actual checks

- Round 1 `independent-editions-first`: 9 passed, 3 failed. Positive fixture used a Chinese negation outside the existing conservative mechanical vocabulary. The fixture was changed to an explicitly recognized negation; mechanical QA is not a human semantic oracle. The original failures remain recorded.
- Round 1 `independent-editions-role-fixture`: 12 passed.
- Round 2 `independent-translation-impact-first`: 12 passed, 2 setup errors from a fixture using an unsupported claim-type enum. The fixture was corrected to `REVIEWER_INFERENCE`, without weakening business assertions.
- Round 2 `independent-translation-impact-corrected-fixture`: 14 passed.
- Round 2 `independent-publication-ancestry`: 18 passed, 8.95 seconds pytest / 10.071 seconds wrapper.
- Round 2 `independent-machine-bridge`: 19 passed, 10.42 / 11.524 seconds. A local test variable was renamed during this preliminary run; this record is not frozen-source proof.
- Round 2 `independent-source-retraction-first`: 20 passed, 12.44 / 13.717 seconds. The source-retraction fix landed during development; final source verification remains necessary.

## Independently exercised behavior

Partial translation coverage retains the original denominator and untranslated segments. Client-forged machine/human provenance is rejected. Self-review remains recorded but does not qualify an edition; a separate role is an attestation, not proof of two natural persons or human semantic goldens. Mechanical QA failures cannot be made eligible through acceptance.

Wording revisions preserve historical edition bytes and qualification; CAS and idempotency reject stale/conflicting writes. Confirmed semantic errors propagate through already-existing wording descendants. An explicit semantic correction requires fresh review. Withdrawal of edition-bound evidence affects its scoring, cards, adoption and comparison; historical report content and hashes remain unchanged and a current correction overlay is visible. Withdrawal after computation prevents publication.

Edition content uses the artifact publication contract. Catalog rollback produces no visible edition; postcommit publication failure leaves a hidden pending reference and recovers the same single edition; artifact tampering prevents reads and reviews. The published offline-machine bridge preserves parse anchors and authoritative task parameters, labels synthetic transport explicitly, keeps cost unknown and rejects cross-version import.

Unconfirmed source notices do not prematurely revoke qualification. A confirmed source retraction consistently blocks edition qualification, the report translation overlay and new reproduction, while retaining historical content and enumerating edition impact.

## Acceptance boundaries

These are actual local software tests with synthetic role actions and fixture transport. They do not prove real model translation, human semantic accuracy, two-person identity, or public network integration. R34's frozen human-reviewed semantic sample requirement remains unmet. R16 retains the CONT24 correction to partial: engineering evidence does not replace the original live integration acceptance. Whole-clause R33 and release approval await final source review, current UI evidence and the complete frozen verification set.
