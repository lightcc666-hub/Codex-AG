# Candidate 2 cleanup retention and metadata readback

2026-10-16, read-only independent verification during root's final candidate-2 sequence. No tests, services, archive extraction, cleanup or frozen-source edits performed.

## Approved cleanup

Read cleanup and prior verification receipts under `/workspace/cont48-runtime-retention/final-backend-attempt1/approved-cleanup-20261016`. Authorization `Sentinel_61ce39d965508191acdccb7bee6faa05` is recorded as exhausted after deleting only `/tmp/c48-final-secondary/final-backend`.

Independently checked all 448 protected-file SHA values against current bytes, including the retained archive, original manifest, preservation receipts, failed final logs/JUnit and frozen-source copies. Archive SHA is `1f2a5b9ca0be96b0c7d71038778253da8e533540e084852e3fe76c409933d09a`. Independently checked all seven restored sample entries: ordinary-file hashes and literal symlink target. Confirmed the authorized source path is absent and its parent remains. Recorded tmp free delta is exactly 4,261,871,616 B.

The pre-cleanup receipt records full source/archive validation of 120,137 members and 250,635 sample content bytes. This readback does not rerun full member-stream verification or a runtime restart. Sample symlink targets are preserved literally; an absolute target into the removed source may now be dangling, which is not a claim of a functioning restored runtime. The archive and manifest preserve the original layout. Backup remains local to the same environment, not offsite; process visibility limitations remain disclosed. No authority to delete another directory is inferred.

## Candidate 2 scope

Compared both frozen inventories. Candidate 1 has 427 files; candidate 2 has 428, SHA `6affafdd7172b4965bd16759ee0ccaab3edcb2fb4e52f3c3a1e9498b3d6032dc`. Exactly five existing files changed: library_retrieval.py outer admission and the four assigned current-schema/governance test corrections. One file was added: test_cont48_release_fixture_compatibility.py. No old source entry was removed. These match the independently reviewed bounded corrections; no product compatibility or admission guard was relaxed.

Compared failed candidate frozen RELEASE to current RELEASE: only generated_at, source_sha256, source_files and checks changed. No key or historical scope was deleted. New backend evidence points to candidate-2/round-4; prior failed results and freeze remain preserved. v47 prior metadata preservation and all external/Windows/live/234 boundaries remain intact.

This is retention and candidate-scope verification, not final release acceptance. The failed 2,739-pass/62-failure run remains failed evidence. Candidate 2 requires its own complete final result and remaining applicable gates.
