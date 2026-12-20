# Gemini browser — live Google Docs mirror

GitHub remains the source of truth. The [Wingnut Workspace](https://drive.google.com/drive/folders/1XUuFg2TsP-yIob_c4jh7zScMC93v-lwD) contains historical snapshots, including the existing complete source bundle from Dec 16. Keep them unchanged.

This proposed sync makes a **separate**, automatically refreshed native Google Doc containing public repository text, code, test cases, receipts and an index of non-text files. Gemini can use this document directly rather than relying on ZIP files or outdated copies.

## Activate once (Google account with workspace write access)

1. In the Wingnut Workspace folder create a **blank** Google Doc named exactly `Wingnut — Gemini live source mirror`. Keep existing folder sharing policy; do not broaden access.
2. Open Extensions → Apps Script from that document. Replace the starter Code.gs contents with [scripts/wingnut_gemini_sync.gs](../scripts/wingnut_gemini_sync.gs) and save. The installed script is bound to the document and uses the current-document scope; it also needs outbound HTTP and trigger management permissions. No GitHub token, cloud billing, or service-account key is necessary for this public repository.
3. Select `installWingnutSync`, click Run, and review/authorize Google's permission prompt yourself. It first fetches and writes a complete validated snapshot, then creates a six-hour time-driven trigger. If initial sync fails no new trigger is created.
4. Confirm the header's MAIN COMMIT and PENDING RESEARCH BRANCH SHAs match GitHub, the source file count is nonzero, and the trigger appears in Apps Script → Triggers. Re-run `syncWingnut` any time to force a check; unchanged contents are not rewritten.
5. Give Gemini the new Doc link. Tell Gemini that the main section is authoritative and the named pending research branch is unmerged work. Save outputs as separate research notes rather than editing the managed mirror.

## Scope and safeguards

- The only upstream is public `Desalzes/wingnut`: main plus changed files beneath `research/` on `docs/external-research-queue-2026-12-20`, explicitly marked unmerged. The Dec 20 external-repository queue and MoE-Infinity investigation are included while present on that branch. When merged, identical files are not duplicated; if the branch is deleted, only main is included. Other branches are intentionally excluded.
- Commit-pinned raw URLs prevent mixed-revision snapshots. Text is embedded by extension and path; binary/other files (including SQLite) are listed with source links. A binary cannot be represented faithfully in a Google Doc.
- The script refuses incomplete GitHub trees, non-200 source responses, mismatched byte counts, large snapshots (>800,000 bytes or rendered characters), concurrent runs, and overwrites of unmanaged documents. It fetches the whole snapshot before replacing the managed text. A future oversized snapshot must be split.
- Existing notes, ZIPs, source bundle and rclone mirror helper remain untouched. No deletions, permission changes, private data, local worktree files, or upload from Google Docs back into GitHub. Gemini research outputs still need review/commit separately.
- Apps Script triggers are owned by the activating Google account. Errors are visible in Apps Script → Executions: resolve or manually rerun. `uninstallWingnutSync` removes this script's trigger without deleting the document.

## Verify implementation locally

```sh
node scripts/test_wingnut_gemini_sync.js
```

This mocks GitHub and Apps Script APIs to exercise snapshot construction, branch handling, failure safety and trigger lifecycle. Live Google authorization and first-run verification must be performed in the account owning the new document.
