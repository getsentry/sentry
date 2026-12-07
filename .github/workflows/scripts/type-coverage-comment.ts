/**
 * Posts or updates the type coverage PR comment that
 * `format-type-coverage-comment.ts` formats.
 *
 * Invoked from `.github/workflows/type-coverage-diff.yml` via
 * actions/github-script. An empty body means the PR adds no type safety issues:
 * an existing comment is marked clean, and no comment is posted otherwise.
 */

interface IssueComment {
  id: number;
  body?: string;
  user?: {login: string} | null;
}

/**
 * The subset of the actions/github-script context we use, typed locally
 * because @actions/github isn't a repo dependency.
 */
interface SyncArgs {
  github: {
    rest: {
      issues: {
        listComments: unknown;
        createComment: (params: {
          owner: string;
          repo: string;
          issue_number: number;
          body: string;
        }) => Promise<unknown>;
        updateComment: (params: {
          owner: string;
          repo: string;
          comment_id: number;
          body: string;
        }) => Promise<unknown>;
      };
    };
    paginate: <T>(route: unknown, params: Record<string, unknown>) => Promise<T[]>;
  };
  context: {
    repo: {owner: string; repo: string};
    payload: {pull_request: {number: number}};
  };
  core: {info: (message: string) => void};
  body: string;
}

// Keep in sync with COMMENT_MARKER in format-type-coverage-comment.ts.
const TYPE_COVERAGE_COMMENT_MARKER = '<!-- TYPE_COVERAGE_DIFF -->';
const COMMENT_AUTHOR = 'github-actions[bot]';

const CLEAN_BODY = [
  TYPE_COVERAGE_COMMENT_MARKER,
  '## 📊 Type Coverage Diff',
  '',
  '✅ no issues found',
].join('\n');

export async function syncTypeCoverageComment({
  github,
  context,
  core,
  body,
}: SyncArgs): Promise<void> {
  const {owner, repo} = context.repo;
  const issue_number = context.payload.pull_request.number;

  const comments = await github.paginate<IssueComment>(github.rest.issues.listComments, {
    owner,
    repo,
    issue_number,
  });
  const existing = comments.find(
    comment =>
      comment.user?.login === COMMENT_AUTHOR &&
      comment.body?.includes(TYPE_COVERAGE_COMMENT_MARKER)
  );

  if (!body) {
    if (existing) {
      await github.rest.issues.updateComment({
        owner,
        repo,
        comment_id: existing.id,
        body: CLEAN_BODY,
      });
      core.info(`Marked the type coverage comment on #${issue_number} clean.`);
    } else {
      core.info('No new type safety issues.');
    }
    return;
  }

  if (existing) {
    await github.rest.issues.updateComment({owner, repo, comment_id: existing.id, body});
    core.info(`Updated the type coverage comment on #${issue_number}.`);
  } else {
    await github.rest.issues.createComment({owner, repo, issue_number, body});
    core.info(`Posted the type coverage comment on #${issue_number}.`);
  }
}
