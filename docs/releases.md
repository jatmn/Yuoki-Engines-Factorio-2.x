# Releasing Yuoki Engines

Use Python 3 and the [pinned Bun release](../.bun-version) for packaging
and release tests. Players need neither tool. From the repository root, allow
Bun’s installer for this command and verify the version on your PATH.

```sh
npm install --global --allow-scripts=bun "bun@$(cat .bun-version)"
bun --version  # Must match .bun-version
```

The previous Python writer fixed timestamps and permissions, but its
compressed bytes varied with the host's zlib implementation. The shared
Bun packaging workflow pins the compressor along with the runtime. Its
experimental `node:zlib` ZIP API preserves the fixed metadata and may
store incompressible entries. Archive sizes and hashes can change at
migration. Compare extracted files and repeat builds before updating Bun.

The **Release Please** workflow maintains a **draft release PR** on `main`.
Merge ordinary PRs while it is open. Mark the release PR ready and merge it
when the release is ready to publish.

## Write player notes

Use Conventional Commit PR titles such as `fix:`, `feat:` or `ci:`. Release
Please generates [docs/CHANGELOG.md](CHANGELOG.md) and GitHub release notes
from the merged commits.

For a player-facing change, add a new file at
`changelog/unreleased/<short-name>.txt`:

```text
  Bugfixes:
    - Describe what players will notice.
```

Use two spaces before a category and four before each bullet. A wrapped
continuation line belongs to that bullet. Leave version and date lines to the
release workflow. `changelog/unreleased/README.md` and `.gitkeep` are
placeholders, not player notes. Keep ordinary PRs out of `changelog.txt`,
other PRs' fragments, and the three release version records in `info.json`,
`.github/version.txt` and the release manifest.

## Review and publish

1. Release Please proposes the next version from the published release and
   Conventional Commits, and updates all three version records. The first
   automated release was 1.3.1, bootstrapped from the completed 1.3.0 merge
   (`8d777d015e36d93d2757a290c3f3f32a49c11280`, PR #9).
2. The workflow groups the fragments on `main` by Factorio category, writes
   them into `changelog.txt` on the release PR, and removes the fragment files
   there. `tools/changelog.py` assembles those notes, the same way a development
   package does. Two bullets are duplicates only when the whole entry matches,
   including its continuation lines; two entries may share a wrapped line.
   `tools/release_metadata.py` then stamps that refresh's calendar day
   (`YYYY-MM-DD`) into the newest section and the top-level `date` in
   `info.json`, adding the key when it is missing. When the release version is
   already that newest committed section, the stamp replaces the date in place
   and folds fragment lines into the section. A newer version prepends a
   section. A 99-dash separator counts only at the start of a line, so a bullet
   that contains the same run of dashes stays one entry. That write keeps the
   file's existing indentation, and uses two spaces when the file has none.
   The day is today in the configured timezone, `America/Los_Angeles` unless
   `tools/release-metadata.json` or `--config` sets another. The release workflow does not pass a date.
   `--date` is an explicit override and replaces
   a date already written on the pending section. It does not restamp a version
   whose release tag already exists locally or on `origin`. A later refresh overwrites
   that pending day in both files. Older released sections keep the dates and
   line endings they were published with; they are not backfilled or
   reformatted. A release without fragments gets a “No player-facing changes”
   entry. Folding a fragment into that section removes the placeholder and
   keeps every other line. The GitHub release ZIP is built from those committed files. Nothing
   applies a second date when the release PR merges or when the package is
   built. A stable package compares the newest section with either line ending.
   That section must have a Date line. A `YYYY-MM-DD` value must be a real
   calendar day, and `info.json`'s `date` must exist and match it. A value such
   as `2026-02-30` is rejected even when `info.json` has no date. The
   timezone is used only when that day has to be calculated. Other date text
   Factorio accepts, such as `06. 12. 2026`, stays in the changelog and is
   packaged without an `info.json` date.
   Release Please is configured with top-level `"always-update": true`, so an
   open release PR's branch is rebuilt from `main` on every push to `main`,
   including a same-day `docs:` or `chore:` merge that adds a changelog
   fragment without changing the generated pull request body. Finalize then
   runs and deletes those fragments on the release branch. If a run still finds
   the release branch behind that `main` commit, it leaves the PR as it is.
   Fragments and the pending date are stamped on the next refresh that moves
   the release branch onto that main commit. Leave every fragment on `main`
   until the release PR merges. The finalized release PR consumes every
   fragment from current `main`, and the merged tree should contain none.
   Finalize deletes those files on the release branch. Do not remove them from
   `main` first: the next refresh reads `main` and would rebuild the release
   without those notes.
3. Review both changelogs and the successful `CI result` on the finalized
   release PR. If the package check fails just after Release Please updates
   the version records, wait for the finalizing commit and its checks. Keep
   Release Please's branch, title/body structure and autorelease labels.
4. Mark the PR ready and merge it. The workflow creates an unpublished
   GitHub draft, validates the exact merge commit, attaches the installable
   ZIP and `SHA256SUMS`, and publishes the draft with its generated notes.

The workflow uses the repository's `RELEASE_PLEASE_TOKEN` Actions secret so
pushes to the release PR trigger normal CI. Use a repository-scoped credential
with Contents, Issues and Pull requests read/write permissions.

Download the release asset **`yi_engines_1.3.1.zip`** (or the corresponding later
version) and copy it unchanged into Factorio's mods directory. GitHub's automatic
**Source code** archives are not the installable asset. The mod currently requires
Factorio **2.1.20 or later in the 2.1 series**, as declared in `info.json`.
Engines also requires the separately installed parent mod **Yuoki 1.3.3 or later**.
The Engines ZIP does not bundle Yuoki. Existing incompatible mods listed in
`info.json` still cannot be enabled alongside Engines.

## Release failures and recovery

The workflow trusts code merged into `main`, including the release tooling.
Credentials are scoped to API steps, and checkout does not persist them.
Steps share a runner; these scopes do not sandbox malicious merged code.

Build/upload failures leave the release unpublished. Fix transient problems,
then run **Release Please** manually on **main**, with `retry_tag` set to the
existing draft tag (for example `v1.3.1`). This rebuilds its recorded commit,
replaces incomplete assets and publishes only after validation. An already
published release is rejected. Normal runs pause while a versioned release
draft remains unpublished, so they cannot propose another release using that
unfinished release's history. Retry never substitutes newer main-branch code.
A blank manual input resumes normal Release Please operation.

Normal runs and retries have separate workflow admission groups and share one
release job lock. A later push cannot replace an admitted retry waiting for that
lock. Within either admission group, a newer pending run can still replace an
older pending run; this is not a durable queue of every manual request.

Do not manually publish or edit the release while its workflow is running.
The workflow rechecks the draft status, tag and exact build commit before
uploading assets and again before publishing, stopping if they changed.
An existing Git tag must also resolve to that commit, including annotated tags.
A missing tag is normal for a draft; GitHub creates it on publication.
These checks do not lock GitHub's release UI or make the check and write atomic;
workflow concurrency only serializes workflow runs, not manual edits.

### Abandon an unpublished release with a source defect

If the recorded commit cannot build or validate, a retry cannot repair it.
Use this maintainer-controlled recovery to propose a corrected release.
Its version is recalculated from all changes since the last published release;
new feature or breaking changes can increase it beyond the failed version.
Do not use this procedure for a release that was published.
Wait for any active Release Please run to finish and do not dispatch retries
during recovery.

1. Record the failed tag, its merged release PR number and merge SHA. For
   example, inspect the draft with:

   ```sh
   gh release view v1.3.1 --repo jatmn/Yuoki-Engines-Factorio-2.x \
     --json isDraft,targetCommitish,tagName
   ```

   Require `isDraft: true` and require `targetCommitish` to equal the failed
   release PR's merge SHA. Stop if either differs. The PR is already merged;
   do not try to reopen it.
2. On that failed release PR, remove `autorelease: pending` if present and
   retain/add `autorelease: tagged`. Release Please normally made this label
   transition when it created the draft, before our build ran. Removing any
   leftover pending label prevents it from recreating the abandoned release.
3. Open a corrective PR against `main` with the source fix. Restore
   `.github/.release-please-manifest.json` and `docs/CHANGELOG.md` to the last
   **published** release. If that tag predates the generated Markdown
   changelog, restore the initial heading. Do not edit published changelog
   sections. The failed version's own section was never published. Delete that
   unpublished section in this corrective PR so a higher replacement version
   does not ship it as history. In the same change, set the `info.json`
   version, its top-level `date`, and `.github/version.txt` to the newest section that remains.
   Copy that section's `Date` into `info.json` when the
   date is `YYYY-MM-DD`. Leaving `info.json` on the failed version while
   `changelog.txt` starts at the previous section fails the stable-date check
   on this PR, and `release_metadata.py --notes-from` then rejects `main`.
   The prepare step prepends a new section; it does not delete a failed
   section. Put the notes that should ship in `changelog/unreleased/*.txt` on
   `main`, including fragments recovered from the failed release PR's base.
   Keep later notes already on `main` and reconcile any filename overlap.
   The workflow reads fragments from `main`, not from the release PR. Review
   and merge the correction while the failed draft blocks release preparation.
4. Recheck that the failed release is still a draft at the recorded SHA, then
   delete only that draft. This workflow does not force-create draft tags, so
   a failed draft normally has no Git tag:

   ```sh
   gh release delete v1.3.1 --repo jatmn/Yuoki-Engines-Factorio-2.x
   ```

   If a tag with that exact name exists, first verify that it resolves to the
   recorded failed SHA with `gh api repos/jatmn/Yuoki-Engines-Factorio-2.x/commits/v1.3.1 --jq .sha`.
   Only when it matches, add `--cleanup-tag` to the delete command above to
   remove both. An unexpected tag target requires investigation, not deletion.
5. Run **Release Please** manually on **main** with `retry_tag` **blank**.
   The retired PR's labels prevent replay. Release Please and the workflow
   prepare the replacement version and both changelogs from the restored
   published boundary. Wait for the finalizing commit and its checks, then
   review and merge when ready. The new merge is the immutable packaging
   commit.

Deleting only the draft is insufficient: leaving the advanced manifest can
skip the intended version or reuse the wrong history. No published release or
tag is removed by this procedure. The [GitHub CLI release-delete documentation](https://cli.github.com/manual/gh_release_delete)
describes the optional tag cleanup.

Local release preparation, on a release PR checkout where the manifest already
contains the proposed version:

```sh
python3 tools/test_prepare_release.py
python3 tools/prepare_release.py --tag v1.3.2
```

The normal `tools/package.py` and `tools/validate_package.py` commands build
development ZIPs. Tracked fragments appear in a snapshot of `changelog.txt`
and `info.json` inside the ZIP. The snapshot uses the next valid numeric
version, carrying into the minor or major component if needed. That snapshot
leaves `date` out of `info.json`, because its new changelog section has no
date; the previous release's day stays on disk and on the published section.
Stage new fragments before building locally. A snapshot can share the eventual
release's version. Start upgrade tests from the previous published version so
Factorio detects the version change. A stable package, including
`tools/prepare_release.py --tag vX.Y.Z` on a release checkout, requires a Date
line on the newest changelog section. A `YYYY-MM-DD` value must be a real
calendar day, and the committed `info.json` date must match it. An impossible
day such as `2026-02-30` is rejected even when `info.json` has no date. Other
date text Factorio accepts is packaged without an `info.json` date.

## Verified requirements and sources

- [Factorio 2.1.24 mod structure](https://lua-api.factorio.com/2.1.24/auxiliary/mod-structure.html):
  ZIP filename `{name}_{version}.zip`, one enclosing mod folder with
  `info.json`, matching name/version, mandatory name/version/title/author,
  version components in 0–65535 and explicit `factorio_version: "2.1"`.
  The enclosing folder's name is unrestricted by Factorio; our builder uses
  `yi_engines_<version>/` consistently. Dependencies in `info.json` also apply.
- [Factorio changelog format](https://lua-api.factorio.com/2.1.24/auxiliary/changelog-format.html):
  the in-game history uses 99-dash separators, version lines, two-space
  categories and four-space bullet entries. Existing historical text is
  preserved. Release preparation checks the current section/version; it does
  not claim to lint every historical entry.
- [Release Please bootstrap and manifest configuration](https://github.com/googleapis/release-please/blob/main/docs/manifest-releaser.md)
  and [configuration schema](https://github.com/googleapis/release-please/blob/main/schemas/config.json):
  initial version, bootstrap boundary, draft PR/release settings and JSON updates.

ZIP validation checks tracked membership, source and generated snapshot bytes,
required notices, CRC and checksum. Gameplay changes also require Factorio
engine, save or graphics testing. This workflow publishes assets to GitHub.
