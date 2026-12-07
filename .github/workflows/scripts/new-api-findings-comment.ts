/**
 * Posts or updates one PR comment listing the new API findings that
 * `tools.api_guidelines.check_new` wrote to its findings file, or saying the
 * check couldn't run. Findings the PR hasn't had before also get a separate
 * comment asking Junior to suggest fixes.
 *
 * Invoked from the lint job in `.github/workflows/pre-commit.yml` via
 * actions/github-script, after the step that writes the file.
 */
import {readFileSync} from 'node:fs';

// the PublishStatus values check_new writes. Keep in sync with PublishStatus in
// tools/flake8_plugin.py, a literal union since node only runs erasable TS
type PublishStatus = 'public' | 'public_experimental' | 'private';

// the row check_new writes. Keep in sync with FindingRow in tools/api_guidelines/check_new.py
interface Finding {
  // (rule, path, scope, key) as one JSON string, the same on every push since it has no line
  signature: string;
  path: string;
  // null when the tool has no source line, i.e the schema diff
  line: number | null;
  scope: string;
  key: string | null;
  // an ApiRule code, a string rather than a union so a new rule doesn't need a TS change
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
  // defaults to JUNIOR_PINGS_ENABLED, set by tests to cover both
  pingsEnabled?: boolean;
}

const NEW_API_FINDINGS_MARKER = '<!-- NEW_API_FINDINGS -->';
// read by the automations that track fixed PRs, so they don't depend on the wording
const NEW_API_FINDINGS_FIXED_MARKER = '<!-- NEW_API_FINDINGS_FIXED -->';
// a clean run after a failed one has nothing it fixed
const NEW_API_FINDINGS_FAILED_MARKER = '<!-- NEW_API_FINDINGS_FAILED -->';
// the signatures already handled on this PR, carried forward by every body so a failed or
// resolved run doesn't make old findings look new
const SIGNATURES_MARKER_PREFIX = '<!-- NEW_API_FINDINGS_SIGNATURES: ';
const SIGNATURES_MARKER_SUFFIX = ' -->';
// the jr automation only answers comments with this marker, and the cap counts them
const PING_MARKER = '<!-- NEW_API_FINDINGS_PING -->';
const MAX_PINGS = 3;
// turns the Junior pings off if its suggestions are bad. Signatures are still recorded
// while it's off, so turning it back on doesn't ping old findings
const JUNIOR_PINGS_ENABLED = true;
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

/**
 * The signatures the comment says it already handled
 * `body` the existing comment's body
 * Returns them, or null when the comment predates the marker
 */
function readSignatures(body: string): Set<string> | null {
  const start = body.indexOf(SIGNATURES_MARKER_PREFIX);
  if (start === -1) {
    return null;
  }
  const from = start + SIGNATURES_MARKER_PREFIX.length;
  const end = body.indexOf(SIGNATURES_MARKER_SUFFIX, from);
  // an unreadable marker is treated like a missing one, which records without pinging
  let parsed: unknown;
  try {
    parsed = JSON.parse(body.slice(from, end));
  } catch {
    return null;
  }
  // a set built from a string would hold its characters
  if (!Array.isArray(parsed) || !parsed.every(item => typeof item === 'string')) {
    return null;
  }
  return new Set(parsed);
}

/**
 * The listed findings grouped by rule, for the findings and ping comments
 * `findings` the findings in the check's path then line order
 * Returns {rule: findings} for the first MAX_LISTED, in that same order
 */
function groupByRule(findings: Finding[]): Map<string, Finding[]> {
  const byRule = new Map<string, Finding[]>();
  for (const finding of findings.slice(0, MAX_LISTED)) {
    const grouped = byRule.get(finding.rule) ?? [];
    grouped.push(finding);
    byRule.set(finding.rule, grouped);
  }
  return byRule;
}

/**
 * The marker lines every body starts with
 * `signatures` the signatures to carry forward, or null to leave them out
 */
function header(signatures: Set<string> | null): string {
  if (signatures === null) {
    return NEW_API_FINDINGS_MARKER;
  }
  // sorted, so an unchanged set gives the same body and the comment isn't re-edited
  const sorted = [...signatures].sort();
  return `${NEW_API_FINDINGS_MARKER}
${SIGNATURES_MARKER_PREFIX}${JSON.stringify(sorted)}${SIGNATURES_MARKER_SUFFIX}`;
}

/**
 * Where a finding without a source line is, as plain text
 * `finding` the finding
 * Returns its scope and key, i.e `GET /organizations/{xyz}/` · `200:role`, or only the scope
 * when it has no key
 */
function plainLocation(finding: Finding): string {
  if (finding.key === null) {
    return `\`${finding.scope}\``;
  }
  return `\`${finding.scope}\` · \`${finding.key}\``;
}

function findingsBody(
  findings: Finding[],
  owner: string,
  repo: string,
  sha: string,
  runUrl: string,
  signatures: Set<string> | null
): string {
  const blobUrl = `https://github.com/${owner}/${repo}/blob/${sha}`;
  const sections: string[] = [];
  for (const [rule, ruleFindings] of groupByRule(findings)) {
    // path -> line links, and the findings without a line to link to
    const byPath = new Map<string, string[]>();
    const unlinked: string[] = [];
    for (const finding of ruleFindings) {
      const status =
        finding.publish_status === 'public'
          ? ''
          : ` (${finding.publish_status.replaceAll('_', ' ')})`;
      if (finding.line === null) {
        unlinked.push(`- ${plainLocation(finding)}${status}`);
        continue;
      }
      const links = byPath.get(finding.path) ?? [];
      links.push(
        `[L${finding.line}](${blobUrl}/${finding.path}#L${finding.line})${status}`
      );
      byPath.set(finding.path, links);
    }
    const {title, fix, docs_url} = ruleFindings[0]!;
    const files: string[] = [];
    let count = unlinked.length;
    for (const [path, links] of byPath) {
      count += links.length;
      files.push(`- [${path.split('/').pop()}](${blobUrl}/${path}) ${links.join(', ')}`);
    }
    files.push(...unlinked);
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
  return `${header(signatures)}
## New API findings

This PR adds API inputs the schema doesn't declare, so the docs drift from what the code accepts and changes can break customers without anyone noticing. Heads-up only, doesn't block merge.

${privateNote}${sections.join('\n')}
If a method reads the same input more than once and we can't tell which read this PR added, every read is listed.

Add \`# api-exception: <rule> <status> - <reason>\` next to the error if it's intentional. Use \`debt-breaking\` as the status if a fix would reject input that works today. Note: the comment doesn't silence anything yet but will be used in the future to bypass these checks.

Is this accurate? React with 👍 or 👎. If it's 👎, please reply with which finding is wrong so that we know what edge case to fix in our tooling`;
}

function failedBody(runUrl: string, signatures: Set<string> | null): string {
  return `${header(signatures)}
${NEW_API_FINDINGS_FAILED_MARKER}
## New API findings

Couldn't run the API findings check, see [the run](${runUrl}).`;
}

/**
 * Replaces the comment once nothing is found, so its reactions stay. `fixed`
 * is false when the comment never listed findings since the check last failed.
 */
function resolvedBody(fixed: boolean, signatures: Set<string> | null): string {
  const marker = fixed ? NEW_API_FINDINGS_FIXED_MARKER : NEW_API_FINDINGS_FAILED_MARKER;
  return `${header(signatures)}
${marker}
## New API findings

✅ No new API findings left, thanks!

Was the earlier comment accurate (it's in the edit history)? React with 👍 or 👎.`;
}

/**
 * The comment asking Junior to suggest fixes
 * `findings` the findings whose signatures are new on this PR
 * `blobUrl` the head commit's blob URL the line links point into
 * Returns the body, listing only those findings so Junior doesn't redo the old ones
 */
function pingBody(findings: Finding[], blobUrl: string): string {
  const sections: string[] = [];
  for (const [rule, ruleFindings] of groupByRule(findings)) {
    const {title, fix, docs_url} = ruleFindings[0]!;
    sections.push(`**${title}** · \`${rule}\`: ${fix} See [the docs](${docs_url}).`, '');
    for (const finding of ruleFindings) {
      if (finding.line === null) {
        sections.push(`- ${plainLocation(finding)}`);
        continue;
      }
      sections.push(
        `- [${finding.path}#L${finding.line}](${blobUrl}/${finding.path}#L${finding.line})`
      );
    }
    sections.push('');
  }
  if (findings.length > MAX_LISTED) {
    sections.push(`And ${findings.length - MAX_LISTED} more.`, '');
  }
  return `${PING_MARKER}
@sentry-junior please suggest fixes for these new API findings. Use \`suggestion\` blocks on lines in the diff, and a regular comment with a diff for anything outside it.

If a finding looks like a false positive, don't suggest a fix for it. Reply with one line starting with "this may be a false positive:" and why, and still suggest fixes for the others. Don't react to any comment.

${sections.join('\n')}`;
}

export async function syncNewApiFindingsComment({
  github,
  context,
  core,
  findingsPath,
  checkFailed,
  pingsEnabled = JUNIOR_PINGS_ENABLED,
}: SyncArgs): Promise<void> {
  const {owner, repo} = context.repo;
  const pr = context.payload.pull_request;

  const runUrl = `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`;

  const findings = checkFailed ? [] : readFindings(findingsPath);

  const comments = await github.paginate<IssueComment>(github.rest.issues.listComments, {
    owner,
    repo,
    issue_number: pr.number,
  });
  const existing = comments.find(comment =>
    comment.body?.includes(NEW_API_FINDINGS_MARKER)
  );

  // a PR with no comment yet has handled nothing. One whose comment predates the marker
  // (open on the day this shipped) is null, so its findings get recorded without a ping
  const previous = existing ? readSignatures(existing.body ?? '') : new Set<string>();
  const fresh: Finding[] = [];
  const signatures = new Set(previous ?? []);
  for (const finding of findings) {
    if (previous !== null && !previous.has(finding.signature)) {
      fresh.push(finding);
    }
    signatures.add(finding.signature);
  }
  // a pre-marker comment stays unmarked until a run actually has findings to record
  const carried = previous === null && findings.length === 0 ? null : signatures;

  let body: string | null = null;
  if (checkFailed) {
    body = failedBody(runUrl, carried);
  } else if (findings.length > 0) {
    body = findingsBody(findings, owner, repo, pr.head.sha, runUrl, carried);
  } else {
    if (!existing) {
      core.info('No new API findings.');
      return;
    }
    body = resolvedBody(
      !existing.body?.includes(NEW_API_FINDINGS_FAILED_MARKER),
      carried
    );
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

  if (fresh.length === 0) {
    return;
  }
  if (!pingsEnabled) {
    core.info('Junior pings are off.');
    return;
  }
  let pings = 0;
  for (const comment of comments) {
    if (comment.body?.includes(PING_MARKER)) {
      pings += 1;
    }
  }
  // findings past the cap are still recorded, so they never ping later
  if (pings >= MAX_PINGS) {
    core.info(`#${pr.number} already has ${MAX_PINGS} Junior pings.`);
    return;
  }
  const blobUrl = `https://github.com/${owner}/${repo}/blob/${pr.head.sha}`;
  await github.rest.issues.createComment({
    owner,
    repo,
    issue_number: pr.number,
    body: pingBody(fresh, blobUrl),
  });
  core.info(`Asked Junior to suggest fixes on #${pr.number}.`);
}
