import assert from 'node:assert/strict';
import {describe, it} from 'node:test';

import {
  buildDiff,
  buildMessages,
  CHECK_NAME,
  classifyFromEvent,
  classifyPullRequest,
  COMMENT_MARKER,
  decide,
  FEEDBACK_NOTE,
  findRequesters,
  headEquivalentCommits,
  humanApprovers,
  hunkSymbols,
  incompleteReason,
  isUpdateMerge,
  LABELS,
  MAX_DIFF_CHARS,
  MAX_FILES,
  originalBody,
  parseClassification,
  plainText,
  reviewPolicy,
  type ContentEdits,
  type FetchLike,
  type PullRequestCommit,
  type PullRequestFile,
} from './heimdall-risk-classifier.ts';

const HUMAN = {login: 'author', type: 'User'};
const BOT = {login: 'claude[bot]', type: 'Bot'};

const HEAD = 'headsha';

const CURRENT: ReadonlySet<string> = new Set([HEAD]);

function review(login: string, state: string, type = 'User', commit_id = HEAD) {
  return {commit_id, state, user: {login, type}};
}

describe('humanApprovers', () => {
  function current(reviews: Array<ReturnType<typeof review>>, excluded = ['author']) {
    return humanApprovers(reviews, excluded, CURRENT).current;
  }

  it('lists approvals from other humans', () => {
    assert.deepEqual(current([review('alice', 'APPROVED')]), ['alice']);
  });

  it('ignores bot approvals', () => {
    assert.deepEqual(current([review('bot', 'APPROVED', 'Bot')]), []);
  });

  it('ignores excluded logins regardless of case', () => {
    const reviews = [review('Author', 'APPROVED'), review('Requester', 'APPROVED')];
    assert.deepEqual(current(reviews, ['author', 'requester']), []);
  });

  it('ignores reviews with no user, such as from deleted accounts', () => {
    assert.deepEqual(
      humanApprovers(
        [{commit_id: HEAD, state: 'APPROVED', user: null}],
        ['author'],
        CURRENT
      ),
      {current: [], stale: []}
    );
  });

  it('drops an approval that was later dismissed or followed by a change request', () => {
    const reviews = [
      review('alice', 'APPROVED'),
      review('alice', 'DISMISSED'),
      review('bob', 'APPROVED'),
      review('bob', 'CHANGES_REQUESTED'),
    ];
    assert.deepEqual(current(reviews), []);
  });

  it('keeps an approval when the reviewer only commented afterwards', () => {
    const reviews = [
      review('alice', 'APPROVED'),
      review('alice', 'COMMENTED', 'User', 'newer'),
    ];
    assert.deepEqual(current(reviews), ['alice']);
  });

  it('reports an approval of an earlier commit as stale, not current', () => {
    const reviews = [
      review('alice', 'APPROVED', 'User', 'oldsha'),
      review('bob', 'APPROVED'),
      // A missing commit can't be shown to be the head, so it doesn't count.
      {commit_id: null, state: 'APPROVED', user: {login: 'carol', type: 'User'}},
    ];
    assert.deepEqual(humanApprovers(reviews, ['author'], CURRENT), {
      current: ['bob'],
      stale: ['alice', 'carol'],
    });
  });

  it('counts a re-approval on the head commit after an earlier approval', () => {
    const reviews = [
      review('alice', 'APPROVED', 'User', 'oldsha'),
      review('alice', 'APPROVED'),
    ];
    assert.deepEqual(humanApprovers(reviews, ['author'], CURRENT), {
      current: ['alice'],
      stale: [],
    });
  });

  it("doesn't call a stale approval stale once it's dismissed", () => {
    const reviews = [
      review('alice', 'APPROVED', 'User', 'oldsha'),
      review('alice', 'DISMISSED'),
    ];
    assert.deepEqual(humanApprovers(reviews, ['author'], CURRENT), {
      current: [],
      stale: [],
    });
  });
});

function commit(
  sha: string,
  parents: string[],
  {committer = 'web-flow', verified = true}: {committer?: string; verified?: boolean} = {}
): PullRequestCommit {
  return {
    sha,
    parents: parents.map(parent => ({sha: parent})),
    committer: {login: committer},
    commit: {verification: {verified}},
  };
}

// `base1` and `base2` are commits on the base branch; anything else isn't.
const onBase = async (sha: string) => sha.startsWith('base');

describe('headEquivalentCommits', () => {
  async function equivalent(commits: PullRequestCommit[], head = 'merge2') {
    return [...(await headEquivalentCommits(commits, head, onBase))].sort();
  }

  it('is only the head when the head is a regular commit', async () => {
    assert.deepEqual(await equivalent([commit('a', ['root'])], 'a'), ['a']);
  });

  it('reaches through "Update branch" merges to the commit below them', async () => {
    const commits = [
      commit('approved', ['root'], {committer: 'alice'}),
      commit('merge1', ['approved', 'base1']),
      commit('merge2', ['merge1', 'base2']),
    ];
    assert.deepEqual(await equivalent(commits), ['approved', 'merge1', 'merge2']);
  });

  it('stops at a commit pushed after the approval', async () => {
    const commits = [
      commit('approved', ['root']),
      commit('risky', ['approved'], {committer: 'alice'}),
      commit('merge2', ['risky', 'base2']),
    ];
    assert.deepEqual(await equivalent(commits), ['merge2', 'risky']);
  });

  const notUpdateMerges: Array<[string, PullRequestCommit]> = [
    ['made locally', commit('merge2', ['approved', 'base2'], {committer: 'alice'})],
    ['unsigned', commit('merge2', ['approved', 'base2'], {verified: false})],
    ['of a branch other than the base', commit('merge2', ['approved', 'feature'])],
  ];
  for (const [what, merge] of notUpdateMerges) {
    it(`doesn't count a merge ${what}`, async () => {
      assert.deepEqual(await equivalent([commit('approved', ['root']), merge]), [
        'merge2',
      ]);
    });
  }

  it('is only the head when the head is missing from the commit list', async () => {
    assert.deepEqual(await equivalent([], 'merge2'), ['merge2']);
  });
});

describe('isUpdateMerge', () => {
  it('needs exactly two parents', async () => {
    assert.equal(await isUpdateMerge(commit('a', ['base1']), onBase), false);
    assert.equal(
      await isUpdateMerge(commit('a', ['x', 'base1', 'base2']), onBase),
      false
    );
  });

  it('needs a known committer', async () => {
    const merge = {...commit('a', ['x', 'base1']), committer: null};
    assert.equal(await isUpdateMerge(merge, onBase), false);
  });
});

// The requester block sentry-junior puts in the PRs it opens.
function juniorBlock(login: string): string {
  return [
    '<!-- junior-request-attribution:start -->',
    `via @${login}.`,
    '<!-- junior-request-attribution:end -->',
  ].join('\n');
}

describe('findRequesters', () => {
  const cases: Array<[string, string | null]> = [
    ['Requested by: @Alice', 'alice'],
    ['Fixes a bug.\n\n**Requested by:** @alice-b', 'alice-b'],
    ['- Triggered by @alice', 'alice'],
    ['> Initiated by: @alice', 'alice'],
    ['requested by @alice.', 'alice'],
    // Not at the start of a line, so it is prose rather than the marker line.
    ['I was not requested by @alice', null],
    ['Requested by: alice', null],
    ['', null],
  ];
  for (const [body, expected] of cases) {
    it(`reads ${JSON.stringify(body)} as ${expected}`, () => {
      assert.deepEqual(findRequesters(body), expected ? [expected] : []);
    });
  }

  it('is empty with no body', () => {
    assert.deepEqual(findRequesters(null), []);
  });

  it("reads sentry-junior's attribution block", () => {
    assert.deepEqual(findRequesters(`Adds a thing.\n\n${juniorBlock('Alice')}`), [
      'alice',
    ]);
  });

  it('ignores "via @login" outside the attribution markers', () => {
    assert.deepEqual(findRequesters("Fixed via @alice's suggestion."), []);
    assert.deepEqual(findRequesters('via @alice.'), []);
  });

  it('ignores an attribution block with no end marker', () => {
    const body = '<!-- junior-request-attribution:start -->\nvia @alice.';
    assert.deepEqual(findRequesters(body), []);
  });

  it('lists every requester named, so one name cannot hide another', () => {
    assert.deepEqual(findRequesters(`Requested by: @bob\n\n${juniorBlock('alice')}`), [
      'bob',
      'alice',
    ]);
    assert.deepEqual(
      findRequesters('Requested by: @bob\nTriggered by: @carol\nRequested by: @Bob'),
      ['bob', 'carol']
    );
  });
});

describe('originalBody', () => {
  function edits(nodes: ContentEdits['nodes'], totalCount = nodes.length): ContentEdits {
    return {nodes, totalCount};
  }

  it('is the current body when it was never edited', () => {
    assert.equal(originalBody('current', edits([])), 'current');
  });

  it('is the oldest revision when the body was edited', () => {
    const history = edits([
      {editedAt: '2026-12-02T00:00:00Z', deletedAt: null, diff: 'edited'},
      {editedAt: '2026-12-01T00:00:00Z', deletedAt: null, diff: 'original'},
    ]);
    assert.equal(originalBody('edited', history), 'original');
  });

  it('is unknown when the original revision was deleted', () => {
    const history = edits([
      {editedAt: '2026-12-01T00:00:00Z', deletedAt: '2026-12-03T00:00:00Z', diff: null},
      {editedAt: '2026-12-02T00:00:00Z', deletedAt: null, diff: 'edited'},
    ]);
    assert.equal(originalBody('edited', history), null);
  });

  it('is unknown when the history is longer than one page', () => {
    const history = edits(
      [{editedAt: '2026-12-01T00:00:00Z', deletedAt: null, diff: 'x'}],
      101
    );
    assert.equal(originalBody('edited', history), null);
  });
});

describe('reviewPolicy', () => {
  it('excludes only the author of a human PR', () => {
    assert.deepEqual(reviewPolicy(HUMAN, 'Requested by: @alice'), {
      excluded: ['author'],
      requesters: [],
      requiredApprovals: 1,
      botAuthored: false,
    });
  });

  it('also excludes the requester of a bot PR', () => {
    assert.deepEqual(reviewPolicy(BOT, 'Requested by: @alice'), {
      excluded: ['claude[bot]', 'alice'],
      requesters: ['alice'],
      requiredApprovals: 1,
      botAuthored: true,
    });
  });

  it('treats a login ending in [bot] as a bot even with a User type', () => {
    assert.equal(reviewPolicy({login: 'app[bot]', type: 'User'}, '').botAuthored, true);
  });

  it('needs two approvals for a bot PR that names no requester', () => {
    for (const original of ['No requester here.', null]) {
      const policy = reviewPolicy(BOT, original);
      assert.deepEqual(policy.requesters, []);
      assert.equal(policy.requiredApprovals, 2);
    }
  });
});

describe('hunkSymbols', () => {
  it('reads function names from hunk headers, once each', () => {
    const patch = [
      '@@ -1,2 +1,2 @@ def authenticate(request):',
      '-a',
      '+b',
      '@@ -9 +9 @@ def authenticate(request):',
      '@@ -20 +20 @@ class TokenValidator:',
      '@@ -40 +40 @@',
    ].join('\n');
    assert.deepEqual(hunkSymbols(patch), [
      'def authenticate(request):',
      'class TokenValidator:',
    ]);
  });

  it('is empty with no patch', () => {
    assert.deepEqual(hunkSymbols(undefined), []);
  });
});

const CHANGED = new Set(['src/sentry/auth/helper.py']);

describe('parseClassification', () => {
  it('parses a low-risk answer', () => {
    assert.deepEqual(
      parseClassification('{"risk": "low", "reason": "Docs only."}', CHANGED),
      {risk: 'low', reason: 'Docs only.', findings: []}
    );
  });

  it('accepts JSON wrapped in a code fence', () => {
    const content = '```json\n{"risk": "high", "reason": "Touches auth."}\n```';
    assert.equal(parseClassification(content, CHANGED).reason, 'Touches auth.');
  });

  it('keeps findings only for files the PR changes', () => {
    const content = JSON.stringify({
      risk: 'high',
      reason: 'Auth.',
      findings: [
        {
          file: 'src/sentry/auth/helper.py',
          symbols: ['login', 7, ' '],
          why: 'Skips MFA.',
        },
        {file: 'src/made/up.py', symbols: ['x'], why: 'Invented.'},
        'not an object',
      ],
    });
    assert.deepEqual(parseClassification(content, CHANGED).findings, [
      {file: 'src/sentry/auth/helper.py', symbols: ['login'], why: 'Skips MFA.'},
    ]);
  });

  it('fills in a missing reason', () => {
    assert.equal(
      parseClassification('{"risk": "low"}', CHANGED).reason,
      'No reason given.'
    );
  });

  for (const content of ['not json', '"low"', 'null', '{"risk": "medium"}']) {
    it(`fails closed to high risk on ${content}`, () => {
      assert.equal(parseClassification(content, CHANGED).risk, 'high');
    });
  }
});

describe('decide', () => {
  const one = reviewPolicy(HUMAN, '');
  const two = reviewPolicy(BOT, '');
  const high = {risk: 'high' as const, reason: '', findings: []};

  it('passes low risk without an approval', () => {
    assert.equal(decide({...high, risk: 'low'}, [], one).conclusion, 'success');
  });

  it('passes high risk with enough approvals', () => {
    assert.equal(decide(high, ['alice'], one).conclusion, 'success');
    assert.equal(decide(high, ['alice', 'bob'], two).conclusion, 'success');
  });

  it('fails high risk without enough approvals', () => {
    assert.equal(decide(high, [], one).title, 'High risk, needs a human approval');
    assert.equal(
      decide(high, ['alice'], two).title,
      'High risk, needs 2 human approvals'
    );
  });
});

describe('prompt', () => {
  const pr = {
    number: 1,
    title: 'feat: thing',
    body: null,
    base: {ref: 'master'},
    head: {sha: 'abc'},
    user: HUMAN,
  };

  it('labels each file in the diff', () => {
    const diff = buildDiff([
      {filename: 'a.py', status: 'modified', patch: '@@ -1 +1 @@\n-a\n+b'},
      {filename: 'empty.py', status: 'added'},
    ]);
    assert.equal(
      diff,
      '--- a.py (modified)\n@@ -1 +1 @@\n-a\n+b\n\n--- empty.py (added)\n(empty file)'
    );
  });

  it('includes the whole diff when it fits', () => {
    const [, user] = buildMessages(pr, 'the diff');
    assert.match(user!.content, /<diff>\nthe diff\n<\/diff>/);
    assert.match(user!.content, /Description:\n\(none\)/);
  });

  it('never cuts the diff', () => {
    const long = 'x'.repeat(MAX_DIFF_CHARS + 10);
    const [, user] = buildMessages(pr, long);
    assert.ok(user!.content.includes(long));
  });
});

describe('incompleteReason', () => {
  const EMPTY_BLOB = 'e69de29bb2d1d6434b8b29ae775ad8c2e48c5391';
  const seen: PullRequestFile = {filename: 'a.py', status: 'modified', patch: '@@'};

  it('is null when every change is in the diff', () => {
    assert.equal(incompleteReason([seen], buildDiff([seen])), null);
  });

  it('allows an added empty file, which has nothing to show', () => {
    const empty = {filename: '__init__.py', status: 'added', sha: EMPTY_BLOB};
    assert.equal(incompleteReason([seen, empty], 'diff'), null);
  });

  it('names a file GitHub gives no patch for', () => {
    const files = [
      seen,
      {filename: 'logo.png', status: 'added', sha: 'abc'},
      {filename: 'big.json', status: 'modified', sha: 'def'},
    ];
    assert.match(incompleteReason(files, 'diff')!, /"logo.png" and 1 more/);
  });

  it("doesn't trust the empty blob on a file that wasn't added", () => {
    // Emptying a file removes its content, which the model should see.
    const emptied = {filename: 'a.py', status: 'modified', sha: EMPTY_BLOB};
    assert.match(incompleteReason([emptied], 'diff')!, /could not see/);
  });

  it('flags a diff over the size limit', () => {
    assert.match(
      incompleteReason([seen], 'x'.repeat(MAX_DIFF_CHARS + 1))!,
      /too large for the classifier/
    );
    assert.equal(incompleteReason([seen], 'x'.repeat(MAX_DIFF_CHARS)), null);
  });

  it('flags a file list as long as GitHub will return', () => {
    const files = Array.from({length: MAX_FILES}, () => seen);
    assert.match(incompleteReason(files, 'diff')!, /more than GitHub lists/);
  });
});

describe('plainText', () => {
  it('neutralizes mentions, links, HTML, and code spans', () => {
    assert.equal(
      plainText('Ping @alice, see [here](https://x.test) <img>\n`code`'),
      "Ping @​alice, see \\[here\\](https://x.test) &lt;img&gt; 'code'"
    );
  });

  it('escapes backslashes so they cannot cancel the bracket escapes', () => {
    // Without this, `\[x\](url)` would become `\\[x\\](url)`: a literal
    // backslash followed by a working link.
    assert.equal(
      plainText('\\[click\\](https://x.test) a\\b'),
      '\\\\\\[click\\\\\\](https://x.test) a\\\\b'
    );
  });

  it('cuts long text', () => {
    assert.ok(plainText('x'.repeat(1000)).length < 400);
  });
});

interface CheckUpdate {
  check_run_id: number;
  conclusion: string;
  output: {summary: string; title: string};
  status: string;
}

interface Comment {
  id: number;
  body: string;
  user: {login: string; type: string};
}

interface Calls {
  addLabels: string[][];
  createComments: string[];
  createLabels: string[];
  creates: Array<Record<string, unknown>>;
  deleteComments: number[];
  fetches: Array<{body: Record<string, unknown>; headers: Record<string, string>}>;
  graphql: number;
  compares: string[];
  listCommits: number;
  permissionChecks: string[];
  pullGets: number;
  pullLists: number;
  removeLabels: string[];
  updateComments: Array<{body: string; comment_id: number}>;
  updates: CheckUpdate[];
}

const FILES: PullRequestFile[] = [
  {
    filename: 'src/sentry/auth/helper.py',
    status: 'modified',
    patch: '@@ -10,2 +10,2 @@ def login(request):\n-a\n+b',
  },
  {filename: 'README.md', status: 'modified', patch: '@@ -1 +1 @@\n-a\n+b'},
];

interface Payload {
  pull_request?: {number: number};
  workflow_run?: {head_sha: string};
}

function httpError(status: number) {
  return Object.assign(new Error(`HTTP ${status}`), {status});
}

function setup({
  author = HUMAN,
  body = 'Fixes a thing.',
  comments = [] as Comment[],
  commits = [] as PullRequestCommit[],
  edits = {nodes: [], totalCount: 0} as ContentEdits,
  files = FILES,
  latest = {} as {base?: {ref: string}; head?: {sha: string}},
  labelExists = false,
  openPulls = [] as Array<{head: {sha: string}; number: number}>,
  payload = {pull_request: {number: 7}} as Payload,
  permissions = {} as Record<string, string | null>,
  hasOtherLabel = true,
  reply,
  reviews = [] as Array<ReturnType<typeof review>>,
}: {
  author?: {login: string; type: string};
  body?: string;
  comments?: Comment[];
  commits?: PullRequestCommit[];
  edits?: ContentEdits;
  files?: PullRequestFile[];
  hasOtherLabel?: boolean;
  labelExists?: boolean;
  // What the PR's head or base has become by the end of the run.
  latest?: {base?: {ref: string}; head?: {sha: string}};
  // The repository's open PRs. The PR under test is #7.
  openPulls?: Array<{head: {sha: string}; number: number}>;
  payload?: Payload;
  // Repository permission by login. Unlisted logins have `write`, and null
  // means the login isn't a collaborator.
  permissions?: Record<string, string | null>;
  reply: (() => Promise<Awaited<ReturnType<FetchLike>>>) | null;
  reviews?: Array<ReturnType<typeof review>>;
}) {
  const calls: Calls = {
    addLabels: [],
    createComments: [],
    createLabels: [],
    creates: [],
    deleteComments: [],
    fetches: [],
    graphql: 0,
    compares: [],
    listCommits: 0,
    permissionChecks: [],
    pullGets: 0,
    pullLists: 0,
    removeLabels: [],
    updateComments: [],
    updates: [],
  };
  const pr = {
    number: 7,
    title: 'feat: change login',
    body,
    base: {ref: 'master'},
    head: {sha: 'headsha'},
    user: author,
  };
  const routes = {
    listFiles: Symbol('listFiles'),
    listReviews: Symbol('listReviews'),
    listComments: Symbol('listComments'),
    listCommits: Symbol('listCommits'),
    listPulls: Symbol('listPulls'),
  };
  const github = {
    graphql: async <T>(_query: string, variables: Record<string, unknown>) => {
      calls.graphql += 1;
      assert.equal(variables.number, 7);
      return {repository: {pullRequest: {body, userContentEdits: edits}}} as T;
    },
    paginate: async <T>(route: unknown) => {
      if (route === routes.listFiles) return files as T[];
      if (route === routes.listReviews) return reviews as T[];
      if (route === routes.listComments) return comments as T[];
      if (route === routes.listCommits) {
        calls.listCommits += 1;
        return commits as T[];
      }
      if (route === routes.listPulls) {
        calls.pullLists += 1;
        return openPulls.map(open => ({...pr, ...open})) as T[];
      }
      throw new Error('unexpected route');
    },
    rest: {
      checks: {
        create: async (params: Record<string, unknown>) => {
          calls.creates.push(params);
          return {data: {id: 42}};
        },
        update: async (params: CheckUpdate) => {
          calls.updates.push(params);
          return {};
        },
      },
      issues: {
        addLabels: async ({labels}: {labels: string[]}) => {
          calls.addLabels.push(labels);
          return {};
        },
        createComment: async ({body: commentBody}: {body: string}) => {
          calls.createComments.push(commentBody);
          return {};
        },
        createLabel: async ({name}: {name: string}) => {
          calls.createLabels.push(name);
          if (labelExists) throw httpError(422);
          return {};
        },
        deleteComment: async ({comment_id}: {comment_id: number}) => {
          calls.deleteComments.push(comment_id);
          return {};
        },
        listComments: routes.listComments,
        removeLabel: async ({name}: {name: string}) => {
          calls.removeLabels.push(name);
          if (!hasOtherLabel) throw httpError(404);
          return {};
        },
        updateComment: async (params: {body: string; comment_id: number}) => {
          calls.updateComments.push({body: params.body, comment_id: params.comment_id});
          return {};
        },
      },
      pulls: {
        get: async ({pull_number}: {pull_number: number}) => {
          assert.equal(pull_number, 7);
          calls.pullGets += 1;
          // The first read is the snapshot; later ones see any change.
          return {data: calls.pullGets === 1 ? pr : {...pr, ...latest}};
        },
        list: routes.listPulls,
        listCommits: routes.listCommits,
        listFiles: routes.listFiles,
        listReviews: routes.listReviews,
      },
      repos: {
        compareCommitsWithBasehead: async ({basehead}: {basehead: string}) => {
          calls.compares.push(basehead);
          // Commits named `base…` are on the base branch; others have diverged.
          return {data: {status: basehead.startsWith('base') ? 'ahead' : 'diverged'}};
        },
        getCollaboratorPermissionLevel: async ({username}: {username: string}) => {
          calls.permissionChecks.push(username);
          const permission = username in permissions ? permissions[username] : 'write';
          if (permission === null || permission === undefined) throw httpError(404);
          return {data: {permission}};
        },
      },
    },
  };
  const context = {repo: {owner: 'getsentry', repo: 'sentry'}, payload};
  const warnings: string[] = [];
  const infos: string[] = [];
  const core = {
    info: (message: string) => infos.push(message),
    warning: (message: string) => warnings.push(message),
  };
  const fetchImpl: FetchLike = async (_url, init) => {
    // Every request carries a deadline.
    assert.ok(init.signal instanceof AbortSignal);
    calls.fetches.push({body: JSON.parse(init.body), headers: init.headers});
    if (!reply) {
      throw new Error('network down');
    }
    return reply();
  };
  return {
    calls,
    infos,
    warnings,
    args: {
      github,
      context,
      core,
      fetchImpl,
      apiKey: 'key',
      model: 'm',
      botLogin: 'heimdall[bot]',
    },
  };
}

function answer(content: unknown) {
  return async () => ({
    ok: true,
    status: 200,
    json: async () => ({choices: [{message: {content: JSON.stringify(content)}}]}),
  });
}

const LOW = answer({risk: 'low', reason: 'Docs only.', findings: []});
const HIGH = answer({
  risk: 'high',
  reason: 'Changes how login checks MFA.',
  findings: [
    {file: 'src/sentry/auth/helper.py', symbols: ['login'], why: 'Skips the MFA check.'},
  ],
});

describe('classifyPullRequest', () => {
  it('passes a low-risk PR, labels it, and posts no comment', async () => {
    const {calls, args} = setup({reply: LOW});

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'success');
    assert.deepEqual(calls.creates, [
      {
        owner: 'getsentry',
        repo: 'sentry',
        name: CHECK_NAME,
        head_sha: 'headsha',
        status: 'in_progress',
      },
    ]);
    assert.equal(calls.updates[0]!.check_run_id, 42);
    assert.equal(calls.updates[0]!.conclusion, 'success');
    assert.equal(calls.updates[0]!.output.title, 'Low risk');
    assert.ok(calls.updates[0]!.output.summary.includes(FEEDBACK_NOTE));
    assert.deepEqual(calls.addLabels, [[LABELS.low.name]]);
    assert.deepEqual(calls.removeLabels, [LABELS.high.name]);
    assert.deepEqual(calls.createComments, []);
    assert.equal(calls.fetches[0]!.headers.Authorization, 'Bearer key');
    assert.equal(calls.fetches[0]!.body.model, 'm');
    // A human's PR doesn't need the edit history.
    assert.equal(calls.graphql, 0);
  });

  it('blocks a high-risk PR, labels it, and explains why in a comment', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('bot', 'APPROVED', 'Bot')],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.deepEqual(calls.addLabels, [[LABELS.high.name]]);
    assert.deepEqual(calls.removeLabels, [LABELS.low.name]);
    assert.equal(calls.createComments.length, 1);
    const comment = calls.createComments[0]!;
    assert.ok(comment.startsWith(COMMENT_MARKER));
    assert.ok(comment.includes(FEEDBACK_NOTE));
    assert.match(FEEDBACK_NOTE, /#proj-code-review-modernization/);
    assert.match(
      comment,
      /`src\/sentry\/auth\/helper.py` in `login`: Skips the MFA check./
    );
    assert.match(
      comment,
      /needs 1 more approval on the latest commit from a human with write access to this repository, other than `author`/
    );
    assert.equal(
      calls.updates[0]!.output.summary,
      comment.slice(COMMENT_MARKER.length + 1)
    );
  });

  it('passes a high-risk PR that a human approved and says so in the comment', async () => {
    const {calls, args} = setup({reply: HIGH, reviews: [review('alice', 'APPROVED')]});

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'success');
    assert.match(calls.createComments[0]!, /approved by `alice`. This PR can merge./);
  });

  it('blocks a high-risk PR whose approval predates the latest push', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('alice', 'APPROVED', 'User', 'oldsha')],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.match(
      calls.createComments[0]!,
      /`alice` approved an earlier commit, so that approval needs to be given again on the latest one./
    );
  });

  it('keeps an approval when only an "Update branch" merge came after it', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('alice', 'APPROVED', 'User', 'oldsha')],
      commits: [commit('oldsha', ['root']), commit('headsha', ['oldsha', 'base1'])],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'success');
    assert.deepEqual(calls.compares, ['base1...master']);
    assert.match(calls.createComments[0]!, /approved by `alice`/);
  });

  it('drops an approval when a merge after it was made locally', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('alice', 'APPROVED', 'User', 'oldsha')],
      commits: [
        commit('oldsha', ['root']),
        commit('headsha', ['oldsha', 'base1'], {committer: 'author'}),
      ],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.deepEqual(calls.compares, []);
  });

  it("doesn't fetch commits when every approval is on the head", async () => {
    const {calls, args} = setup({reply: HIGH, reviews: [review('alice', 'APPROVED')]});

    await classifyPullRequest(args);

    assert.equal(calls.listCommits, 0);
  });

  it('lets a low-risk PR merge even when its approval is stale', async () => {
    const {args} = setup({
      reply: LOW,
      reviews: [review('alice', 'APPROVED', 'User', 'oldsha')],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
  });

  it("doesn't count the author's own approval", async () => {
    const {args} = setup({reply: HIGH, reviews: [review('author', 'APPROVED')]});

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
  });

  it('updates its existing comment instead of posting another', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      comments: [
        {
          id: 1,
          body: `${COMMENT_MARKER}\nforged`,
          user: {login: 'mallory', type: 'User'},
        },
        {
          id: 2,
          body: `${COMMENT_MARKER}\nold`,
          user: {login: 'heimdall[bot]', type: 'Bot'},
        },
      ],
    });

    await classifyPullRequest(args);

    assert.deepEqual(calls.createComments, []);
    assert.equal(calls.updateComments.length, 1);
    assert.equal(calls.updateComments[0]!.comment_id, 2);
  });

  it('deletes its comment when a PR becomes low risk', async () => {
    const {calls, args} = setup({
      reply: LOW,
      comments: [
        {
          id: 2,
          body: `${COMMENT_MARKER}\nold`,
          user: {login: 'heimdall[bot]', type: 'Bot'},
        },
      ],
    });

    await classifyPullRequest(args);

    assert.deepEqual(calls.deleteComments, [2]);
  });

  it('tolerates a label that already exists and an absent other label', async () => {
    const {calls, args} = setup({reply: LOW, labelExists: true, hasOtherLabel: false});

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
    assert.deepEqual(calls.addLabels, [[LABELS.low.name]]);
  });

  it("doesn't count the approval of the human who asked a bot for the PR", async () => {
    const {calls, args} = setup({
      reply: HIGH,
      author: BOT,
      body: 'Does the thing.\n\nRequested by: @alice',
      reviews: [review('alice', 'APPROVED')],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.equal(calls.graphql, 1);
    assert.match(calls.createComments[0]!, /other than `claude\[bot\]` and `alice`/);
    assert.match(calls.createComments[0]!, /opened this PR for `alice`/);
  });

  it('passes a bot PR once someone other than its requester approves', async () => {
    const {args} = setup({
      reply: HIGH,
      author: BOT,
      body: 'Requested by: @alice',
      reviews: [review('alice', 'APPROVED'), review('bob', 'APPROVED')],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
  });

  it("excludes the requester named by sentry-junior's attribution block", async () => {
    const body = `Does the thing.\n\n${juniorBlock('Alice')}`;
    const blocked = setup({
      reply: HIGH,
      author: BOT,
      body,
      reviews: [review('alice', 'APPROVED')],
    });
    assert.equal((await classifyPullRequest(blocked.args)).conclusion, 'failure');
    assert.match(blocked.calls.createComments[0]!, /opened this PR for `alice`/);

    const approved = setup({
      reply: HIGH,
      author: BOT,
      body,
      reviews: [review('alice', 'APPROVED'), review('bob', 'APPROVED')],
    });
    assert.equal((await classifyPullRequest(approved.args)).conclusion, 'success');
  });

  it('still excludes the requester after the attribution block is edited out', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      author: BOT,
      body: 'Does the thing.',
      edits: {
        totalCount: 2,
        nodes: [
          {editedAt: '2026-12-02T00:00:00Z', deletedAt: null, diff: 'Does the thing.'},
          {
            editedAt: '2026-12-01T00:00:00Z',
            deletedAt: null,
            diff: `Does the thing.\n\n${juniorBlock('alice')}`,
          },
        ],
      },
      reviews: [review('alice', 'APPROVED')],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.title, 'High risk, needs a human approval');
    assert.match(calls.createComments[0]!, /opened this PR for `alice`/);
  });

  it('reads the requester from the original description, not an edited one', async () => {
    // Alice opened it through the bot, then edited the description to blame bob.
    const {args} = setup({
      reply: HIGH,
      author: BOT,
      body: 'Requested by: @bob',
      edits: {
        totalCount: 2,
        nodes: [
          {editedAt: '2026-12-02T00:00:00Z', deletedAt: null, diff: 'Requested by: @bob'},
          {
            editedAt: '2026-12-01T00:00:00Z',
            deletedAt: null,
            diff: 'Requested by: @alice',
          },
        ],
      },
      reviews: [review('alice', 'APPROVED')],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
  });

  it("doesn't let a decoy requester line free the real requester to approve", async () => {
    // Alice had the bot write a line naming bob. The bot's own attribution
    // still names her, so neither can approve.
    const body = `Requested by: @bob\n\n${juniorBlock('alice')}`;
    const blocked = setup({
      reply: HIGH,
      author: BOT,
      body,
      reviews: [review('alice', 'APPROVED'), review('bob', 'APPROVED')],
    });
    assert.equal((await classifyPullRequest(blocked.args)).conclusion, 'failure');
    assert.match(
      blocked.calls.createComments[0]!,
      /other than `claude\[bot\]` and `bob` and `alice`/
    );
    assert.match(
      blocked.calls.createComments[0]!,
      /opened this PR for `bob` and `alice`/
    );

    const approved = setup({
      reply: HIGH,
      author: BOT,
      body,
      reviews: [review('alice', 'APPROVED'), review('carol', 'APPROVED')],
    });
    assert.equal((await classifyPullRequest(approved.args)).conclusion, 'success');
  });

  it('needs two approvals for a bot PR that names no requester', async () => {
    const one = setup({
      reply: HIGH,
      author: BOT,
      body: 'No requester.',
      reviews: [review('alice', 'APPROVED')],
    });
    const verdict = await classifyPullRequest(one.args);
    assert.equal(verdict.title, 'High risk, needs 2 human approvals');
    assert.match(one.calls.createComments[0]!, /needs two human approvals/);

    const two = setup({
      reply: HIGH,
      author: BOT,
      body: 'No requester.',
      reviews: [review('alice', 'APPROVED'), review('bob', 'APPROVED')],
    });
    assert.equal((await classifyPullRequest(two.args)).conclusion, 'success');
  });

  it('lists changed files and their functions when the model names none', async () => {
    const {calls, args} = setup({reply: null});

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    const comment = calls.createComments[0]!;
    assert.match(comment, /could not be reached/);
    assert.match(comment, /`src\/sentry\/auth\/helper.py` in `def login\(request\):`/);
    assert.match(comment, /`README.md`$/m);
  });

  it('fails closed when OpenRouter returns an error status', async () => {
    const {calls, args} = setup({
      reply: async () => ({ok: false, status: 503, json: async () => ({})}),
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.match(calls.updates[0]!.output.summary, /HTTP 503/);
  });

  it('fails closed without calling OpenRouter when the API key is missing', async () => {
    const {calls, args} = setup({reply: LOW});

    const verdict = await classifyPullRequest({...args, apiKey: ''});

    assert.equal(verdict.conclusion, 'failure');
    assert.equal(calls.fetches.length, 0);
    assert.match(calls.updates[0]!.output.summary, /OPENROUTER_API_KEY is not set/);
  });

  it('throws without creating a check when the event has no pull request', async () => {
    const {calls, args} = setup({reply: LOW, payload: {}});

    await assert.rejects(classifyPullRequest(args), /pull request event/);
    assert.equal(calls.creates.length, 0);
  });

  it('fails closed when OpenRouter takes too long', async () => {
    const {calls, args} = setup({
      reply: async () => {
        throw new DOMException('The operation timed out.', 'TimeoutError');
      },
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.match(calls.updates[0]!.output.summary, /took too long to answer/);
  });

  it('fails closed when OpenRouter answers 200 with a null body', async () => {
    const {calls, args} = setup({
      reply: async () => ({ok: true, status: 200, json: async () => null}),
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.match(calls.updates[0]!.output.summary, /had no answer/);
  });

  it("doesn't count an approval from an account with no access to the repository", async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('stranger', 'APPROVED')],
      permissions: {stranger: null},
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.deepEqual(calls.permissionChecks, ['stranger']);
    assert.match(
      calls.createComments[0]!,
      /`stranger` approved but doesn't have write access to this repository, so that approval doesn't count./
    );
  });

  it("doesn't count an approval from a read-only collaborator", async () => {
    for (const permission of ['read', 'triage']) {
      const {args} = setup({
        reply: HIGH,
        reviews: [review('reader', 'APPROVED')],
        permissions: {reader: permission},
      });

      assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    }
  });

  it('counts approvals from collaborators who can push', async () => {
    for (const permission of ['write', 'maintain', 'admin']) {
      const {args} = setup({
        reply: HIGH,
        reviews: [review('alice', 'APPROVED')],
        permissions: {alice: permission},
      });

      assert.equal((await classifyPullRequest(args)).conclusion, 'success');
    }
  });

  it('passes on one eligible approval among ineligible ones', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('stranger', 'APPROVED'), review('alice', 'APPROVED')],
      permissions: {stranger: null},
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
    assert.match(calls.createComments[0]!, /approved by `alice`. This PR can merge./);
  });

  it("doesn't look up reviewer permissions for a low-risk PR", async () => {
    const {calls, args} = setup({reply: LOW, reviews: [review('alice', 'APPROVED')]});

    await classifyPullRequest(args);

    assert.deepEqual(calls.permissionChecks, []);
  });

  it("rates a PR high risk, without asking the model, when it can't see a file", async () => {
    // The model would say low, but it would be judging only half the change.
    const {calls, args} = setup({
      reply: LOW,
      files: [...FILES, {filename: 'vendor/blob.bin', status: 'added', sha: 'abc'}],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.equal(calls.fetches.length, 0);
    assert.deepEqual(calls.addLabels, [[LABELS.high.name]]);
    assert.match(
      calls.createComments[0]!,
      /could not see the changes to "vendor\/blob.bin"/
    );
  });

  it('rates a PR high risk, without asking the model, when the diff is too long', async () => {
    const {calls, args} = setup({
      reply: LOW,
      files: [
        {filename: 'big.py', status: 'modified', patch: 'x'.repeat(MAX_DIFF_CHARS + 1)},
      ],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.equal(calls.fetches.length, 0);
    assert.match(calls.updates[0]!.output.summary, /too large for the classifier/);
  });

  it('lets a human approval unblock a PR the model could not see all of', async () => {
    const {args} = setup({
      reply: LOW,
      files: [{filename: 'logo.png', status: 'added', sha: 'abc'}],
      reviews: [review('alice', 'APPROVED')],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
  });

  it('discards the result when the base branch changes during the run', async () => {
    const {calls, args} = setup({reply: LOW, latest: {base: {ref: 'release'}}});

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.equal(calls.updates.length, 1);
    assert.equal(calls.updates[0]!.output.title, 'PR changed during classification');
    assert.deepEqual(calls.addLabels, []);
    assert.deepEqual(calls.createComments, []);
  });

  it('discards the result when a push lands during the run', async () => {
    const {calls, args} = setup({
      reply: HIGH,
      reviews: [review('alice', 'APPROVED')],
      latest: {head: {sha: 'newsha'}},
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'failure');
    assert.equal(calls.updates[0]!.output.title, 'PR changed during classification');
    assert.deepEqual(calls.createComments, []);
  });
});

describe('classifyFromEvent', () => {
  const run = {head_sha: 'headsha'};

  it('classifies the PR a pull_request_target event names', async () => {
    const {args} = setup({reply: LOW});

    assert.equal((await classifyFromEvent(args))?.conclusion, 'success');
  });

  it('finds the reviewed PR by its head commit and classifies it', async () => {
    // Nothing but the commit identifies the PR: for a fork PR, GitHub can
    // report the base repository as the review run's head repository.
    const {calls, args} = setup({
      reply: HIGH,
      payload: {workflow_run: run},
      openPulls: [
        {number: 9, head: {sha: 'othersha'}},
        {number: 7, head: {sha: 'headsha'}},
      ],
      reviews: [review('alice', 'APPROVED')],
    });

    const verdict = await classifyFromEvent(args);

    assert.equal(verdict?.conclusion, 'success');
    assert.equal(calls.creates[0]!.head_sha, 'headsha');
    // The open PRs are listed once, not again to look for a shared head.
    assert.equal(calls.pullLists, 1);
  });

  it('does nothing when no open PR has the reviewed commit as its head', async () => {
    const {calls, infos, args} = setup({
      reply: LOW,
      payload: {workflow_run: run},
      openPulls: [{number: 7, head: {sha: 'newer'}}],
    });

    assert.equal(await classifyFromEvent(args), null);
    assert.equal(calls.creates.length, 0);
    assert.equal(calls.fetches.length, 0);
    assert.match(infos[0]!, /No open PR has head headsha/);
  });

  it('fails the shared check when a review lands on a commit two PRs share', async () => {
    const {calls, args} = setup({
      reply: LOW,
      payload: {workflow_run: run},
      openPulls: [
        {number: 12, head: {sha: 'headsha'}},
        {number: 7, head: {sha: 'headsha'}},
      ],
    });

    const verdict = await classifyFromEvent(args);

    assert.equal(verdict?.title, 'Several PRs share this commit');
    assert.equal(calls.fetches.length, 0);
  });
});

describe('PRs that share a head commit', () => {
  it('fails the check instead of letting a low-risk PR pass for both', async () => {
    // #12 has the same commits as #7 but targets a branch that already has
    // the risky part, so on its own it would be low risk.
    const {calls, args} = setup({
      reply: LOW,
      openPulls: [
        {number: 7, head: {sha: 'headsha'}},
        {number: 12, head: {sha: 'headsha'}},
        {number: 13, head: {sha: 'othersha'}},
      ],
    });

    const verdict = await classifyPullRequest(args);

    assert.equal(verdict.conclusion, 'failure');
    assert.equal(calls.updates.length, 1);
    assert.equal(calls.updates[0]!.output.title, 'Several PRs share this commit');
    assert.match(calls.updates[0]!.output.summary, /#7, #12 have the same head commit/);
    // No verdict was reached, so nothing is asked of the model or said on the PR.
    assert.equal(calls.fetches.length, 0);
    assert.deepEqual(calls.addLabels, []);
    assert.deepEqual(calls.createComments, []);
  });

  it('classifies as usual when no other open PR has the head', async () => {
    const {args} = setup({
      reply: LOW,
      openPulls: [
        {number: 7, head: {sha: 'headsha'}},
        {number: 13, head: {sha: 'othersha'}},
      ],
    });

    assert.equal((await classifyPullRequest(args)).conclusion, 'success');
  });
});
