---
name: openpr
description: Commit an Ente task and open its PR on Aman's fork, or with "upstream", open the ente/ente PR from the approved fork branch. Typing it is the approval. Use only when Aman types /openpr or asks to open the PR.
disable-model-invocation: true
---

# Open the PR

`/openpr` ("at fork") opens a PR on `AmanRajSinghMourya/ente`. `/openpr upstream`
("at ente") opens a separate PR from that approved branch to `ente/ente:main`.
Never retarget the fork PR; `/cleanup` closes it after upstream merges.

The "Ente" section of the global instructions wins over this file. Use `gh`,
never `yeet` or the GitHub connector.

## Fork

1. **Scope.** Check `git status` and the diff against `origin/main`. Only this
   task's changes go in. Never restage or edit files Aman staged. Remove tests
   that repeat another test or restate the implementation.
2. **Changes entry.** For a user-facing change in an app with a `changes/`
   folder, add `<slug>.md` with one past-tense bullet. Skip internal-only work.
3. **Claude Code only.** Run `/simplify`, plus `/security-review` for encryption,
   auth, sharing or server changes.
4. **Review.** Run `challenge`, passing new files as `--new-files`. Check each
   finding against the source and fix the confirmed ones. Re-review at most
   once, then list what's open.
5. **Format and lint** touched files once, in one command per stack prefixed
   with `ENTE_FINAL_LINT=1`:
   - Dart: `dart format --output=none --set-exit-if-changed <files>`, `dart
     analyze --fatal-infos <files>`. Use `flutter analyze --no-pub` on the
     package only if a public symbol was renamed or removed.
   - Web: `npx prettier --check <files>`, `npx eslint <files>`, `tsc --noEmit`
     in the touched workspace.
   - Go: `gofmt -l <files>`, `go vet` and `staticcheck` on touched packages;
     `govulncheck` only if `go.mod` changed. Never `scripts/lint.sh`.
   - Rust: `cargo fmt --check -p <crate>`. Ask before clippy; use the CI
     features from `mobile-lint.yml`.

   Ignore failures already on `origin/main`. CI runs the full suite.
6. **Commit.** Stage by explicit path. Never `git add -A`, `git commit -a` or
   `git stash`.
7. **Description.** One to three one-line bullets: the problem, the resulting
   behavior, and any choice from `DECISIONS.md` a reviewer would question. Then
   one line on what was tested, on which device or mode, and what wasn't. For a
   visual change, add the `pr-assets` table. Keep the body in a file outside the
   repo. Update it whenever a later push changes the behavior.
8. **Sync and final review.** Run `gh repo sync AmanRajSinghMourya/ente --branch
   main` (never `--force`) and confirm its `main` SHA equals `ente/ente`'s. Run
   `challenge` in workflow mode on the final commit against that SHA. Fix
   confirmed defects once, then rerun it on the new commit.
9. **Publish.** Push to the fork, then `gh pr create --repo
   AmanRajSinghMourya/ente --base main --body-file <file>`, ready unless Aman
   says draft. Confirm head and base with `gh pr view`. In Codex, call
   `attach_pull_request`.
10. **Report** the link, what changed, review findings and fixes, and what's
    untested. If the task came from a Notion item, draft its update: the link
    under `## Pull requests` and `Dev` as in review. Write it after
    Aman's OK. Don't search for an item.
11. **Wait for the bot** with `pr-feedback`, which also covers later pushes.

Stop and ask only if unrelated files are staged, a review is incomplete or needs
Aman's call, lint still fails, or the fork sync fails.

## Upstream

1. **Check approval.** Find the fork PR for this branch. Its `headRefOid` must
   equal local HEAD, and `pr-feedback`'s `wait_review.sh AmanRajSinghMourya/ente
   <n> 1 <sha>` must print `approved`. If the bot hasn't reviewed this head,
   request it per `pr-feedback` and wait. Aman can waive this.
2. **Check the merge.** Fetch `ente/ente` main and run `git merge-tree
   --write-tree <main-sha> HEAD`: 0 is clean, 1 is conflicts. Check `git diff
   <main-sha>...HEAD` for unrelated changes. If the task adds a migration, check
   its number against main and open `ente/ente` PRs.
3. **Review only what's new.** Reuse the fork's workflow review for the same
   SHA. Run it again only if that head never had one.
4. **Publish.** `gh pr create --repo ente/ente --head
   AmanRajSinghMourya:<branch> --base main` with the fork PR's title and body
   plus `Reviewed in [fork PR #<n>](<url>).` Confirm base, head repo and SHA. In
   Codex, call `attach_pull_request`.
5. **Report the link, then wait** with `pr-feedback`.

A conflict, migration collision or defect goes back through the fork for a new
approval. Never rebase or force-push the reviewed branch.
