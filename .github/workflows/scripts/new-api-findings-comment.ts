/**
 * Posts or updates one PR comment listing the new API findings each tool wrote to
 * its findings file, or saying its check couldn't run. Each tool owns a section of
 * the comment and only rewrites that one, so two tools' runs don't wipe each
 * other's findings. A section a tool hasn't written for the head commit shows as
 * running, so the comment never resolves before every tool reports. Once they all
 * have, findings the PR hasn't had before get one comment asking Junior to fix
 * them, and earlier asks whose findings are all fixed get hidden.
 *
 * Invoked via actions/github-script from `.github/workflows/api-findings-comment.yml`,
 * which each tool's workflow calls after uploading its findings file.
 */
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';

// mirrors PublishStatus in tools/flake8_plugin.py, which every tool but decision lint writes. A
// literal union since node only runs erasable TS
type PublishStatus = 'private' | 'experimental' | 'public_experimental' | 'public';

// the line the PR deleted that a spec-level finding comes from. Keep in sync with
// ApiEnforcementDeletedLineRow in tools/api_guidelines/findings.py
export interface DeletedLineMatch {
  // the field name it matched
  field: string;
  // its number at the merge base
  line: number;
  path: string;
}

// the row every tool writes. Keep in sync with ApiEnforcementFindingRow in tools/api_guidelines/findings.py
export interface Finding {
  // (rule, path, scope, key) as one JSON string, the same on every push since it has no line
  signature: string;
  path: string;
  // null when the tool has no source line, i.e the schema diff
  line: number | null;
  deleted: DeletedLineMatch | null;
  scope: string;
  key: string | null;
  // an ApiRule code, a string rather than a union so a new rule doesn't need a TS change
  rule: string;
  title: string;
  fix: string;
  docs_url: string;
  // null when the tool can't tell which endpoint it's in, i.e decision lint
  publish_status: PublishStatus | null;
}

// const objects rather than enums, since node runs this file by stripping types and that can't
// strip enum syntax
// the tools that write findings, in the order their sections show
export const Tool = {
  FLAKE8: 'flake8',
  SCHEMA_DIFF: 'schema-diff',
  OPENAPI_RESPONSE: 'openapi-response',
  DECISION_LINT: 'decision-lint',
} as const;
export type Tool = (typeof Tool)[keyof typeof Tool];
const TOOLS = Object.values(Tool);

const SectionState = {
  FINDINGS: 'findings',
  FAILED: 'failed',
  CLEAN: 'clean',
  RUNNING: 'running',
} as const;
type SectionState = (typeof SectionState)[keyof typeof SectionState];
const SECTION_STATES = Object.values(SectionState);

// what a section remembers between runs, in its marker
interface SectionData {
  // the signatures Junior hasn't been asked about, recorded once it is. Only these, since
  // the header already carries the rest and the comment has a size limit
  newSignatures: string[];
  // the ping lines for the findings Junior hasn't been asked about, sent once every section
  // reports, or empty when there are none
  ping: string;
  // the signatures the ping lines list, which is all a ping records, so a ping past
  // MAX_LISTED stays the same size
  pingSignatures: string[];
  // the signatures of its findings an earlier ping asked about, so a ping can be hidden
  // once none are left. Only these, to keep the comment under its size limit
  askedSignatures: string[];
}

interface Section {
  state: SectionState;
  // the head commit the section is about, or null when no run has written it
  sha: string | null;
  // null when the section can't say what it found, i.e its check failed or is still running
  data: SectionData | null;
  // the markdown between the section's markers, kept as is when another tool writes
  content: string;
}

interface IssueComment {
  id: number;
  node_id: string;
  body?: string;
}

interface CheckRun {
  name: string;
  conclusion: string | null;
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
        deleteComment: (params: {
          owner: string;
          repo: string;
          comment_id: number;
        }) => Promise<unknown>;
      };
      checks: {listForRef: unknown};
    };
    paginate: <T>(route: unknown, params: Record<string, unknown>) => Promise<T[]>;
    graphql: <T>(query: string, variables: Record<string, unknown>) => Promise<T>;
  };
  context: {
    repo: {owner: string; repo: string};
    serverUrl: string;
    runId: number;
    payload: {pull_request: {number: number; head: {sha: string; ref: string}}};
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
// carried by every body once a section has shown findings, so a clean run can tell the PR fixed
// them, even ones a push's running rewrite dropped before they were recorded as handled
const HAD_FINDINGS_MARKER = '<!-- NEW_API_FINDINGS_HAD_FINDINGS -->';
const MARKER_SUFFIX = ' -->';
// the jr automation only answers comments with this marker, and the cap counts them
const PING_MARKER = '<!-- NEW_API_FINDINGS_PING -->';
// the signatures a ping asked about, so it can be hidden once they're all fixed
const PING_SIGNATURES_MARKER_PREFIX = '<!-- NEW_API_FINDINGS_PING_SIGNATURES: ';
const MAX_PINGS = 3;
// Junior's fix PRs don't ping it. Checks the branch, since its other PRs should still ping
const JUNIOR_FIX_BRANCH_PREFIX = 'jr-api-fix/';
// turns the Junior pings off if its suggestions are bad. Signatures are still recorded
// while it's off, so turning it back on doesn't ping old findings
const JUNIOR_PINGS_ENABLED = true;
// i.e <!-- FINDINGS:flake8 state=findings sha=abc123 data={...} -->, so a run can tell each
// tool's section apart. A comment from before sha and data has neither
const SECTION_PATTERN = new RegExp(
  `<!-- FINDINGS:(${TOOLS.join('|')}) state=(${SECTION_STATES.join('|')})(?: sha=([0-9a-f]+))?(?: data=(.*?))? -->\\n([\\s\\S]*?)\\n<!-- /FINDINGS:\\1 -->`,
  'g'
);
// what each tool's section is called, since a tool's name means nothing to a PR author
const TOOL_LABELS: Record<Tool, string> = {
  [Tool.FLAKE8]: 'Undeclared inputs',
  [Tool.SCHEMA_DIFF]: 'Removed response fields',
  [Tool.OPENAPI_RESPONSE]: 'Undocumented responses',
  [Tool.DECISION_LINT]: 'AI Model Decision Lint API Rules',
};
// why each tool's findings matter, collapsed under its findings since the table is what
// the author acts on
const TOOL_WHY: Record<Tool, string> = {
  [Tool.FLAKE8]:
    "The docs won't match what the endpoint accepts, and changes can break clients unnoticed. Doesn't block merge.",
  [Tool.SCHEMA_DIFF]:
    "Removing a response field breaks clients that read it. Doesn't block merge.",
  [Tool.OPENAPI_RESPONSE]:
    "A test got a response the schema doesn't describe, so clients built from the docs won't expect it. Doesn't block merge.",
  [Tool.DECISION_LINT]:
    "These can break existing clients or go against our API design rules. A model finds them, so some can be wrong. Doesn't block merge.",
};
// how to mark a tool's finding intentional, or null when the tool has no way to. Kept out
// of the tool's section in one block at the end, since it's how an author opts out of the check
const TOOL_EXCEPTION_NOTES: Record<Tool, string | null> = {
  [Tool.FLAKE8]: `Add \`# api-exception: <rule> <status> - <reason>\` on the line (\`debt-breaking\` if fixing it would reject input that works today, \`debt-safe\` if it's safe to fix directly, \`accepted\` if it's meant to stay like this). Doesn't silence the check yet.

Every read is listed when the PR didn't add any of them, i.e. it made the endpoint public or removed a declaration.`,
  // removed fields have no inline exception to mark them with
  [Tool.SCHEMA_DIFF]: null,
  // a response has no line of its own to mark, so its exception lives in exceptions.json
  [Tool.OPENAPI_RESPONSE]:
    'Run the test with `SENTRY_OPENAPI_RESPONSE_CHECK=report`, then `make api-baseline ARGS="--update"`, and set the finding\'s `status` in `api_exceptions/exceptions.json`.',
  // the linter has no exceptions, only the override label for the whole check
  [Tool.DECISION_LINT]: null,
};

/**
 * A collapsed block, closed until someone opens it
 * `summary` the html it shows while closed, since markdown doesn't render inside <summary>
 * `body` the markdown it hides
 * Returns the block
 */
function collapsed(summary: string, body: string): string {
  return `<details>
<summary>${summary}</summary>

${body}

</details>`;
}
const APIS_ARE_PUBLIC_DOCS_URL =
  'https://develop.sentry.dev/backend/api/design/#apis-are-public';
// where to ask about a finding or the check itself, on the comments people have to act on
const CONTACT_LINE = 'Questions? #proj-fix-the-api';

// keeps the comment well under githubs character limit since a renamed file's
// findings all show as new
const MAX_LISTED = 50;

const PING_STATES_QUERY = `query($ids: [ID!]!) {
  nodes(ids: $ids) { ... on IssueComment { id isMinimized } }
}`;
const HIDE_PING_MUTATION = `mutation($id: ID!) {
  minimizeComment(input: {subjectId: $id, classifier: OUTDATED}) { clientMutationId }
}`;

/**
 * The name of a tool's comment job. Keep in sync with the job name in
 * .github/workflows/api-findings-comment.yml
 * `tool` the tool
 * Returns the name, which github prefixes with the calling job's id
 */
function commentJobName(tool: Tool): string {
  return `Comment ${tool} API findings (report-only)`;
}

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
 * JSON to put inside an HTML comment
 * `value` what to write
 * Returns its JSON, with > escaped so no value can end the comment early
 */
function markerJson(value: unknown): string {
  return JSON.stringify(value).replaceAll('>', '\\u003e');
}

/**
 * Whether a parsed marker value is a list of signatures
 * `value` the parsed value
 * Returns true when it's a list of strings, since a set built from a string would hold its characters
 */
function isSignatureList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every(item => typeof item === 'string');
}

/**
 * The signatures a marker lists
 * `body` the comment's body
 * `prefix` the marker's start, i.e SIGNATURES_MARKER_PREFIX
 * Returns them, or null when the comment has no readable marker
 */
function readSignatures(body: string, prefix: string): Set<string> | null {
  const start = body.indexOf(prefix);
  if (start === -1) {
    return null;
  }
  const from = start + prefix.length;
  const end = body.indexOf(MARKER_SUFFIX, from);
  // an unreadable marker is treated like a missing one, which records without pinging
  let parsed: unknown;
  try {
    parsed = JSON.parse(body.slice(from, end));
  } catch {
    return null;
  }
  if (!isSignatureList(parsed)) {
    return null;
  }
  return new Set(parsed);
}

/**
 * A section's data from its marker
 * `raw` the JSON after data=, or undefined when the marker has none
 * Returns it, or null when it's missing or unreadable
 */
function readSectionData(raw: string | undefined): SectionData | null {
  if (raw === undefined) {
    return null;
  }
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  const data = parsed as Partial<SectionData> | null;
  if (
    typeof data !== 'object' ||
    data === null ||
    !isSignatureList(data.newSignatures) ||
    typeof data.ping !== 'string' ||
    !isSignatureList(data.pingSignatures) ||
    !isSignatureList(data.askedSignatures)
  ) {
    return null;
  }
  return {
    newSignatures: data.newSignatures,
    ping: data.ping,
    pingSignatures: data.pingSignatures,
    askedSignatures: data.askedSignatures,
  };
}

/**
 * Each tool's section of the existing comment
 * `body` the existing comment's body
 * Returns {tool: section}. An old comment has none, and the next run rewrites it in sections
 */
function readSections(body: string): Map<Tool, Section> {
  const sections = new Map<Tool, Section>();
  for (const match of body.matchAll(SECTION_PATTERN)) {
    sections.set(match[1] as Tool, {
      state: match[2] as SectionState,
      sha: match[3] ?? null,
      data: readSectionData(match[4]),
      content: match[5]!,
    });
  }
  return sections;
}

/**
 * A clean section
 * `tool` the tool
 * `sha` the head commit it ran on
 * Returns the section, the same whether the tool wrote it or another run found its job done
 */
function cleanSection(tool: Tool, sha: string): Section {
  return {
    state: SectionState.CLEAN,
    sha,
    data: {newSignatures: [], ping: '', pingSignatures: [], askedSignatures: []},
    content: `✅ <b>${TOOL_LABELS[tool]}</b> - no new findings`,
  };
}

/**
 * A section whose tool hasn't reported on the head commit
 * `tool` the tool
 * `sha` the commit it last reported on, or null when it never has
 * `head` the head commit it hasn't reported on
 * Returns the section
 */
function runningSection(tool: Tool, sha: string | null, head: string): Section {
  return {
    state: SectionState.RUNNING,
    sha,
    data: null,
    content: `⚠️ <b>${TOOL_LABELS[tool]}</b> - hasn't reported on \`${head.slice(0, 7)}\` yet, this tool is still running.`,
  };
}

/**
 * The tools whose comment job already finished on a commit. A tool that found nothing
 * before the comment existed didn't write its section, so this tells it apart from one
 * still running. The comment jobs share a concurrency group, so the other job either
 * finished before this one or runs after it
 * `args` the github client and repo
 * `sha` the head commit
 * Returns the tools
 */
async function toolsDone(
  {github, context}: Pick<SyncArgs, 'github' | 'context'>,
  sha: string
): Promise<Set<Tool>> {
  const {owner, repo} = context.repo;
  const runs = await github.paginate<CheckRun>(github.rest.checks.listForRef, {
    owner,
    repo,
    ref: sha,
    per_page: 100,
  });
  const done = new Set<Tool>();
  for (const run of runs) {
    for (const tool of TOOLS) {
      if (
        run.name.endsWith(` / ${commentJobName(tool)}`) &&
        run.conclusion === 'success'
      ) {
        done.add(tool);
      }
    }
  }
  return done;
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
function header(signatures: Set<string> | null, hadFindings: boolean): string {
  const lines = [NEW_API_FINDINGS_MARKER];
  if (signatures !== null) {
    // sorted, so an unchanged set gives the same body and the comment isn't re-edited
    const sorted = [...signatures].sort();
    lines.push(`${SIGNATURES_MARKER_PREFIX}${markerJson(sorted)}${MARKER_SUFFIX}`);
  }
  if (hadFindings) {
    lines.push(HAD_FINDINGS_MARKER);
  }
  return lines.join('\n');
}

/**
 * Where a finding without a source line is, as plain text
 * `finding` the finding
 * Returns its scope and key, i.e `GET /organizations/{xyz}/` · `200:role`, or only the scope
 * when it has no key
 */
function plainLocation(finding: Finding): string {
  return `\`${finding.scope}\`${keyTag(finding)}`;
}

/**
 * What a finding is about within its scope, i.e the param or status, after its location
 * `finding` the finding
 * Returns " · `query:id`", or nothing when the scope is enough
 */
function keyTag(finding: Finding): string {
  return finding.key === null ? '' : ` · \`${finding.key}\``;
}

/**
 * Text for a markdown table cell
 * `text` the text
 * Returns it with | escaped, since one would end the cell early
 */
function cell(text: string): string {
  return text.replaceAll('|', '\\|');
}

/**
 * The tag after a finding on an endpoint that isn't public
 * `finding` the finding
 * Returns i.e " (public experimental)", or nothing for a public one or one whose endpoint
 * isn't known
 */
function statusTag(finding: Finding): string {
  if (finding.publish_status === null || finding.publish_status === 'public') {
    return '';
  }
  return ` (${finding.publish_status.replaceAll('_', ' ')})`;
}

// where a finding's links point into
interface FindingLinks {
  // the head commit's blob URL, for lines the head has
  blobUrl: string;
  // the PR's Files changed tab, for lines the PR deletes, which the head doesn't have
  filesUrl: string;
}

/**
 * The link to a line the PR deletes, in the Files changed tab
 * `filesUrl` the PR's Files changed tab
 * `path` the file the tab shows it under
 * `line` its number at the merge base
 * Returns i.e "<filesUrl>#diff-<sha256 of the path>L12". github anchors each file at the sha256
 * of its path, and L is the merge base's side of the diff
 */
function deletedLineUrl(filesUrl: string, path: string, line: number): string {
  const fileHash = createHash('sha256').update(path).digest('hex');
  return `${filesUrl}#diff-${fileHash}L${line}`;
}

/**
 * The findings of a tool that points at source lines, one row each since every rule
 * has its own fix
 * `findings` the findings to list
 * `links` where the line links point into
 * Returns a rule | where | fix table
 */
function whereTable(findings: Finding[], {blobUrl}: FindingLinks): string {
  const rows = ['| Rule | Where | Fix |', '|---|---|---|'];
  for (const finding of findings) {
    const where =
      finding.line === null
        ? plainLocation(finding)
        : `[${finding.path.split('/').pop()}#L${finding.line}](${blobUrl}/${finding.path}#L${finding.line})${keyTag(finding)}`;
    rows.push(
      `| \`${finding.rule}\` ${cell(finding.title)} | ${cell(where)}${statusTag(finding)} | ${cell(finding.fix)} [Docs](${finding.docs_url}) |`
    );
  }
  return rows.join('\n');
}

/**
 * An endpoint | field table
 * `findings` the findings, one row each
 * `filesUrl` the PR's Files changed tab, or null to skip links, i.e under a group's link
 * Returns the table's lines
 */
function endpointTable(findings: Finding[], filesUrl: string | null): string[] {
  const rows = ['| Endpoint | Field |', '|---|---|'];
  for (const finding of findings) {
    let field = finding.key === null ? '-' : `\`${cell(finding.key)}\``;
    if (filesUrl !== null && finding.deleted !== null) {
      field = `[${field}](${deletedLineUrl(filesUrl, finding.deleted.path, finding.deleted.line)})`;
    }
    rows.push(`| \`${cell(finding.scope)}\`${statusTag(finding)} | ${field} |`);
  }
  return rows;
}

// the findings of one field removed on one deleted line
interface DeletedFieldGroup {
  deleted: DeletedLineMatch;
  findings: Finding[];
}

/**
 * The findings grouped by the deleted line and field they link to
 * `findings` the findings of one rule
 * Returns the groups in first-seen order, and the findings with no deleted line
 */
function groupByDeletedLine(findings: Finding[]): {
  groups: DeletedFieldGroup[];
  unlinked: Finding[];
} {
  // by field too, since one line can name two fields, i.e "role": attrs["teamRole"]
  const byGroupKey = new Map<string, DeletedFieldGroup>();
  const unlinked: Finding[] = [];
  for (const finding of findings) {
    if (finding.deleted === null) {
      unlinked.push(finding);
      continue;
    }
    const {path, line, field} = finding.deleted;
    const groupKey = `${path}:${line}:${field}`;
    const group = byGroupKey.get(groupKey) ?? {deleted: finding.deleted, findings: []};
    group.findings.push(finding);
    byGroupKey.set(groupKey, group);
  }
  return {groups: [...byGroupKey.values()], unlinked};
}

/**
 * The findings of a tool that points at spec fields, one block per rule with its fix
 * above it, since every row of a rule has the same fix
 * `findings` the findings to list
 * `links` where the line links point into
 * Returns the blocks. Fields removed on one deleted line show once, linked, with their
 * responses collapsed. The rest go in a table
 */
function fieldTables(findings: Finding[], {filesUrl}: FindingLinks): string {
  const blocks: string[] = [];
  for (const [rule, ruleFindings] of groupByRule(findings)) {
    const {fix, docs_url} = ruleFindings[0]!;
    const {groups, unlinked} = groupByDeletedLine(ruleFindings);
    const lines = [`\`${rule}\` ${fix} [Docs](${docs_url})`];
    const tableFindings: Finding[] = [];
    for (const {deleted, findings: grouped} of groups) {
      // one response has nothing to collapse, so it's a linked row in the table
      if (grouped.length === 1) {
        tableFindings.push(grouped[0]!);
        continue;
      }
      const url = deletedLineUrl(filesUrl, deleted.path, deleted.line);
      lines.push(
        '',
        `[\`${deleted.field}\`](${url}) removed from ${grouped.length} responses`,
        '',
        collapsed('Responses', endpointTable(grouped, null).join('\n'))
      );
    }
    tableFindings.push(...unlinked);
    if (tableFindings.length > 0) {
      lines.push('', ...endpointTable(tableFindings, filesUrl));
    }
    blocks.push(lines.join('\n'));
  }
  return blocks.join('\n\n');
}

// how each tool lays out its findings, given the ones to list and where links point into
const TOOL_TABLES: Record<Tool, (findings: Finding[], links: FindingLinks) => string> = {
  [Tool.FLAKE8]: whereTable,
  [Tool.SCHEMA_DIFF]: fieldTables,
  [Tool.OPENAPI_RESPONSE]: whereTable,
  [Tool.DECISION_LINT]: whereTable,
};

/**
 * A tool's section when it found something, collapsed so a PR with many findings
 * stays short until someone opens it
 * `tool` the tool
 * `findings` its findings
 * `links` where the line links point into
 * `runUrl` the run, for the findings past MAX_LISTED
 * Returns the section, its status line as the summary and why collapsed under the findings
 */
function findingsContent(
  tool: Tool,
  findings: Finding[],
  links: FindingLinks,
  runUrl: string
): string {
  const noun = findings.length === 1 ? 'finding' : 'findings';
  const lines = [TOOL_TABLES[tool](findings.slice(0, MAX_LISTED), links), ''];
  if (findings.length > MAX_LISTED) {
    lines.push(`And ${findings.length - MAX_LISTED} more, see [the run](${runUrl}).`, '');
  }
  let why = TOOL_WHY[tool];
  // the fix links go to the publishing docs, so say why a private endpoint is held to them too
  if (findings.some(finding => finding.publish_status === 'private')) {
    why += `\n\nPrivate endpoints count too, since [every endpoint is public](${APIS_ARE_PUBLIC_DOCS_URL}).`;
  }
  lines.push(collapsed('<b>Why</b>', why));
  return collapsed(
    `❗ <b>${TOOL_LABELS[tool]}</b> - ${findings.length} new ${noun}`,
    lines.join('\n')
  );
}

/**
 * A tool's section when its check couldn't run
 * `tool` the tool
 * `runUrl` the run, whose log says why
 * Returns the section, one line since a single link has nothing to collapse
 */
function failedContent(tool: Tool, runUrl: string): string {
  return `❌ <b>${TOOL_LABELS[tool]}</b> - couldn't run, see [the run](${runUrl})`;
}

/**
 * The whole comment, from every tool's section
 * `sections` {tool: section}, with the running tool's already replaced
 * `signatures` the signatures to carry forward, or null to leave them out
 * `stateMarker` the FIXED or FAILED marker, or null while there are findings
 * `footer` what follows the sections
 * Returns the body, with how to mark a finding intentional before the footer while a
 * section whose tool has a way to lists findings
 */
function commentBody(
  sections: Map<Tool, Section>,
  signatures: Set<string> | null,
  hadFindings: boolean,
  stateMarker: string | null,
  footer: string
): string {
  const blocks: string[] = [];
  const exceptionNotes: string[] = [];
  for (const tool of TOOLS) {
    const section = sections.get(tool)!;
    const exceptionNote = TOOL_EXCEPTION_NOTES[tool];
    if (section.state === SectionState.FINDINGS && exceptionNote !== null) {
      exceptionNotes.push(exceptionNote);
    }
    const sha = section.sha === null ? '' : ` sha=${section.sha}`;
    const data = section.data === null ? '' : ` data=${markerJson(section.data)}`;
    blocks.push(
      `<!-- FINDINGS:${tool} state=${section.state}${sha}${data} -->\n${section.content}\n<!-- /FINDINGS:${tool} -->`
    );
  }
  if (exceptionNotes.length > 0) {
    // a rule between the findings and how to opt out of them, so they don't read as one
    // more tool's section. The blank lines around it keep it from turning the line above
    // into a heading
    blocks.push(
      '---',
      collapsed('<b>How to mark one intentional</b>', exceptionNotes.join('\n\n'))
    );
  }
  const marker = stateMarker === null ? '' : `\n${stateMarker}`;
  // a blank line between sections, so each one's status line renders as its own paragraph
  return `${header(signatures, hadFindings)}${marker}
## New API findings

${blocks.join('\n\n')}

${footer}`;
}

const FINDINGS_FOOTER = `Accurate? React 👍 or 👎, and reply with the wrong finding if 👎. ${CONTACT_LINE}`;
// replaces the findings once every section is clean, so the comment's reactions stay
const RESOLVED_FOOTER = `✅ No new API findings left, thanks!

Was the earlier version accurate? It's in the edit history. React 👍 or 👎.`;

/**
 * The ping lines for one tool's findings
 * `findings` the findings Junior hasn't been asked about
 * `blobUrl` the head commit's blob URL the line links point into
 * Returns the markdown, grouped by rule
 */
function pingLines(findings: Finding[], blobUrl: string): string {
  const sections: string[] = [];
  for (const [rule, ruleFindings] of groupByRule(findings)) {
    const {title, fix, docs_url} = ruleFindings[0]!;
    sections.push(`**${title}** · \`${rule}\`: ${fix} [Docs](${docs_url})`, '');
    for (const finding of ruleFindings) {
      if (finding.line === null) {
        sections.push(`- ${plainLocation(finding)}`);
        continue;
      }
      sections.push(
        `- [${finding.path}#L${finding.line}](${blobUrl}/${finding.path}#L${finding.line})${keyTag(finding)}`
      );
    }
    sections.push('');
  }
  if (findings.length > MAX_LISTED) {
    sections.push(`And ${findings.length - MAX_LISTED} more.`, '');
  }
  return sections.join('\n');
}

/**
 * The comment asking Junior to fix the new findings
 * `parts` each tool's ping lines
 * `signatures` the signatures the lines list
 * Returns the body, listing only the new findings so Junior doesn't redo the old ones. The list
 * is collapsed since the findings comment already shows it, and Junior still reads it
 */
function pingBody(parts: string[], signatures: Set<string>): string {
  const sorted = [...signatures].sort();
  // markdown isn't rendered inside <summary>, so it's bolded with <b>. The blank lines let the
  // list render as markdown inside <details>
  return `${PING_MARKER}
${PING_SIGNATURES_MARKER_PREFIX}${markerJson(sorted)}${MARKER_SUFFIX}
@sentry-junior please fix these new API findings.

<details>
<summary><b>What to fix</b></summary>

${parts.join('\n')}

</details>`;
}

/**
 * The signatures the PR's pings asked about
 * `comments` the PR's comments
 * Returns them. A ping from before the marker can't say, so it adds none and is never hidden
 */
function pingedSignatures(comments: IssueComment[]): Set<string> {
  const asked = new Set<string>();
  for (const comment of comments) {
    const body = comment.body ?? '';
    if (!body.includes(PING_MARKER)) {
      continue;
    }
    for (const signature of readSignatures(body, PING_SIGNATURES_MARKER_PREFIX) ?? []) {
      asked.add(signature);
    }
  }
  return asked;
}

/**
 * Hides the pings whose findings are all fixed, so the PR only shows asks that still matter
 * `args` the github client
 * `comments` the PR's comments, without the ping this run posted since its findings are open
 * `sections` every tool's section
 */
async function hideFixedPings(
  {github, core}: Pick<SyncArgs, 'github' | 'core'>,
  comments: IssueComment[],
  sections: Map<Tool, Section>
): Promise<void> {
  const open = new Set<string>();
  for (const section of sections.values()) {
    // a section that can't say what it found could still have a ping's finding
    if (section.data === null) {
      return;
    }
    for (const signature of section.data.askedSignatures) {
      open.add(signature);
    }
  }
  const fixed: string[] = [];
  for (const comment of comments) {
    const body = comment.body ?? '';
    const signatures = readSignatures(body, PING_SIGNATURES_MARKER_PREFIX);
    if (!body.includes(PING_MARKER) || signatures === null) {
      continue;
    }
    let anyOpen = false;
    for (const signature of signatures) {
      anyOpen ||= open.has(signature);
    }
    if (!anyOpen) {
      fixed.push(comment.node_id);
    }
  }
  if (fixed.length === 0) {
    return;
  }
  // github lists comments without whether they're hidden, so check before hiding again
  const {nodes} = await github.graphql<{
    nodes: Array<{id: string; isMinimized: boolean}>;
  }>(PING_STATES_QUERY, {ids: fixed});
  for (const node of nodes) {
    if (node.isMinimized) {
      continue;
    }
    await github.graphql(HIDE_PING_MUTATION, {id: node.id});
    core.info(`Hid the Junior ping ${node.id}, its findings are all fixed.`);
  }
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
  const head = pr.head.sha;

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
  // nothing to say, and the other tools write their own sections
  if (!existing && !checkFailed && findings.length === 0) {
    core.info('No new API findings.');
    return;
  }

  // a PR with no comment yet has handled nothing. One whose comment predates the marker
  // (open on the day this shipped) is null, so its findings get recorded without a ping
  const previous = existing
    ? readSignatures(existing.body ?? '', SIGNATURES_MARKER_PREFIX)
    : new Set<string>();
  const handled = new Set(previous ?? []);

  const blobUrl = `https://github.com/${owner}/${repo}/blob/${head}`;
  const filesUrl = `https://github.com/${owner}/${repo}/pull/${pr.number}/files`;
  const sections = existing
    ? readSections(existing.body ?? '')
    : new Map<Tool, Section>();
  if (checkFailed) {
    sections.set(tool, {
      state: SectionState.FAILED,
      sha: head,
      data: null,
      content: failedContent(tool, runUrl),
    });
  } else if (findings.length > 0) {
    const askedByPings = pingedSignatures(comments);
    const newSignatures = new Set<string>();
    const askedSignatures = new Set<string>();
    const fresh: Finding[] = [];
    for (const finding of findings) {
      if (askedByPings.has(finding.signature)) {
        askedSignatures.add(finding.signature);
      }
      if (previous === null) {
        handled.add(finding.signature);
      } else if (!handled.has(finding.signature)) {
        newSignatures.add(finding.signature);
        fresh.push(finding);
      }
    }
    // the same findings pingLines lists
    const pingSignatures = new Set<string>();
    for (const finding of fresh.slice(0, MAX_LISTED)) {
      pingSignatures.add(finding.signature);
    }
    sections.set(tool, {
      state: SectionState.FINDINGS,
      sha: head,
      data: {
        newSignatures: [...newSignatures].sort(),
        ping: fresh.length > 0 ? pingLines(fresh, blobUrl) : '',
        pingSignatures: [...pingSignatures].sort(),
        askedSignatures: [...askedSignatures].sort(),
      },
      content: findingsContent(tool, findings, {blobUrl, filesUrl}, runUrl),
    });
  } else {
    sections.set(tool, cleanSection(tool, head));
  }

  // a section no run wrote for this comment may belong to a tool that finished before it
  // existed, so only those need the lookup
  const unwritten: Tool[] = [];
  for (const other of TOOLS) {
    const section = sections.get(other);
    if (section === undefined || section.sha === null) {
      unwritten.push(other);
    } else if (section.sha !== head) {
      sections.set(other, runningSection(other, section.sha, head));
    }
  }
  if (unwritten.length > 0) {
    const done = await toolsDone({github, context}, head);
    for (const other of unwritten) {
      sections.set(
        other,
        done.has(other) ? cleanSection(other, head) : runningSection(other, null, head)
      );
    }
  }

  let anyFindings = false;
  let anyFailed = false;
  let anyRunning = false;
  for (const section of sections.values()) {
    anyFindings ||= section.state === SectionState.FINDINGS;
    anyFailed ||= section.state === SectionState.FAILED;
    anyRunning ||= section.state === SectionState.RUNNING;
  }

  // Junior is asked once, after every section reports, so one ping covers every tool
  const pingParts: string[] = [];
  const pinged = new Set<string>();
  const listed = new Set<string>();
  if (!anyRunning) {
    for (const [sectionTool, section] of sections) {
      if (section.data === null) {
        continue;
      }
      for (const signature of section.data.newSignatures) {
        pinged.add(signature);
      }
      for (const signature of section.data.pingSignatures) {
        listed.add(signature);
      }
      if (section.data.ping !== '') {
        pingParts.push(section.data.ping);
      }
      sections.set(sectionTool, {
        ...section,
        data: {...section.data, newSignatures: [], ping: '', pingSignatures: []},
      });
    }
    for (const signature of pinged) {
      handled.add(signature);
    }
  }
  // a pre-marker comment stays unmarked until a run actually has findings to record
  const carried = previous === null && handled.size === 0 ? null : handled;

  // handled covers a comment written before HAD_FINDINGS_MARKER existed
  const hadFindings =
    anyFindings ||
    handled.size > 0 ||
    (existing?.body?.includes(HAD_FINDINGS_MARKER) ?? false);

  let body: string;
  if (anyFindings) {
    // a failed section still shows next to the findings, inside its own section
    body = commentBody(sections, carried, hadFindings, null, FINDINGS_FOOTER);
  } else if (anyFailed) {
    body = commentBody(
      sections,
      carried,
      hadFindings,
      NEW_API_FINDINGS_FAILED_MARKER,
      CONTACT_LINE
    );
  } else if (anyRunning) {
    // not resolved until every section reports, so it can't flip back to findings
    body = commentBody(sections, carried, hadFindings, null, CONTACT_LINE);
  } else if (hadFindings) {
    body = commentBody(
      sections,
      carried,
      hadFindings,
      NEW_API_FINDINGS_FIXED_MARKER,
      RESOLVED_FOOTER
    );
  } else {
    // a PR that never had findings only has a comment because a run couldn't check it, so
    // there's nothing left to say. A later run that can't check posts a new one. A run with no
    // comment and nothing to say returned at the top, so there is one here
    await github.rest.issues.deleteComment({owner, repo, comment_id: existing!.id});
    core.info(
      `Removed the new API findings comment on #${pr.number}, it never had findings.`
    );
    return;
  }

  // a rerun on the same commit would otherwise re-edit the comment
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

  await pingJunior({github, context, core}, comments, pingParts, listed, pingsEnabled);
  await hideFixedPings({github, core}, comments, sections);
}

/**
 * Asks Junior to fix the findings it hasn't been asked about
 * `args` the github client and PR
 * `comments` the PR's comments, to count earlier pings
 * `parts` each tool's ping lines, empty when nothing is new
 * `signatures` the signatures the lines list
 * `pingsEnabled` whether pings are on
 */
async function pingJunior(
  {github, context, core}: Pick<SyncArgs, 'github' | 'context' | 'core'>,
  comments: IssueComment[],
  parts: string[],
  signatures: Set<string>,
  pingsEnabled: boolean
): Promise<void> {
  const {owner, repo} = context.repo;
  const pr = context.payload.pull_request;
  if (parts.length === 0) {
    return;
  }
  if (!pingsEnabled) {
    core.info('Junior pings are off.');
    return;
  }
  if (pr.head.ref.startsWith(JUNIOR_FIX_BRANCH_PREFIX)) {
    core.info(`#${pr.number} is a Junior fix PR, so it doesn't ping Junior.`);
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
    body: pingBody(parts, signatures),
  });
  core.info(`Asked Junior to fix the findings on #${pr.number}.`);
}
