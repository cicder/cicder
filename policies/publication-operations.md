# Publication and release operations

## Repository setup

Keep both enablement variables unset until the matching controls are installed and confirmed. The workflows only dispatch on `main`.

1. Give the editorial team explicit write access and list it in CODEOWNERS. Set repository variable `CICDER_EDITORS` to the space-separated GitHub logins of authorized reviewers and dispatchers. For the initial model, configure one named editor. For the multi-editor model, configure enough editors to support an independent review of source PRs.
2. Install a dedicated publication GitHub App on this repository only. Grant repository Administration read, Actions read, Contents write, and Pull requests write. Set repository variables `CICDER_APP_ID` and `CICDER_APP_SLUG`. Store `CICDER_APP_PRIVATE_KEY` only in the `registry-publication` environment. Allow deployments only from the `main` branch, require editorial reviewers and disable administrative bypass. The single-editor environment must allow the named dispatcher to approve the deployment. Enable prevention of self-review when independent environment reviewers are available.
3. Protect `main` with a **classic branch protection rule**. Apply it to administrators and restrict who can update the branch to the publication App alone. Require PRs, a CODEOWNERS approval, dismissal of stale reviews and approval of the most recent reviewable push. Require the GitHub Actions **Registry merge gate** job with branches strictly up to date. Allow merge commits. Forbid bypass actors, force pushes and deletion. Keep auto-merge off. The App is subject to the same review and status requirements. The script checks the protection settings before processing each dispatch. [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)
4. Protect `publication/**` from changes by other actors and from force pushes. Keep GitHub Actions defaults read-only, deny secrets and write tokens to fork workflows, and require approval for untrusted fork runs. Enable private vulnerability reporting where supported. Once verified, set `CICDER_PUBLICATION_ENABLED=true`. Keep the GitHub merge queue optional. The validation workflow accepts `merge_group` candidates without writing to them. The publisher uses protected REST PR merges and requires strict branch freshness.
5. For snapshots, enable immutable releases. Configure a separate repository-scoped GitHub App with Administration read and Contents write. Set `CICDER_RELEASE_APP_ID` and put `CICDER_RELEASE_APP_PRIVATE_KEY` only in the reviewed, main-only `registry-release` environment. Set `CICDER_RELEASE_ENABLED=true` when this is verified. Protect version and snapshot tag namespaces against update and deletion, and restrict their creation to authorized release actors. [GitHub immutable releases](https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases#release-immutability)

## Publication and recovery

Dispatch **Finalize and merge** with the approved PR number and its full head SHA. With one editor, the authenticated dispatch is the source authorization, and the same editor can approve the App-authored finalization PR. With multiple editors, the source PR requires a separate approving GitHub review. In both cases the proposal check, environment gate, finalized PR review, and strict merge gate are required. Use `submission` for new records and `maintenance` for reviewed corrections, policy changes and other ordinary PRs. A maintenance head must already include the current `main`. Maintenance PRs retain GitHub's review requirement. An editor-authored maintenance PR needs another eligible reviewer; a sole editor can review a maintenance PR submitted by someone else. Proposal CI is expected to pass while its merge gate rejects placeholders.

The Actions concurrency group acts as the exclusive lock for both dispatch modes. It spans reading the latest authoritative commit, allocation, creation of a bot branch and PR, required validation and review, and successful merge. GitHub may replace a waiting dispatch. Redispatch a request that was dropped. Within a submission, temporary paths sort lexicographically before consecutive IDs are assigned. Existing records, including withdrawn ones, count towards the year's high-water mark.

The publisher reads PR objects as Git data and executes the tooling from the dispatched default-branch commit. Allocation is tied to the base SHA, reviewed source SHA, UTC date and editorial authorization, identified by the GitHub review or dispatch run. It creates the derived bot branch without overwriting an existing ref. Retries reuse it only when its parent and changed files match the recomputed candidate. The original contributor is credited as a commit co-author and preserved in record provenance and the source PR history.

The publisher rechecks source authorization, the finalized SHA, and the base while waiting for the finalized review and checks. The merge request includes the exact finalized head SHA. GitHub independently requires a fresh base, a protected PR and its required checks. A stale bot PR cannot be merged through maintenance mode or by an ordinary user. A failed, canceled or timed-out run stops holding the Actions lock. Redispatch with the current source head and approval. If the base, authorization or UTC allocation day changes, the App creates a new finalization branch and requires a new finalized review. Close superseded finalization PRs without merging. A retry after a merge finds the original source PR and commit in permanent provenance and exits without allocating again.

The audit trail consists of workflow logs, source authorization, final PR review, the merge commit, and record provenance. In the single-editor phase the provenance field `review_url` links to the authenticated dispatch run instead of a source PR review. Keep the App credentials exclusive to their protected environments.

## Tags and snapshots

Tag verified default-branch commits with annotated tags in each applicable namespace.

- `schema/vX.Y.Z` for record contract changes.
- `policy/vX.Y.Z` for editorial and operational policy changes.
- `taxonomy/vX.Y.Z` for classification changes.
- `tooling/vX.Y.Z` for validator, publisher and workflow changes.
- `registry/YYYY-MM-DD` for a snapshot of a fixed commit. Additional snapshots on the same UTC day use `.2`, `.3`, and so on.

Publish schema compatibility changes under a new version and preserve validation support for published versions during migrations. Dispatch **Release registry snapshot** to build `registry.json` and `SHA256SUMS`, upload them to a draft, then publish the immutable release. Verify downloads with `sha256sum -c SHA256SUMS`. A retry uses the same draft or recognizes its completed release. Exposure statuses live in their records.

## Public website

CICDER's static public website at [cicder.org](https://cicder.org) is built from the separate [website repository](https://github.com/cicder/website). Registry changes reach the site after merging into `main`. The website publishes a validated public projection, keeps withdrawn identifiers addressable, and exposes its source revision in [build metadata](https://cicder.org/api/v1/metadata.json). The registry repository remains the source of truth.

The website publishes verified static assets through its own GitHub Actions workflow and Wrangler Direct Upload. With a website-only Actions dispatch credential configured, relevant canonical merges can request immediate publication. The website also reconciles independently on a schedule. The registry workflow does not hold Cloudflare credentials.
