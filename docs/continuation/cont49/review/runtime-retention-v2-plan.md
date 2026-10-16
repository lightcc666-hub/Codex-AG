# CONT49 staged retention v2: independent static review

Reviewed 2026-10-16T07:38:38.409229+00:00. May execute only after the root coordinator confirms no tests/services/writers. Reviewer did not execute this helper or touch runtime contents.

The new helper keeps the existing exact candidate-1 source, common lock, full source SHA/metadata/link inventory, full tar stream verification, source rehash and bounded ordinary-file recovery sample. It first stages on tmp, preserving the 250 MiB per-copy ceiling and 512 MiB filesystem reserve. Only after full verification does it measure rounded file allocation plus 1 MiB directory allowance, check workspace capacity, exclusively copy all generated files, verify each copied hash/metadata and fsync files/directories. Source is rehashed after copying. No delete, overwrite of prior attempts, database open, or full extraction is introduced.

Failure keeps partial files; preallocated INCOMPLETE receipts avoid falsely claiming completion. Require the workspace persistent receipt to say PASSED_PRESERVATION and independently verify its archive and manifest hashes. A staging PASS alone is insufficient if durable receipt finalization failed. Receipt sample_recovery restored_file paths reference staging; locate copied workspace samples through persistent_copy relative paths. Both receipts and their distinct locations must be reported honestly.

Limitations: visible process handles and known process names are not a system-wide inactivity proof. File samples do not test hardlink restoration, grouped WAL recovery, database health or application restart. Source remains untouched. Workspace copy is local preservation, not offsite backup. Source drift can be archived as an explicitly recorded fact; final release acceptance separately requires unchanged frozen source. Actual capacity and final outcomes remain pending execution.

Helper SHA256 `ea3e96d579926c129a92d28a8adc2a0cf8b52eb767b6189cdf59b86df06ed9a2`.

## V3 exact-sizing correction

V2 actual execution stopped before staging/destination creation at its conservative manifest estimate; no preservation success is claimed. Independently reviewed v3 diff: estimate and writer now share manifest_line, UTF-8 JSON/newline identical, regular-file-only 64-character SHA placeholder. Actual per-line 48 MiB cap remains and actual total must equal estimate. All archive/aux/reserve, stream checks, copying and source retention remain unchanged. Static approval carries forward to v3 under the same stopped-writers conditions; actual completion still pending. V3 SHA256 `63e2388984c773fa3fe2625db321d62b80ac1009e54d1684b110fb30342e2c0a`.
