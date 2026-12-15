/**
 * Posts or updates one PR comment listing the new API findings each tool wrote to
 * its findings file, or saying its check couldn't run. Each tool owns a section of
 * the comment and only rewrites that one, so two tools' runs don't wipe each
 * other's findings. Findings the PR hasn't had before also get a separate comment
 * asking Junior to suggest fixes.
 *
 * Invoked via actions/github-script after the step that writes the file, i.e from
 * the lint job in `.github/workflows/pre-commit.yml` for flake8.
 */
import {readFileSync} from 'node:fs';

// the PublishStatus values check_new writes. Keep in sync with PublishStatus in
// tools/flake8_plugin.py, a literal union since node only runs erasable TS
type PublishStatus = 'public' | 'public_experimental' | 'private';

// the row every tool writes. Keep in sync with ApiEnforcementFindingRow in tools/api_guidelines/findings.py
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

// const objects rather than enums, since node runs this file by stripping types and that can't
// strip enum syntax
// the tools that write findings, in the order their sections show
export const Tool = {FLAKE8: 'flake8', SCHEMA_DIFF: 'schema-diff'} as const;
export type Tool = (typeof Tool)[keyof typeof Tool];
const TOOLS = Object.values(Tool);

const SectionState = {FINDINGS: 'findings', FAILED: 'failed', CLEAN: 'clean'} as const;
type SectionState = (typeof SectionState)[keyof typeof SectionState];
const SECTION_STATES = Object.values(SectionState);

interface Section {
  state: SectionState;
  // the markdown between the section's markers, kept as is when another tool writes
  content: string;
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
  // the tool whose findings these are, so only its section of the comment is rewritten
  tool: Tool;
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
// i.e <!-- FINDINGS:flake8 state=findings -->, so a run can tell each tool's section apart
const SECTION_PATTERN = new RegExp(
  `<!-- FINDINGS:(${TOOLS.join('|')}) state=(${SECTION_STATES.join('|')}) -->\\n([\\s\\S]*?)\\n<!-- /FINDINGS:\\1 -->`,
  'g'
);
// what each tool checks, for the line saying its check couldn't run
const TOOL_CHECKS: Record<Tool, string> = {
  [Tool.FLAKE8]: 'API findings',
  [Tool.SCHEMA_DIFF]: 'breaking API change',
};
// what each tool's findings mean, at the top of its section
const TOOL_INTROS: Record<Tool, string> = {
  [Tool.FLAKE8]:
    "This PR adds API inputs the schema doesn't declare, so the docs drift from what the code accepts and changes can break customers without anyone noticing. Heads-up only, doesn't block merge.",
  [Tool.SCHEMA_DIFF]:
    "This PR removes response fields that weren't deprecated first, which breaks clients that read them. Heads-up only, doesn't block merge.",
};
// what follows a tool's findings, i.e how to mark one as intentional
const TOOL_NOTES: Record<Tool, string> = {
  [Tool.FLAKE8]: `
If a method reads the same input more than once and we can't tell which read this PR added, every read is listed.

Add \`# api-exception: <rule> <status> - <reason>\` next to the error if it's intentional. Use \`debt-breaking\` as the status if a fix would reject input that works today. Note: the comment doesn't silence anything yet but will be used in the future to bypass these checks.`,
  [Tool.SCHEMA_DIFF]: '',
};
const APIS_ARE_PUBLIC_DOCS_URL =
  'https://develop.sentry.dev/backend/api/design/#apis-are-public';
// where to ask about a finding or the check itself, on the comments people have to act on
const CONTACT_LINE =
  'Questions or concerns about this comment? Reach out in #proj-fix-the-api on Slack.';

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
 * Each tool's section of the existing comment
 * `body` the existing comment's body
 * Returns {tool: section}. An old comment has none, and the next run rewrites it in sections
 */
function readSections(body: string): Map<Tool, Section> {
  const sections = new Map<Tool, Section>();
  for (const match of body.matchAll(SECTION_PATTERN)) {
    sections.set(match[1] as Tool, {state: match[2] as SectionState, content: match[3]!});
  }
  return sections;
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

/**
 * A tool's section when it found something
 * `tool` the tool
 * `findings` its findings
 * `blobUrl` the head commit's blob URL the line links point into
 * `runUrl` the run, for the findings past MAX_LISTED
 * Returns the section's markdown, with that tool's intro and notes
 */
function findingsContent(
  tool: Tool,
  findings: Finding[],
  blobUrl: string,
  runUrl: string
): string {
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
  return `${TOOL_INTROS[tool]}

${privateNote}${sections.join('\n')}${TOOL_NOTES[tool]}`;
}

/**
 * The whole comment, from every tool's section
 * `sections` {tool: section}, with the running tool's already replaced
 * `signatures` the signatures to carry forward, or null to leave them out
 * `stateMarker` the FIXED or FAILED marker, or null while there are findings
 * `footer` what follows the sections
 * Returns the body
 */
function commentBody(
  sections: Map<Tool, Section>,
  signatures: Set<string> | null,
  stateMarker: string | null,
  footer: string
): string {
  const blocks: string[] = [];
  for (const tool of TOOLS) {
    const section = sections.get(tool) ?? {state: SectionState.CLEAN, content: ''};
    blocks.push(
      `<!-- FINDINGS:${tool} state=${section.state} -->\n${section.content}\n<!-- /FINDINGS:${tool} -->`
    );
  }
  const marker = stateMarker === null ? '' : `\n${stateMarker}`;
  return `${header(signatures)}${marker}
## New API findings

${blocks.join('\n')}
${footer}`;
}

const FINDINGS_FOOTER = `Is this accurate? React with 👍 or 👎. If it's 👎, please reply with which finding is wrong so that we know what edge case to fix in our tooling

${CONTACT_LINE}`;
// replaces the findings once every section is clean, so the comment's reactions stay
const RESOLVED_FOOTER = `✅ No new API findings left, thanks!

Was the earlier comment accurate (it's in the edit history)? React with 👍 or 👎.`;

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
  tool,
  findingsPath,
  checkFailed,
  pingsEnabled = JUNIOR_PINGS_ENABLED,
}: SyncArgs): Promise<void> {
  // the Tool type only holds inside this file. The value comes from the workflow's TOOL env,
  // a plain string, so a typo in a caller would write a section no run reads back
  if (!TOOLS.includes(tool)) {
    throw new Error(`Unknown tool "${tool}", expected one of: ${TOOLS.join(', ')}`);
  }
  const {owner, repo} = context.repo;
  const pr = context.payload.pull_request;

  const runUrl = `${context.serverUrl}/${owner}/${repo}/actions/runs/${context.runId}`;

  const findings = checkFailed ? [] : readFindings(findingsPath);

  const comments = await github.paginate<IssueComment>(github.rest.issues.listComments, {
    owner,
    repo,
    issue_number: pr.number,
  });
  // the oldest, since github lists comments oldest first. A PR from before the tools took
  // turns can have a duplicate, and always picking the oldest keeps one source of state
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

  const blobUrl = `https://github.com/${owner}/${repo}/blob/${pr.head.sha}`;
  const sections = existing
    ? readSections(existing.body ?? '')
    : new Map<Tool, Section>();
  if (checkFailed) {
    sections.set(tool, {
      state: SectionState.FAILED,
      content: `Couldn't run the ${TOOL_CHECKS[tool]} check, see [the run](${runUrl}).`,
    });
  } else if (findings.length > 0) {
    sections.set(tool, {
      state: SectionState.FINDINGS,
      content: findingsContent(tool, findings, blobUrl, runUrl),
    });
  } else {
    sections.set(tool, {state: SectionState.CLEAN, content: ''});
  }
  let anyFindings = false;
  let anyFailed = false;
  for (const section of sections.values()) {
    anyFindings ||= section.state === SectionState.FINDINGS;
    anyFailed ||= section.state === SectionState.FAILED;
  }

  let body: string;
  if (anyFindings) {
    // a failed section still shows next to the findings, inside its own section
    body = commentBody(sections, carried, null, FINDINGS_FOOTER);
  } else if (anyFailed) {
    body = commentBody(sections, carried, NEW_API_FINDINGS_FAILED_MARKER, CONTACT_LINE);
  } else {
    if (!existing) {
      core.info('No new API findings.');
      return;
    }
    // a clean run after a failed one has nothing it fixed
    const fixed = !existing.body?.includes(NEW_API_FINDINGS_FAILED_MARKER);
    const marker = fixed ? NEW_API_FINDINGS_FIXED_MARKER : NEW_API_FINDINGS_FAILED_MARKER;
    body = commentBody(sections, carried, marker, RESOLVED_FOOTER);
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
  await github.rest.issues.createComment({
    owner,
    repo,
    issue_number: pr.number,
    body: pingBody(fresh, blobUrl),
  });
  core.info(`Asked Junior to suggest fixes on #${pr.number}.`);
}
