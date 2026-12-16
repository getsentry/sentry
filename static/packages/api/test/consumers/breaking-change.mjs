/**
 * Whether a change is a breaking one, the way Craft reads conventional
 * commits to pick a major bump: `type(scope)!:` at the start of the
 * subject, or a `BREAKING CHANGE:` footer.
 *
 * @param {string | undefined} message A PR title or commit message.
 * @returns {boolean}
 */
export function isBreakingChange(message) {
  return /^\w+(?:\([^)]*\))?!:|^BREAKING[ -]CHANGE:/m.test(message ?? "");
}

/**
 * The message that names a CI run's change: the PR title on a pull request,
 * the merged commit's message on a push or in the merge queue.
 *
 * @param {any} event A GitHub Actions event payload (`GITHUB_EVENT_PATH`).
 * @returns {string | undefined}
 */
export function changeMessage(event) {
  return event?.pull_request?.title ?? event?.head_commit?.message ?? event?.merge_group?.head_commit?.message;
}

/** Where the package lives, so commits that touch it are in its changelog. */
const PACKAGE_DIR = "static/packages/api/";
/** The label openapi-diff.yml puts on spec changes for the package's changelog. */
const CHANGELOG_LABEL = "changelog: @sentry/api";

/**
 * The commits after `tag` up to `head` that make @sentry/api's next release a
 * major. Craft puts a commit in the package's changelog when it touches the
 * package or its PR has the changelog label (`.craft.yml`), and picks a major
 * when one of those is breaking.
 *
 * @param {object} options
 * @param {string} options.repository `owner/name`.
 * @param {string} options.tag The last release's tag, such as `api@3.38.0`.
 * @param {string} options.head The commit the next release would be cut from.
 * @param {string | undefined} options.token A token that can read the repository.
 * @param {typeof fetch} [options.fetch]
 * @returns {Promise<{ sha: string, subject: string }[]>}
 */
export async function pendingBreakingChanges({ repository, tag, head, token, fetch = globalThis.fetch }) {
  /** @param {string} path */
  async function get(path) {
    const response = await fetch(new URL(path, `https://api.github.com/repos/${repository}/`), {
      headers: {
        Accept: "application/vnd.github+json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
    });
    if (!response.ok) throw new Error(`GitHub answered ${response.status} for ${path}`);
    return response.json();
  }

  const range = `compare/${encodeURIComponent(tag)}...${encodeURIComponent(head)}`;
  const commits = [];
  for (let page = 1; ; page++) {
    const { commits: batch, total_commits: total } = await get(`${range}?per_page=100&page=${page}`);
    commits.push(...batch);
    if (batch.length === 0 || commits.length >= total) break;
  }

  const pending = [];
  for (const { sha, commit } of commits) {
    if (!isBreakingChange(commit.message)) continue;
    const pulls = await get(`commits/${sha}/pulls`);
    const labelled = pulls.some(({ labels }) => labels.some(({ name }) => name === CHANGELOG_LABEL));
    const touched = labelled || (await get(`commits/${sha}`)).files.some(({ filename }) => filename.startsWith(PACKAGE_DIR));
    if (touched) pending.push({ sha, subject: commit.message.split("\n", 1)[0] });
  }
  return pending;
}

/**
 * The commit a CI run's change goes on top of: the PR's base, the merge
 * queue's base, or the commit before a push.
 *
 * @param {any} event A GitHub Actions event payload (`GITHUB_EVENT_PATH`).
 * @returns {string | undefined}
 */
export function baseCommit(event) {
  return event?.pull_request?.base?.sha ?? event?.merge_group?.base_sha ?? event?.before;
}
