/**
 * Posts or updates one PR comment listing the new API findings that
 * `tools.api_guidelines.check_new` wrote to its findings file, or saying the
 * check couldn't run.
 *
 * Invoked from the lint job in `.github/workflows/pre-commit.yml` via
 * actions/github-script, after the step that writes the file.
 */
import {readFileSync} from 'node:fs';

// the PublishStatus values check_new writes. Keep in sync with PublishStatus in
// tools/flake8_plugin.py, a literal union since node only runs erasable TS
type PublishStatus = 'public' | 'public_experimental' | 'private';

interface Finding {
  path: string;
  line: number;
  rule: string;
  title: string;
  fix: string;
  docs_url: string;
  publish_status: PublishStatus;
}

interface IssueComment {
  id: number;
  body?: string;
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
    serverUrl: string;
    runId: number;
    payload: {pull_request: {number: number; head: {sha: string}}};
  };
  core: {info: (message: string) => void};
  findingsPath: string;
  checkFailed: boolean;
}

const NEW_API_FINDINGS_MARKER = '<!-- NEW_API_FINDINGS -->';
// read by the automations that track fixed PRs, so they don't depend on the wording
const NEW_API_FINDINGS_FIXED_MARKER = '<!-- NEW_API_FINDINGS_FIXED -->';
// a clean run after a failed one has nothing it fixed
const NEW_API_FINDINGS_FAILED_MARKER = '<!-- NEW_API_FINDINGS_FAILED -->';
const APIS_ARE_PUBLIC_DOCS_URL =
  'https://develop.sentry.dev/backend/api/design/#apis-are-public';

// keeps the comment well under githubs character limit since a renamed file's
// findings all show as new
const MAX_LISTED = 50;

/**
 * The findings the check wrote. The check doesn't write the file when it had
 * nothing to scan, which means there's nothing to report.
 */
function readFindings(findingsPath: string): Finding[] {
  let raw: string;
  try {
    raw = readFileSync(findingsPath, 'utf8');
  } catch (error) {
    if ((error as NodeJS.ErrnoException).code === 'ENOENT') {
      return [];
    }
    throw error;
  }
  return JSON.parse(raw) as Finding[];
}

function findingsBody(
  findings: Finding[],
  owner: string,
  repo: string,
  sha: string,
  runUrl: string
): string {
  const blobUrl = `https://github.com/${owner}/${repo}/blob/${sha}`;
  // rule -> path -> line links, in the check's path then line order
  const byRule = new Map<string, Map<string, string[]>>();
  const ruleInfo = new Map<string, Pick<Finding, 'title' | 'fix' | 'docs_url'>>();
  for (const finding of findings.slice(0, MAX_LISTED)) {
    if (!byRule.has(finding.rule)) {
      byRule.set(finding.rule, new Map());
      ruleInfo.set(finding.rule, {
        title: finding.title,
        fix: finding.fix,
        docs_url: finding.docs_url,
      });
    }
    const byPath = byRule.get(finding.rule)!;
    const links = byPath.get(finding.path) ?? [];
    let link = `[L${finding.line}](${blobUrl}/${finding.path}#L${finding.line})`;
    if (finding.publish_status !== 'public') {
      link += ` (${finding.publish_status.replaceAll('_', ' ')})`;
    }
    links.push(link);
    byPath.set(finding.path, links);
  }

  const sections: string[] = [];
  for (const [rule, byPath] of byRule) {
    const {title, fix, docs_url} = ruleInfo.get(rule)!;
    const files: string[] = [];
    let count = 0;
    for (const [path, links] of byPath) {
      count += links.length;
      files.push(`- [${path.split('/').pop()}](${blobUrl}/${path}) ${links.join(', ')}`);
    }
    sections.push(
      `**${title}** · \`${rule}\` · ${count}`,
      '',
      `${fix} See [the docs on how you can fix it](${docs_url}).`,
      '',
      ...files,
      ''
    );
  }
  if (findings.length > MAX_LISTED) {
    sections.push(
      `And ${findings.length - MAX_LISTED} more, see [the run](${runUrl}).`,
      ''
    );
  }

  // the fix links go to the publishing docs, so say why a private endpoint is held to them too
  const privateNote = findings.some(finding => finding.publish_status === 'private')
    ? `Private endpoints count too: [every endpoint is public](${APIS_ARE_PUBLIC_DOCS_URL}), even if it isn't documented, so the same rules apply.\n\n`
    : '';
  return `${NEW_API_FINDINGS_MARKER}
## New API findings

This PR adds API inputs the schema doesn't declare, so the docs drift from what the code accepts and changes can break customers without anyone noticing. Heads-up only, doesn't block merge.

${privateNote}${sections.join('\n')}
If a method reads the same input more than once and we can't tell which read this PR added, every read is listed.

Add \`# api-exception: <rule> <status> - <reason>\` next to the error if it's intentional. Use \`debt-breaking\` as the status if a fix would reject input that works today. Note: the comment doesn't silence anything yet but will be used in the future to bypass these checks.

Is this accurate? React with 👍 or 👎. If it's 👎, please reply with which finding is wrong so that we know what edge case to fix in our tooling`;
}

function failedBody(runUrl: string): string {
  return `${NEW_API_FINDINGS_MARKER}
${NEW_API_FINDINGS_FAILED_MARKER}
## New API findings

Couldn't run the API findings check, see [the run](${runUrl}).`;
}

/**
 * Replaces the comment once nothing is found, so its reactions stay. `fixed`
 * is false when the comment never listed findings since the check last failed.
 */
function resolvedBody(fixed: boolean): string {
  const marker = fixed ? NEW_API_FINDINGS_FIXED_MARKER : NEW_API_FINDINGS_FAILED_MARKER;
  return `${NEW_API_FINDINGS_MARKER}
${marker}
## New API findings

✅ No new API findings left, thanks!

Was the earlier comment accurate (it's in the edit history)? React with 👍 or 👎.`;
}

export async function syncNewApiFindingsComment({
  github,
  context,
  core,
  findingsPath,
  checkFailed,
}: SyncArgs): Promise<void> {
  const {owner, repo} = context.repo;
  const pr = context.payload.pull_request;

  const runUrl = `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`;

  let body: string | null = null;
  if (checkFailed) {
    body = failedBody(runUrl);
  } else {
    const findings = readFindings(findingsPath);
    if (findings.length > 0) {
      body = findingsBody(findings, owner, repo, pr.head.sha, runUrl);
    }
  }

  const comments = await github.paginate<IssueComment>(github.rest.issues.listComments, {
    owner,
    repo,
    issue_number: pr.number,
  });
  const existing = comments.find(comment =>
    comment.body?.includes(NEW_API_FINDINGS_MARKER)
  );

  if (body === null) {
    if (!existing) {
      core.info('No new API findings.');
      return;
    }
    body = resolvedBody(!existing.body?.includes(NEW_API_FINDINGS_FAILED_MARKER));
  }

  // every clean push would otherwise re-edit the resolved comment
  if (existing?.body === body) {
    core.info(`The new API findings comment on #${pr.number} is up to date.`);
    return;
  }

  if (existing) {
    await github.rest.issues.updateComment({owner, repo, comment_id: existing.id, body});
    core.info(`Updated the new API findings comment on #${pr.number}.`);
  } else {
    await github.rest.issues.createComment({owner, repo, issue_number: pr.number, body});
    core.info(`Posted the new API findings comment on #${pr.number}.`);
  }
}
