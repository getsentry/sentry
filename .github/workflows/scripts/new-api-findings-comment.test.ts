import assert from 'node:assert/strict';
import {mkdtempSync, writeFileSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {describe, it} from 'node:test';

import {
  type DeletedLineMatch,
  type Finding,
  syncNewApiFindingsComment,
  Tool,
} from './new-api-findings-comment.ts';

interface CommentCall {
  body?: string;
  comment_id?: number;
  issue_number?: number;
}

interface SignatureParts {
  rule: string;
  path: string;
  scope: string;
  key: string | null;
}

// the shape check_new writes, so a fixture matches a signature from python. The array
// keeps python's [rule, path, scope, key] order
function signature({rule, path, scope, key}: SignatureParts) {
  return JSON.stringify([rule, path, scope, key]);
}

const FINDING: Finding = {
  signature: signature({
    rule: 'S026',
    path: 'src/sentry/api/endpoints/example.py',
    scope: 'ExampleEndpoint.get',
    key: 'query:id',
  }),
  path: 'src/sentry/api/endpoints/example.py',
  line: 12,
  deleted: null,
  scope: 'ExampleEndpoint.get',
  key: 'query:id',
  rule: 'S026',
  title: 'Params read straight off the request',
  fix: 'Read them through a serializer.',
  docs_url: 'https://develop.sentry.dev/backend/api/public/',
  publish_status: 'public',
};

// a different read in the same file, so a different signature
const OTHER_FINDING: Finding = {
  ...FINDING,
  signature: signature({
    rule: 'S026',
    path: 'src/sentry/api/endpoints/example.py',
    scope: 'ExampleEndpoint.get',
    key: 'query:cursor',
  }),
  line: 20,
  key: 'query:cursor',
};

// a finding from a tool without source lines, i.e a field the schema diff saw removed
const SPEC_FINDING: Finding = {
  ...FINDING,
  signature: signature({
    rule: 'S039',
    path: 'tests/apidocs/openapi-derefed.json',
    scope: 'GET /organizations/{organization_id_or_slug}/',
    key: '200:role',
  }),
  path: 'tests/apidocs/openapi-derefed.json',
  line: null,
  scope: 'GET /organizations/{organization_id_or_slug}/',
  key: '200:role',
  rule: 'S039',
  title: 'Response field removed without a deprecation',
};

// a response check finding, on an experimental endpoint since those can get one too
const RESPONSE_FINDING: Finding = {
  ...FINDING,
  signature: signature({
    rule: 'S036',
    path: 'src/sentry/api/endpoints/example.py',
    scope: 'ExampleEndpoint.get',
    key: 'status:402',
  }),
  key: 'status:402',
  rule: 'S036',
  title: "Response status that isn't in the schema",
  publish_status: 'experimental',
};

// a decision-lint finding, on a file rather than an endpoint, so it has no publish status
const DECISION_LINT_PATH = 'src/sentry/api/serializers/models/team.py';
const DECISION_LINT_FINDING: Finding = {
  ...FINDING,
  signature: signature({
    rule: 'S045',
    path: DECISION_LINT_PATH,
    scope: DECISION_LINT_PATH,
    key: null,
  }),
  path: DECISION_LINT_PATH,
  line: 42,
  scope: DECISION_LINT_PATH,
  key: null,
  rule: 'S045',
  title: 'Numeric ID returned as an integer',
  fix: 'Return it as a string.',
  publish_status: null,
};

const ORG_SCOPE = 'GET /organizations/{organization_id_or_slug}/';
const TEAMS_SCOPE = 'GET /organizations/{organization_id_or_slug}/teams/';
const PROJECT_SCOPE = 'GET /projects/{organization_id_or_slug}/{project_id_or_slug}/';
const TEAM_PY = {path: 'src/sentry/api/serializers/models/team.py', line: 42};
// the sha256 of the path, which github anchors the file at in Files changed
const TEAM_PY_URL =
  '(https://github.com/getsentry/sentry/pull/42/files#diff-eaced335fe12ab854ca7edf97e0c12264deb395f5b81a859f49f765a666e5019L42)';

// a field the schema diff saw removed from one endpoint's response
function specFinding(scope: string, key: string, deleted: DeletedLineMatch | null) {
  return {
    ...SPEC_FINDING,
    signature: signature({
      rule: 'S039',
      path: 'tests/apidocs/openapi-derefed.json',
      scope,
      key,
    }),
    scope,
    key,
    deleted,
  };
}

// how many times `part` shows up in `text`
function count(text: string, part: string): number {
  let found = 0;
  let at = text.indexOf(part);
  while (at !== -1) {
    found++;
    at = text.indexOf(part, at + part.length);
  }
  return found;
}

const marked = {id: 99, body: '<!-- NEW_API_FINDINGS -->\nold'};
const FIXED_MARKER = '<!-- NEW_API_FINDINGS_FIXED -->';
const HAD_FINDINGS_MARKER = '<!-- NEW_API_FINDINGS_HAD_FINDINGS -->';
const PING_MARKER = '<!-- NEW_API_FINDINGS_PING -->';

// the state each tool's section marker records, so tests don't depend on the wording
function sectionStates(body: string): Record<string, string> {
  const states: Record<string, string> = {};
  for (const match of body.matchAll(/<!-- FINDINGS:([a-z0-9-]+) state=([a-z]+)/g)) {
    states[match[1]!] = match[2]!;
  }
  return states;
}

const ALL_CLEAN = {
  [Tool.FLAKE8]: 'clean',
  [Tool.SCHEMA_DIFF]: 'clean',
  [Tool.OPENAPI_RESPONSE]: 'clean',
  [Tool.DECISION_LINT]: 'clean',
};

function writeFindings(findings: unknown): string {
  const findingsPath = join(mkdtempSync(join(tmpdir(), 'api-findings-')), 'out.json');
  writeFileSync(findingsPath, JSON.stringify(findings));
  return findingsPath;
}

interface FakeComment {
  body: string;
  id: number;
  node_id?: string;
}

interface RunOptions {
  checkFailed?: boolean;
  comments?: FakeComment[];
  // the pings already hidden, by node id
  hidden?: string[];
  pingsEnabled?: boolean;
  sha?: string;
  tool?: Tool;
  // the tools whose comment job already finished on the head commit
  toolsDone?: Tool[];
}

// fakes the github-script client and records the comment calls the script makes
async function run(
  findingsPath: string,
  {
    comments = [],
    checkFailed = false,
    hidden = [],
    pingsEnabled = false,
    sha = 'deadbeef',
    tool = Tool.FLAKE8,
    toolsDone = Object.values(Tool),
  }: RunOptions = {}
) {
  const calls = {
    create: [] as CommentCall[],
    update: [] as CommentCall[],
    hide: [] as string[],
    delete: [] as number[],
  };
  // named the way github names a called workflow's job, after the calling job
  const checkRuns: Array<{name: string; conclusion: string}> = [];
  for (const done of toolsDone) {
    checkRuns.push({
      name: `api-findings-comment / Comment ${done} API findings (report-only)`,
      conclusion: 'success',
    });
  }
  const github = {
    rest: {
      issues: {
        listComments: 'listComments',
        createComment: async (params: CommentCall) => {
          calls.create.push(params);
        },
        updateComment: async (params: CommentCall) => {
          calls.update.push(params);
        },
        deleteComment: async ({comment_id}: {comment_id: number}) => {
          calls.delete.push(comment_id);
        },
      },
      checks: {listForRef: 'listForRef'},
    },
    paginate: async (route: string) => (route === 'listForRef' ? checkRuns : comments),
    graphql: async (query: string, variables: {id?: string; ids?: string[]}) => {
      if (query.includes('minimizeComment')) {
        calls.hide.push(variables.id!);
        return {};
      }
      const nodes: Array<{id: string; isMinimized: boolean}> = [];
      for (const id of variables.ids!) {
        nodes.push({id, isMinimized: hidden.includes(id)});
      }
      return {nodes};
    },
  };
  const context = {
    repo: {owner: 'getsentry', repo: 'sentry'},
    serverUrl: 'https://github.com',
    runId: 7,
    payload: {pull_request: {number: 42, head: {sha}}},
  };
  const core = {info: () => {}};

  await syncNewApiFindingsComment({
    github,
    context,
    core,
    tool,
    findingsPath,
    checkFailed,
    pingsEnabled,
  } as any);
  return calls;
}

// the comment the script leaves after one run on top of `existing`
async function afterRun(
  findingsPath: string,
  existing: FakeComment,
  options: RunOptions = {}
) {
  const calls = await run(findingsPath, {...options, comments: [existing]});
  return {id: existing.id, body: calls.update[0]!.body!};
}

// the comment the first push with `findings` posts, with pings on
async function firstPost(findings: unknown[]) {
  const calls = await run(writeFindings(findings), {pingsEnabled: true});
  return {id: 99, body: calls.create[0]!.body!};
}

// the ping comments a push makes on top of `comments`, with pings on
async function pings(findings: unknown[], comments: FakeComment[], checkFailed = false) {
  const calls = await run(writeFindings(findings), {
    comments,
    checkFailed,
    pingsEnabled: true,
  });
  const found: CommentCall[] = [];
  for (const call of calls.create) {
    if (call.body!.includes(PING_MARKER)) {
      found.push(call);
    }
  }
  return found;
}

describe('syncNewApiFindingsComment', () => {
  it('creates a comment linking each new finding', async () => {
    const calls = await run(writeFindings([FINDING]));

    assert.equal(calls.create.length, 1);
    assert.equal(calls.create[0]!.issue_number, 42);
    assert.ok(
      calls.create[0]!.body!.includes(
        '(https://github.com/getsentry/sentry/blob/deadbeef/src/sentry/api/endpoints/example.py#L12)'
      )
    );
  });

  it('tags the lines of endpoints that are not public', async () => {
    const calls = await run(
      writeFindings([
        FINDING,
        {...FINDING, line: 15, publish_status: 'public_experimental'},
      ])
    );

    assert.ok(
      calls.create[0]!.body!.includes('#L15) · `query:id` (public experimental)')
    );
  });

  it('explains why private endpoints count only when there is one', async () => {
    const whyLink = 'https://develop.sentry.dev/backend/api/design/#apis-are-public';
    const publicOnly = await run(writeFindings([FINDING]));
    const withPrivate = await run(
      writeFindings([FINDING, {...FINDING, line: 15, publish_status: 'private'}])
    );

    assert.ok(!publicOnly.create[0]!.body!.includes(whyLink));
    assert.ok(withPrivate.create[0]!.body!.includes(whyLink));
  });

  it("lists each finding's line and its rule's docs", async () => {
    const calls = await run(
      writeFindings([
        FINDING,
        {...FINDING, line: 15},
        {
          ...FINDING,
          rule: 'S028',
          title: 'The whole query string or body passed into a call',
          line: 20,
        },
      ])
    );

    const body = calls.create[0]!.body!;
    assert.equal(sectionStates(body)[Tool.FLAKE8], 'findings');
    assert.ok(body.includes('example.py#L12)'));
    assert.ok(body.includes('example.py#L15)'));
    assert.ok(body.includes('example.py#L20)'));
    assert.ok(body.includes('(https://develop.sentry.dev/backend/api/public/)'));
  });

  it('lists a finding without a line as plain text', async () => {
    const calls = await run(writeFindings([SPEC_FINDING]), {tool: Tool.SCHEMA_DIFF});

    const body = calls.create[0]!.body!;
    assert.ok(body.includes('`GET /organizations/{organization_id_or_slug}/`'));
    assert.ok(body.includes('`200:role`'));
    assert.equal(
      body.includes('/blob/deadbeef/tests/apidocs/openapi-derefed.json'),
      false
    );
  });

  it('links a field removed from several responses once', async () => {
    const role = {...TEAM_PY, field: 'role'};
    const findings = [
      specFinding(ORG_SCOPE, '200:role', role),
      specFinding(TEAMS_SCOPE, '200:items/role', role),
    ];

    const body = (await run(writeFindings(findings), {tool: Tool.SCHEMA_DIFF})).create[0]!
      .body!;

    assert.equal(count(body, TEAM_PY_URL), 1);
    assert.ok(body.includes(`\`${ORG_SCOPE}\``));
    assert.ok(body.includes(`\`${TEAMS_SCOPE}\``));
    assert.ok(body.includes(JSON.stringify(findings[0]!.signature)));
    assert.ok(body.includes(JSON.stringify(findings[1]!.signature)));
  });

  it('links each field one deleted line names', async () => {
    const role = {...TEAM_PY, field: 'role'};
    const teamRole = {...TEAM_PY, field: 'teamRole'};
    const findings = [
      specFinding(ORG_SCOPE, '200:role', role),
      specFinding(TEAMS_SCOPE, '200:items/role', role),
      specFinding(ORG_SCOPE, '200:teamRole', teamRole),
      specFinding(TEAMS_SCOPE, '200:items/teamRole', teamRole),
    ];

    const body = (await run(writeFindings(findings), {tool: Tool.SCHEMA_DIFF})).create[0]!
      .body!;

    assert.equal(count(body, TEAM_PY_URL), 2);
  });

  it('links the field of a single response in its row', async () => {
    const findings = [specFinding(ORG_SCOPE, '200:role', {...TEAM_PY, field: 'role'})];

    const body = (await run(writeFindings(findings), {tool: Tool.SCHEMA_DIFF})).create[0]!
      .body!;

    assert.ok(body.includes(`[\`200:role\`]${TEAM_PY_URL}`));
  });

  it('lists the unlinked fields next to a linked one', async () => {
    const role = {...TEAM_PY, field: 'role'};
    const findings = [
      specFinding(ORG_SCOPE, '200:role', role),
      specFinding(TEAMS_SCOPE, '200:items/role', role),
      specFinding(PROJECT_SCOPE, '200:slug', null),
    ];

    const body = (await run(writeFindings(findings), {tool: Tool.SCHEMA_DIFF})).create[0]!
      .body!;

    assert.equal(count(body, TEAM_PY_URL), 1);
    assert.ok(body.includes(`\`${PROJECT_SCOPE}\``));
    assert.ok(body.includes('`200:slug`'));
  });

  it('lists a finding without a key by its endpoint', async () => {
    const noKey = {
      ...SPEC_FINDING,
      signature: signature({
        rule: 'S039',
        path: 'tests/apidocs/openapi-derefed.json',
        scope: 'GET /organizations/{organization_id_or_slug}/',
        key: null,
      }),
      key: null,
    };

    const calls = await run(writeFindings([noKey]), {tool: Tool.SCHEMA_DIFF});

    const body = calls.create[0]!.body!;
    assert.equal(sectionStates(body)[Tool.SCHEMA_DIFF], 'findings');
    assert.ok(body.includes('`GET /organizations/{organization_id_or_slug}/`'));
  });

  it('keeps linking the findings of a rule that also has one without a line', async () => {
    const calls = await run(writeFindings([FINDING, {...SPEC_FINDING, rule: 'S026'}]));

    const body = calls.create[0]!.body!;
    assert.ok(body.includes('example.py#L12)'));
    assert.ok(
      body.includes('`GET /organizations/{organization_id_or_slug}/` · `200:role`')
    );
  });

  it('updates the existing comment', async () => {
    const calls = await run(writeFindings([FINDING]), {comments: [marked]});

    assert.equal(calls.update.length, 1);
    assert.equal(calls.update[0]!.comment_id, 99);
    assert.deepEqual(calls.create, []);
  });

  it('marks the comment fixed once there are no new findings', async () => {
    const withFindings = await firstPost([FINDING]);

    const calls = await run(writeFindings([]), {comments: [withFindings]});

    assert.equal(calls.update[0]!.comment_id, 99);
    assert.ok(calls.update[0]!.body!.includes(FIXED_MARKER));
  });

  it('marks the comment fixed when the check wrote no file', async () => {
    const withFindings = await firstPost([FINDING]);

    const calls = await run(join(tmpdir(), 'missing-api-findings.json'), {
      comments: [withFindings],
    });

    assert.equal(calls.update[0]!.comment_id, 99);
    assert.ok(calls.update[0]!.body!.includes(FIXED_MARKER));
  });

  it('removes the comment when a clean run follows a failed one', async () => {
    const failed = await run(writeFindings([]), {checkFailed: true});
    const failedComment = {id: 99, body: failed.create[0]!.body!};

    const calls = await run(writeFindings([]), {comments: [failedComment]});

    assert.deepEqual(calls, {create: [], update: [], hide: [], delete: [99]});
  });

  it('removes the comment after a failed run, a push and a clean run', async () => {
    const failed = await run(writeFindings([]), {checkFailed: true});
    const failedComment = {id: 99, body: failed.create[0]!.body!};
    // the push's first tool to report rewrites the comment as running, without the failed marker
    const running = await afterRun(writeFindings([]), failedComment, {
      sha: 'cafef00d',
      toolsDone: [],
    });

    const schemaDiffClean = await afterRun(writeFindings([]), running, {
      sha: 'cafef00d',
      tool: Tool.SCHEMA_DIFF,
    });

    const responseClean = await afterRun(writeFindings([]), schemaDiffClean, {
      sha: 'cafef00d',
      tool: Tool.OPENAPI_RESPONSE,
    });

    const calls = await run(writeFindings([]), {
      comments: [responseClean],
      sha: 'cafef00d',
      tool: Tool.DECISION_LINT,
    });

    assert.deepEqual(calls, {create: [], update: [], hide: [], delete: [99]});
  });

  it('marks the comment fixed when a push dropped findings shown while a tool ran', async () => {
    // flake8 reports findings while schema-diff is still running, so they aren't handled yet
    const created = await run(writeFindings([FINDING]), {toolsDone: []});
    const withFindings = {id: 99, body: created.create[0]!.body!};
    // a push before schema-diff reports, whose first run rewrites flake8's section clean
    const running = await afterRun(writeFindings([]), withFindings, {
      sha: 'cafef00d',
      toolsDone: [],
    });

    const calls = await run(writeFindings([]), {
      comments: [running],
      sha: 'cafef00d',
      tool: Tool.SCHEMA_DIFF,
    });

    assert.deepEqual(sectionStates(calls.update[0]!.body!), ALL_CLEAN);
    assert.ok(calls.update[0]!.body!.includes(FIXED_MARKER));
  });

  it('marks a comment from before the had-findings marker fixed by its signatures', async () => {
    const posted = await firstPost([FINDING]);
    const beforeTheMarker = {
      id: 99,
      body: posted.body.replace(`\n${HAD_FINDINGS_MARKER}`, ''),
    };

    const calls = await run(writeFindings([]), {comments: [beforeTheMarker]});

    assert.ok(calls.update[0]!.body!.includes(FIXED_MARKER));
  });

  it('marks the comment fixed when its findings were recorded with pings off', async () => {
    const created = await run(writeFindings([FINDING]), {pingsEnabled: false});
    const withFindings = {id: 99, body: created.create[0]!.body!};

    const calls = await run(writeFindings([]), {
      comments: [withFindings],
      pingsEnabled: false,
    });

    assert.ok(calls.update[0]!.body!.includes(FIXED_MARKER));
  });

  it("doesn't edit a comment that's already resolved", async () => {
    const resolved = await afterRun(writeFindings([]), await firstPost([FINDING]));

    const calls = await run(writeFindings([]), {comments: [resolved]});

    assert.deepEqual(calls, {create: [], update: [], hide: [], delete: []});
  });

  it('posts a new comment when a later run fails after the comment was removed', async () => {
    const calls = await run(writeFindings([]), {checkFailed: true, sha: 'cafef00d'});

    assert.equal(calls.create.length, 1);
    assert.equal(sectionStates(calls.create[0]!.body!)[Tool.FLAKE8], 'failed');
  });

  it('brings the findings back after a resolved comment', async () => {
    const resolved = await afterRun(writeFindings([]), await firstPost([FINDING]));

    const calls = await run(writeFindings([FINDING]), {comments: [resolved]});

    assert.equal(calls.update[0]!.comment_id, 99);
    assert.equal(sectionStates(calls.update[0]!.body!)[Tool.FLAKE8], 'findings');
  });

  it('does nothing when there are no findings and no comment', async () => {
    const calls = await run(writeFindings([]));

    assert.deepEqual(calls, {create: [], update: [], hide: [], delete: []});
  });

  it('asks Junior to fix the first findings', async () => {
    const calls = await run(writeFindings([FINDING]), {pingsEnabled: true});

    assert.equal(calls.create.length, 2);
    assert.equal(calls.create[0]!.body!.includes('@sentry-junior'), false);
    assert.ok(calls.create[1]!.body!.startsWith(PING_MARKER));
    assert.ok(calls.create[1]!.body!.includes('@sentry-junior'));
    assert.ok(
      calls.create[1]!.body!.includes(
        '- [src/sentry/api/endpoints/example.py#L12](https://github.com/getsentry/sentry/blob/deadbeef/src/sentry/api/endpoints/example.py#L12)'
      )
    );
  });

  it('pings a finding without a line as plain text', async () => {
    const calls = await run(writeFindings([SPEC_FINDING]), {pingsEnabled: true});

    const ping = calls.create[1]!.body!;
    assert.ok(
      ping.includes('- `GET /organizations/{organization_id_or_slug}/` · `200:role`')
    );
    assert.equal(
      ping.includes('/blob/deadbeef/tests/apidocs/openapi-derefed.json'),
      false
    );
  });

  it("doesn't ping when a push only moves a finding's line", async () => {
    const sticky = await firstPost([FINDING]);

    const found = await pings([{...FINDING, line: 30}], [sticky]);

    assert.deepEqual(found, []);
  });

  it('pings only the findings with a new signature', async () => {
    const sticky = await firstPost([FINDING]);

    const found = await pings([FINDING, OTHER_FINDING], [sticky]);

    assert.equal(found.length, 1);
    assert.ok(found[0]!.body!.includes('example.py#L20'));
    assert.equal(found[0]!.body!.includes('example.py#L12'), false);
  });

  it("doesn't re-ping after a failed run", async () => {
    const sticky = await firstPost([FINDING]);
    const failed = await afterRun(writeFindings([]), sticky, {checkFailed: true});

    const found = await pings([FINDING], [failed]);

    assert.deepEqual(found, []);
  });

  // the dev already saw the fix once, and the findings comment still lists it
  it("doesn't re-ping a resolved finding that comes back", async () => {
    const sticky = await firstPost([FINDING]);
    const resolved = await afterRun(writeFindings([]), sticky);

    const found = await pings([FINDING], [resolved]);

    assert.deepEqual(found, []);
  });

  it('stops pinging after 3 pings', async () => {
    const sticky = await firstPost([FINDING]);
    const earlier = {id: 100, body: `${PING_MARKER}\nearlier`};

    const found = await pings(
      [FINDING, OTHER_FINDING],
      [sticky, earlier, earlier, earlier]
    );

    assert.deepEqual(found, []);
  });

  it('records the findings of a comment from before the marker without pinging', async () => {
    const found = await pings([FINDING], [marked]);
    const recorded = await afterRun(writeFindings([FINDING]), marked);

    assert.deepEqual(found, []);
    assert.deepEqual(await pings([FINDING], [recorded]), []);
  });

  it("treats a marker that isn't a list of signatures like a missing one", async () => {
    const notAList = {
      id: 99,
      body: '<!-- NEW_API_FINDINGS -->\n<!-- NEW_API_FINDINGS_SIGNATURES: "abc" -->\nold',
    };

    const found = await pings([FINDING], [notAList]);

    assert.deepEqual(found, []);
  });

  it('records the findings without pinging while pings are off', async () => {
    const calls = await run(writeFindings([FINDING]));
    const sticky = {id: 99, body: calls.create[0]!.body!};

    const found = await pings([FINDING], [sticky]);

    assert.equal(calls.create.length, 1);
    assert.deepEqual(found, []);
  });

  it("keeps the other tool's findings when one tool rewrites its section", async () => {
    const schemaDiff = await run(writeFindings([SPEC_FINDING]), {tool: Tool.SCHEMA_DIFF});
    const sticky = {id: 99, body: schemaDiff.create[0]!.body!};

    const calls = await run(writeFindings([FINDING]), {comments: [sticky]});

    const body = calls.update[0]!.body!;
    assert.ok(body.includes('example.py#L12)'));
    assert.ok(body.includes('`200:role`'));
  });

  it('resolves the comment only once every section is clean', async () => {
    const schemaDiff = await run(writeFindings([SPEC_FINDING]), {tool: Tool.SCHEMA_DIFF});
    const sticky = {id: 99, body: schemaDiff.create[0]!.body!};

    // flake8 had nothing to begin with, so its clean run leaves the schema diff's findings up
    const flake8Clean = await run(writeFindings([]), {comments: [sticky]});
    const schemaDiffClean = await run(writeFindings([]), {
      comments: [sticky],
      tool: Tool.SCHEMA_DIFF,
    });

    assert.deepEqual(flake8Clean, {create: [], update: [], hide: [], delete: []});
    assert.deepEqual(sectionStates(schemaDiffClean.update[0]!.body!), ALL_CLEAN);
  });

  it('shows the findings next to a section whose check failed', async () => {
    const flake8 = await run(writeFindings([FINDING]));
    const sticky = {id: 99, body: flake8.create[0]!.body!};

    const calls = await run(writeFindings([]), {
      comments: [sticky],
      checkFailed: true,
      tool: Tool.SCHEMA_DIFF,
    });

    const body = calls.update[0]!.body!;
    assert.ok(body.includes('example.py#L12)'));
    assert.equal(sectionStates(body)[Tool.SCHEMA_DIFF], 'failed');
    assert.equal(body.includes('<!-- NEW_API_FINDINGS_FAILED -->'), false);
  });

  it("keeps a comment from before sections once it's rewritten in them", async () => {
    const migrated = await afterRun(writeFindings([FINDING]), marked);

    const calls = await run(writeFindings([SPEC_FINDING]), {
      comments: [migrated],
      tool: Tool.SCHEMA_DIFF,
    });

    const body = calls.update[0]!.body!;
    assert.ok(body.includes('example.py#L12)'));
    assert.ok(body.includes('`200:role`'));
  });

  it('updates the oldest comment when two tools posted one each', async () => {
    const older = {id: 98, body: marked.body};
    const newer = {id: 99, body: marked.body};

    const calls = await run(writeFindings([FINDING]), {comments: [older, newer]});

    assert.equal(calls.update.length, 1);
    assert.equal(calls.update[0]!.comment_id, 98);
  });

  it("shows a tool that hasn't reported on the head commit as running", async () => {
    const calls = await run(writeFindings([FINDING]), {toolsDone: []});

    assert.equal(sectionStates(calls.create[0]!.body!)[Tool.SCHEMA_DIFF], 'running');
  });

  it("starts a tool's opt-out note with its section's name", async () => {
    const calls = await run(writeFindings([FINDING]));

    assert.ok(
      calls.create[0]!.body!.includes('**Undeclared inputs**: Add `# api-exception:')
    );
  });

  it("starts the response check's opt-out note with its section's name", async () => {
    const calls = await run(writeFindings([RESPONSE_FINDING]), {
      tool: Tool.OPENAPI_RESPONSE,
    });

    assert.ok(
      calls.create[0]!.body!.includes(
        '**Undocumented responses**: Run the test with `SENTRY_OPENAPI_RESPONSE_CHECK=report`'
      )
    );
  });

  it('lists the undocumented status of a response finding', async () => {
    const calls = await run(writeFindings([RESPONSE_FINDING]), {
      tool: Tool.OPENAPI_RESPONSE,
    });
    const body = calls.create[0]!.body!;

    assert.equal(sectionStates(body)[Tool.OPENAPI_RESPONSE], 'findings');
    assert.ok(body.includes('#L12) · `status:402` (experimental)'));
  });

  it('lists a decision-lint finding on its line, with no tag for its unknown endpoint', async () => {
    const calls = await run(writeFindings([DECISION_LINT_FINDING]), {
      tool: Tool.DECISION_LINT,
    });
    const body = calls.create[0]!.body!;

    assert.equal(sectionStates(body)[Tool.DECISION_LINT], 'findings');
    assert.ok(body.includes('<b>AI Model Decision Lint API Rules</b>'));
    assert.ok(body.includes(`team.py#L42](https://github.com/`));
    assert.ok(body.includes('#L42) | Return it as a string.'));
  });

  it('lists a decision-lint finding without a line on its file', async () => {
    const calls = await run(writeFindings([{...DECISION_LINT_FINDING, line: null}]), {
      tool: Tool.DECISION_LINT,
    });

    assert.ok(
      calls.create[0]!.body!.includes(
        `| \`${DECISION_LINT_PATH}\` | Return it as a string.`
      )
    );
  });

  it('shows a tool that found nothing before the comment existed as clean', async () => {
    const calls = await run(writeFindings([FINDING]), {toolsDone: [Tool.SCHEMA_DIFF]});

    assert.equal(sectionStates(calls.create[0]!.body!)[Tool.SCHEMA_DIFF], 'clean');
  });

  it('resolves only once every tool reports on the new commit', async () => {
    const flake8 = await run(writeFindings([FINDING]));
    const sticky = {id: 99, body: flake8.create[0]!.body!};

    const flake8Fixed = await afterRun(writeFindings([]), sticky, {sha: 'cafef00d'});
    const schemaDiffClean = await run(writeFindings([]), {
      comments: [flake8Fixed],
      sha: 'cafef00d',
      tool: Tool.SCHEMA_DIFF,
    });
    const schemaDiffBody = schemaDiffClean.update[0]!.body!;
    const responseClean = await run(writeFindings([]), {
      comments: [{id: 99, body: schemaDiffBody}],
      sha: 'cafef00d',
      tool: Tool.OPENAPI_RESPONSE,
    });
    const responseBody = responseClean.update[0]!.body!;
    const decisionLintClean = await run(writeFindings([]), {
      comments: [{id: 99, body: responseBody}],
      sha: 'cafef00d',
      tool: Tool.DECISION_LINT,
    });

    assert.equal(sectionStates(flake8Fixed.body)[Tool.SCHEMA_DIFF], 'running');
    assert.equal(flake8Fixed.body.includes(FIXED_MARKER), false);
    assert.equal(sectionStates(schemaDiffBody)[Tool.OPENAPI_RESPONSE], 'running');
    assert.equal(schemaDiffBody.includes(FIXED_MARKER), false);
    assert.equal(sectionStates(responseBody)[Tool.DECISION_LINT], 'running');
    assert.equal(responseBody.includes(FIXED_MARKER), false);
    assert.ok(decisionLintClean.update[0]!.body!.includes(FIXED_MARKER));
  });

  it("pings Junior once with every tool's new findings after the last one reports", async () => {
    const flake8 = await run(writeFindings([FINDING]), {
      pingsEnabled: true,
      toolsDone: [],
    });
    const sticky = {id: 99, body: flake8.create[0]!.body!};

    const schemaDiff = await run(writeFindings([SPEC_FINDING]), {
      comments: [sticky],
      pingsEnabled: true,
      tool: Tool.SCHEMA_DIFF,
    });

    assert.equal(flake8.create.length, 1);
    assert.equal(schemaDiff.create.length, 1);
    assert.ok(schemaDiff.create[0]!.body!.startsWith(PING_MARKER));
    assert.ok(schemaDiff.create[0]!.body!.includes('example.py#L12'));
    assert.ok(schemaDiff.create[0]!.body!.includes('`200:role`'));
  });

  it('hides a ping once all its findings are fixed', async () => {
    const flake8 = await run(writeFindings([FINDING]), {pingsEnabled: true});
    const sticky = {id: 99, body: flake8.create[0]!.body!};
    const ping = {id: 100, node_id: 'ping-node', body: flake8.create[1]!.body!};

    const calls = await run(writeFindings([]), {comments: [sticky, ping]});

    assert.deepEqual(calls.hide, ['ping-node']);
  });

  it('keeps a ping up while one of its findings is still open', async () => {
    const flake8 = await run(writeFindings([FINDING, OTHER_FINDING]), {
      pingsEnabled: true,
    });
    const sticky = {id: 99, body: flake8.create[0]!.body!};
    const ping = {id: 100, node_id: 'ping-node', body: flake8.create[1]!.body!};

    const calls = await run(writeFindings([OTHER_FINDING]), {comments: [sticky, ping]});

    assert.deepEqual(calls.hide, []);
  });

  it("doesn't hide a ping again", async () => {
    const flake8 = await run(writeFindings([FINDING]), {pingsEnabled: true});
    const sticky = {id: 99, body: flake8.create[0]!.body!};
    const ping = {id: 100, node_id: 'ping-node', body: flake8.create[1]!.body!};

    const calls = await run(writeFindings([]), {
      comments: [sticky, ping],
      hidden: ['ping-node'],
    });

    assert.deepEqual(calls.hide, []);
  });

  it("keeps a ping up while a tool hasn't reported", async () => {
    const flake8 = await run(writeFindings([FINDING]), {pingsEnabled: true});
    const sticky = {id: 99, body: flake8.create[0]!.body!};
    const ping = {id: 100, node_id: 'ping-node', body: flake8.create[1]!.body!};

    const calls = await run(writeFindings([]), {
      comments: [sticky, ping],
      sha: 'cafef00d',
    });

    assert.deepEqual(calls.hide, []);
  });

  it('hides a ping once the findings it lists are fixed, past the listed ones', async () => {
    // one more than a ping lists, so the last one is left out of it
    const many: Array<typeof FINDING> = [];
    for (let line = 1; line <= 51; line++) {
      many.push({
        ...FINDING,
        signature: signature({
          rule: 'S026',
          path: 'src/sentry/api/endpoints/example.py',
          scope: 'ExampleEndpoint.get',
          key: `query:param${line}`,
        }),
        line,
        key: `query:param${line}`,
      });
    }
    const flake8 = await run(writeFindings(many), {pingsEnabled: true});
    const sticky = {id: 99, body: flake8.create[0]!.body!};
    const ping = {id: 100, node_id: 'ping-node', body: flake8.create[1]!.body!};

    const calls = await run(writeFindings([many[50]]), {comments: [sticky, ping]});

    assert.deepEqual(calls.hide, ['ping-node']);
  });

  it('rejects a tool it has no section for', async () => {
    await assert.rejects(
      run(writeFindings([FINDING]), {comments: [marked], tool: 'flake9' as Tool}),
      /Unknown tool "flake9"/
    );
  });

  it("says the check couldn't run when it failed", async () => {
    const calls = await run(writeFindings([FINDING]), {
      comments: [marked],
      checkFailed: true,
    });

    assert.equal(calls.update[0]!.comment_id, 99);
    const body = calls.update[0]!.body!;
    assert.equal(sectionStates(body)[Tool.FLAKE8], 'failed');
    assert.ok(body.includes('(https://github.com/getsentry/sentry/actions/runs/7)'));
  });
});
