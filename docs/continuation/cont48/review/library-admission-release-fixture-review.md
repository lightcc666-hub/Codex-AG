# Library admission and current-checkout release fixtures

Static independent review only; root's representative regression is running. No source/test edit or process started by reviewer.

`library_retrieval.import_selected` now acquires `coordinated_mutation` outside its existing published-result validation and catalog transaction. Its nested `library.import_item` therefore re-enters an already-held same-thread/PID account coordinator, rather than attempting database → account lock inversion. The coordinator's inversion rejection remains intact. Original selection hashes, metadata validation, duplicates/conflicts, source provenance and METADATA_ONLY_NOT_ADOPTION response remain unchanged. This fixes the caller's lock ordering, not the protection rule.

Both release fixture adjustments apply to packages built from the current checkout and runtimes produced by current create_app. Each now first asserts the real fresh ledger PRAGMA is 2, then declares read/write version 2 in that synthetic package. Historical schema() fixtures and the business database 0→1 migration assertions remain unchanged. No production compatibility check is relaxed or extended by these changes.

The new four-case compatibility negative test spans legacy ledger versions 0/1 and target=False/True. It passes the deliberately incompatible manifest to the actual controller compatibility function, requires SCHEMA_MISMATCH for ledger_shadow.sqlite, and compares all database hashes plus final user_version to prove no mutation. These are direct guard regressions, not archived-application upgrade demonstrations. Static inspection accepts these fixture changes; actual result remains pending root evidence.

Capacity is a separate gate: parent reports approximately 6.8 GiB available versus an 8 GiB whole-package plan. A passing historical 6 GiB floor is not proof that the larger plan fits. Require an explicit measured phase/peak/retention budget or report a real capacity blocker. Do not silently lower either threshold or delete additional history.
