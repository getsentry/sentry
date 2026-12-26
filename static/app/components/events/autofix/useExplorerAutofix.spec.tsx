import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {act, renderHookWithProviders, waitFor} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {useSeerCreditCheck} from 'sentry/utils/seer/useSeerCreditCheck';
import type {Artifact, Block, ExplorerFilePatch} from 'sentry/views/seerExplorer/types';

import {DiffFileType, DiffLineType} from './types';
import {
  collectPatches,
  getAutofixArtifactFromSection,
  getOrderedAutofixSections,
  getPollInterval,
  getSingleRunStop,
  hideErroredPrIteration,
  isCodeChangesArtifact,
  isCodingAgentsArtifact,
  isLastStepPrIteration,
  isOutOfCreditsSection,
  isPrIterationBlock,
  isPullRequestsArtifact,
  isRootCauseArtifact,
  isSolutionArtifact,
  useExplorerAutofix,
  type ExplorerAutofixState,
  type RootCauseArtifact,
  type SolutionArtifact,
} from './useExplorerAutofix';

const mockPostMessage = jest.fn(() => Promise.resolve());
jest.mock('sentry/serviceWorker/client/serviceWorkerContext', () => ({
  ...jest.requireActual('sentry/serviceWorker/client/serviceWorkerContext'),
  useServiceWorker: () => ({
    isServiceWorkerSupported: true,
    controller: {postMessage: mockPostMessage},
  }),
}));

function makeValidArtifact<T>(data: T): Artifact<T> {
  return {key: 'artifact-1', reason: 'Found a root cause', data};
}

describe('getPollInterval', () => {
  function makeState(
    overrides: Partial<ExplorerAutofixState> = {}
  ): ExplorerAutofixState {
    return {
      run_id: 1,
      blocks: [],
      status: 'completed',
      updated_at: '2026-01-01T00:00:00Z',
      ...overrides,
    };
  }

  const completedPr: ExplorerAutofixState['repo_pr_states'] = {
    'org/repo': {pr_creation_status: 'completed'} as any,
  };

  const updatedAt = Date.parse('2026-01-01T00:00:00Z');
  const minutes = (n: number) => n * 60_000;

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('polls slowly when pollPR is set and a PR has been created, even when idle', () => {
    const state = makeState({status: 'completed', repo_pr_states: completedPr});
    jest.spyOn(Date, 'now').mockReturnValue(updatedAt + minutes(1));
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      10000
    );
  });

  it('backs off PR polling once the run has been quiet for 10 minutes', () => {
    const state = makeState({status: 'completed', repo_pr_states: completedPr});
    jest.spyOn(Date, 'now').mockReturnValue(updatedAt + minutes(10));
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      60_000
    );
  });

  it('stops PR polling once the run has been quiet for an hour', () => {
    const state = makeState({status: 'completed', repo_pr_states: completedPr});
    jest.spyOn(Date, 'now').mockReturnValue(updatedAt + minutes(60));
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      false
    );
  });

  it('keeps polling while processing even when the run looks quiet', () => {
    const state = makeState({status: 'processing', repo_pr_states: completedPr});
    jest.spyOn(Date, 'now').mockReturnValue(updatedAt + minutes(120));
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      1000
    );
  });

  it('does not poll when pollPR is set but no PR has been created', () => {
    const state = makeState({status: 'completed', repo_pr_states: {}});
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      false
    );
  });

  it('ignores PR state when pollPR is not set', () => {
    const state = makeState({status: 'completed', repo_pr_states: completedPr});
    expect(getPollInterval({autofixState: state, runStarted: false})).toBe(false);
  });

  it('polls faster while processing regardless of pollPR', () => {
    const state = makeState({status: 'processing'});
    expect(getPollInterval({autofixState: state, runStarted: false})).toBe(1000);
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      1000
    );
  });

  it('polls faster while processing even when a PR has been created', () => {
    const state = makeState({status: 'processing', repo_pr_states: completedPr});
    expect(getPollInterval({autofixState: state, runStarted: false, pollPR: true})).toBe(
      1000
    );
  });

  it('polls faster while feedback is queued', () => {
    const state = makeState({
      queued_feedback: [{text: 'make it blue', source: {type: 'user-ui'}}],
    });
    expect(getPollInterval({autofixState: state, runStarted: false})).toBe(1000);
  });
});

describe('isRootCauseArtifact', () => {
  function makeValidRootCauseData(): RootCauseArtifact {
    return {
      one_line_description: 'Null pointer in handler',
      five_whys: ['Why 1', 'Why 2'],
      reproduction_steps: ['Step 1', 'Step 2'],
    };
  }

  it('returns true for a valid RootCauseArtifact', () => {
    expect(isRootCauseArtifact(makeValidArtifact(makeValidRootCauseData()))).toBe(true);
  });

  it('returns false for non-artifact objects', () => {
    expect(isRootCauseArtifact(null)).toBe(false);
    expect(isRootCauseArtifact({data: makeValidRootCauseData()})).toBe(false);
    expect(isRootCauseArtifact({key: 'k', data: makeValidRootCauseData()})).toBe(false);
  });

  it('returns false when data is null', () => {
    expect(isRootCauseArtifact({key: 'k', reason: 'r', data: null})).toBe(false);
  });

  it('returns false when data has wrong types', () => {
    expect(
      isRootCauseArtifact(
        makeValidArtifact({
          one_line_description: 'ok',
          five_whys: [1, 2],
          reproduction_steps: ['Step 1'],
        })
      )
    ).toBe(false);

    expect(
      isRootCauseArtifact(
        makeValidArtifact({
          one_line_description: 123,
          five_whys: ['Why'],
          reproduction_steps: ['Step'],
        })
      )
    ).toBe(false);
  });
});

describe('isSolutionArtifact', () => {
  function makeValidSolutionData(): SolutionArtifact {
    return {
      one_line_summary: 'Fix the null check',
      steps: [{title: 'Step 1', description: 'Do the thing'}],
    };
  }

  it('returns true for a valid SolutionArtifact', () => {
    expect(isSolutionArtifact(makeValidArtifact(makeValidSolutionData()))).toBe(true);
  });

  it('returns false for non-artifact objects', () => {
    expect(isSolutionArtifact(null)).toBe(false);
    expect(isSolutionArtifact({data: makeValidSolutionData()})).toBe(false);
  });

  it('returns false when data is null', () => {
    expect(isSolutionArtifact({key: 'k', reason: 'r', data: null})).toBe(false);
  });

  it('returns false when steps contains invalid objects', () => {
    expect(
      isSolutionArtifact(
        makeValidArtifact({
          one_line_summary: 'Fix it',
          steps: [{title: 'Missing description'}],
        })
      )
    ).toBe(false);

    expect(
      isSolutionArtifact(
        makeValidArtifact({
          one_line_summary: 'Fix it',
          steps: [{description: 'Missing title'}],
        })
      )
    ).toBe(false);
  });

  it('returns true when steps is an empty array', () => {
    expect(
      isSolutionArtifact(makeValidArtifact({one_line_summary: 'Fix it', steps: []}))
    ).toBe(true);
  });
});

describe('isCodeChangesArtifact', () => {
  function makeValidFilePatch() {
    return {
      repo_name: 'org/repo',
      diff: '--- a/file.py\n+++ b/file.py',
      patch: {
        path: 'file.py',
        added: 1,
        removed: 0,
        hunks: [
          {
            lines: [
              {
                diff_line_no: 1,
                line_type: DiffLineType.ADDED,
                source_line_no: null,
                target_line_no: 1,
                value: '+hello',
              },
            ],
            section_header: '@@ -1,3 +1,4 @@',
            source_length: 3,
            source_start: 1,
            target_length: 4,
            target_start: 1,
          },
        ],
        source_file: 'a/file.py',
        target_file: 'b/file.py',
        type: DiffFileType.MODIFIED,
      },
    };
  }

  it('returns true for a valid file patch array', () => {
    expect(isCodeChangesArtifact([makeValidFilePatch()])).toBe(true);
  });

  it('returns false for an empty array', () => {
    expect(isCodeChangesArtifact([])).toBe(false);
  });

  it('returns false for non-array values', () => {
    expect(isCodeChangesArtifact(null)).toBe(false);
    expect(isCodeChangesArtifact('string')).toBe(false);
    expect(isCodeChangesArtifact({repo_name: 'org/repo'})).toBe(false);
  });

  it('returns false when array contains invalid items', () => {
    expect(isCodeChangesArtifact([{repo_name: 'org/repo'}])).toBe(false);
  });
});

describe('isPullRequestsArtifact', () => {
  function makeValidPR() {
    return {
      repo_name: 'org/repo',
      branch_name: 'fix/bug',
      commit_sha: 'abc123',
      pr_creation_error: null,
      pr_creation_status: 'completed',
      pr_id: 1,
      pr_number: 42,
      pr_url: 'https://github.com/org/repo/pull/42',
      title: 'Fix bug',
    };
  }

  it('returns true for a valid PR state array', () => {
    expect(isPullRequestsArtifact([makeValidPR()])).toBe(true);
  });

  it('accepts a string pr_id', () => {
    expect(isPullRequestsArtifact([{...makeValidPR(), pr_id: 'pr_01abc'}])).toBe(true);
  });

  it('returns false for an empty array', () => {
    expect(isPullRequestsArtifact([])).toBe(false);
  });

  it('returns false for non-array values', () => {
    expect(isPullRequestsArtifact(null)).toBe(false);
    expect(isPullRequestsArtifact('string')).toBe(false);
    expect(isPullRequestsArtifact({repo_name: 'org/repo'})).toBe(false);
  });

  it('returns false when array contains invalid items', () => {
    expect(isPullRequestsArtifact([{not_a: 'pr'}])).toBe(false);
  });
});

describe('isCodingAgentsArtifact', () => {
  function makeValidCodingAgent() {
    return {
      id: 'agent-1',
      name: 'My Agent',
      provider: 'cursor_background_agent',
      started_at: '2026-01-01T00:00:00Z',
      status: 'running',
    };
  }

  it('returns true for a valid coding agent array', () => {
    expect(isCodingAgentsArtifact([makeValidCodingAgent()])).toBe(true);
  });

  it('returns false for an empty array', () => {
    expect(isCodingAgentsArtifact([])).toBe(false);
  });

  it('returns false for non-array values', () => {
    expect(isCodingAgentsArtifact(null)).toBe(false);
    expect(isCodingAgentsArtifact('string')).toBe(false);
    expect(isCodingAgentsArtifact({id: 'agent-1'})).toBe(false);
  });

  it('returns false when array contains invalid items', () => {
    expect(isCodingAgentsArtifact([{not_an: 'agent'}])).toBe(false);
  });
});

describe('collectPatches', () => {
  function makePatch(
    overrides: Partial<ExplorerFilePatch> & {repo_name: string}
  ): ExplorerFilePatch {
    return {
      diff: 'diff content',
      patch: {
        added: 1,
        removed: 0,
        path: 'file.py',
        source_file: 'file.py',
        target_file: 'file.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
      ...overrides,
    };
  }

  it('returns an empty map for empty input', () => {
    expect(collectPatches([])).toEqual(new Map());
  });

  it('returns a single patch grouped by repo', () => {
    const patch = makePatch({repo_name: 'owner/repo'});
    const result = collectPatches([patch]);

    expect(result.size).toBe(1);
    expect(result.get('owner/repo')).toEqual([patch]);
  });

  it('groups multiple patches in the same repo', () => {
    const patch1 = makePatch({
      repo_name: 'owner/repo',
      patch: {
        added: 1,
        removed: 0,
        path: 'a.py',
        source_file: 'a.py',
        target_file: 'a.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });
    const patch2 = makePatch({
      repo_name: 'owner/repo',
      patch: {
        added: 2,
        removed: 1,
        path: 'b.py',
        source_file: 'b.py',
        target_file: 'b.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });

    const result = collectPatches([patch1, patch2]);

    expect(result.size).toBe(1);
    expect(result.get('owner/repo')).toEqual([patch1, patch2]);
  });

  it('separates patches into different repos', () => {
    const patch1 = makePatch({repo_name: 'owner/repo-a'});
    const patch2 = makePatch({repo_name: 'owner/repo-b'});

    const result = collectPatches([patch1, patch2]);

    expect(result.size).toBe(2);
    expect(result.get('owner/repo-a')).toEqual([patch1]);
    expect(result.get('owner/repo-b')).toEqual([patch2]);
  });

  it('deduplicates by file path keeping the last occurrence', () => {
    const patchOld = makePatch({
      repo_name: 'owner/repo',
      diff: 'old diff',
      patch: {
        added: 1,
        removed: 0,
        path: 'file.py',
        source_file: 'file.py',
        target_file: 'file.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });
    const patchNew = makePatch({
      repo_name: 'owner/repo',
      diff: 'new diff',
      patch: {
        added: 3,
        removed: 2,
        path: 'file.py',
        source_file: 'file.py',
        target_file: 'file.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });

    const result = collectPatches([patchOld, patchNew]);

    expect(result.get('owner/repo')).toHaveLength(1);
    expect(result.get('owner/repo')![0]!.diff).toBe('new diff');
  });

  it('filters out no-op patches with zero added and removed', () => {
    const noOpPatch = makePatch({
      repo_name: 'owner/repo',
      patch: {
        added: 0,
        removed: 0,
        path: 'file.py',
        source_file: 'file.py',
        target_file: 'file.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });

    const result = collectPatches([noOpPatch]);

    expect(result.size).toBe(0);
  });

  it('removes repos that have only no-op patches', () => {
    const noOp = makePatch({
      repo_name: 'owner/empty-repo',
      patch: {
        added: 0,
        removed: 0,
        path: 'file.py',
        source_file: 'file.py',
        target_file: 'file.py',
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    });
    const real = makePatch({repo_name: 'owner/real-repo'});

    const result = collectPatches([noOp, real]);

    expect(result.size).toBe(1);
    expect(result.has('owner/empty-repo')).toBe(false);
    expect(result.get('owner/real-repo')).toEqual([real]);
  });
});

describe('getOrderedAutofixSections', () => {
  let blockId = 0;

  function makeBlock(
    overrides: Omit<Partial<Block>, 'message'> & {message?: Partial<Block['message']>}
  ): Block {
    const {message, ...rest} = overrides;
    return {
      id: `block-${blockId++}`,
      timestamp: '2026-01-01T00:00:00Z',
      message: {content: 'hello', role: 'assistant', ...message},
      ...rest,
    };
  }

  function makePatch(repoName: string, path: string, diff = 'diff'): ExplorerFilePatch {
    return {
      repo_name: repoName,
      diff,
      patch: {
        added: 1,
        removed: 0,
        path,
        source_file: path,
        target_file: path,
        type: DiffFileType.MODIFIED,
        hunks: [],
      },
    };
  }

  function makeState(blocks: Block[]): ExplorerAutofixState {
    return {run_id: 1, status: 'completed', updated_at: '2026-01-01T00:00:00Z', blocks};
  }

  it('returns an empty array for null state or no blocks', () => {
    expect(getOrderedAutofixSections(null)).toEqual([]);
    expect(getOrderedAutofixSections(makeState([]))).toEqual([]);
  });

  it('groups blocks into sections at each step marker', () => {
    const sections = getOrderedAutofixSections(
      makeState([
        makeBlock({message: {metadata: {step: 'root_cause'}}}),
        makeBlock({}),
        makeBlock({message: {metadata: {step: 'solution'}}}),
      ])
    );

    expect(sections.map(s => s.step)).toEqual(['root_cause', 'solution']);
    expect(sections[0]!.blocks).toHaveLength(2);
    expect(sections[1]!.blocks).toHaveLength(1);
  });

  it('merges all code_changes blocks into a single section with the cumulative diff', () => {
    const sections = getOrderedAutofixSections(
      makeState([
        makeBlock({
          message: {metadata: {step: 'code_changes'}},
          merged_file_patches: [makePatch('org/repo', 'a.py', 'first diff')],
        }),
        makeBlock({
          message: {metadata: {step: 'code_changes'}},
          merged_file_patches: [makePatch('org/repo', 'b.py', 'second diff')],
        }),
      ])
    );

    // Consecutive code_changes blocks collapse into one section that carries the
    // cumulative patch set merged across all of its blocks.
    expect(sections).toHaveLength(1);
    expect(sections[0]!.step).toBe('code_changes');
    expect(sections[0]!.artifacts).toEqual([
      [
        makePatch('org/repo', 'a.py', 'first diff'),
        makePatch('org/repo', 'b.py', 'second diff'),
      ],
    ]);
  });

  it('folds consecutive pr_iteration blocks into the single code_changes section', () => {
    const sections = getOrderedAutofixSections(
      makeState([
        makeBlock({
          message: {metadata: {step: 'pr_iteration', iteration_index: '1'}},
          merged_file_patches: [makePatch('org/repo', 'a.py')],
        }),
        makeBlock({
          message: {metadata: {step: 'pr_iteration', iteration_index: '2'}},
          merged_file_patches: [makePatch('org/repo', 'b.py')],
        }),
      ])
    );

    // pr_iteration work is folded into the one code_changes section; both
    // iteration blocks and their merged patches live there.
    expect(sections).toHaveLength(1);
    expect(sections[0]!.step).toBe('code_changes');
    expect(sections[0]!.blocks.map(b => b.message.metadata?.iteration_index)).toEqual([
      '1',
      '2',
    ]);
    expect(sections[0]!.artifacts).toEqual([
      [makePatch('org/repo', 'a.py'), makePatch('org/repo', 'b.py')],
    ]);
  });

  it('merges patches for the same file within a section, last write wins', () => {
    const sections = getOrderedAutofixSections(
      makeState([
        makeBlock({
          message: {metadata: {step: 'code_changes'}},
          merged_file_patches: [makePatch('org/repo', 'a.py', 'old')],
        }),
        makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py', 'new')]}),
      ])
    );

    expect(sections).toHaveLength(1);
    expect(sections[0]!.artifacts).toEqual([[makePatch('org/repo', 'a.py', 'new')]]);
  });

  it('does not push an empty patch artifact for a code-change section with no patches', () => {
    const sections = getOrderedAutofixSections(
      makeState([makeBlock({message: {metadata: {step: 'pr_iteration'}}})])
    );

    expect(sections).toHaveLength(1);
    expect(sections[0]!.artifacts).toEqual([]);
  });

  it('appends a synthetic pull_request section from repo_pr_states', () => {
    const prState = {
      repo_name: 'org/repo',
      pr_number: 42,
      pr_url: 'https://github.com/org/repo/pull/42',
      branch_name: 'fix/issue',
      commit_sha: 'abc123',
      pr_creation_error: null,
      pr_creation_status: 'completed',
      pr_id: 1,
      title: 'Fix issue',
    } as const;

    const sections = getOrderedAutofixSections({
      ...makeState([makeBlock({message: {metadata: {step: 'code_changes'}}})]),
      repo_pr_states: {'org/repo': prState},
    });

    expect(sections.map(s => s.step)).toEqual(['code_changes', 'pull_request']);
    const prSection = sections[sections.length - 1]!;
    expect(prSection.status).toBe('completed');
    expect(prSection.artifacts).toEqual([[prState]]);
  });

  it('marks only the section the run stopped in with its failure reason', () => {
    const sections = getOrderedAutofixSections({
      ...makeState([
        makeBlock({message: {metadata: {step: 'root_cause'}}}),
        makeBlock({message: {metadata: {step: 'solution'}}}),
      ]),
      status: 'error',
      failure_reason: 'out_of_credits',
    });

    expect(sections.map(s => [s.status, s.failureReason])).toEqual([
      ['completed', undefined],
      ['error', 'out_of_credits'],
    ]);
    expect(sections.map(isOutOfCreditsSection)).toEqual([false, true]);
  });

  it('does not treat other failures as out of credits', () => {
    const [section] = getOrderedAutofixSections({
      ...makeState([makeBlock({message: {metadata: {step: 'root_cause'}}})]),
      status: 'error',
      failure_reason: 'timeout',
    });

    expect(section!.status).toBe('error');
    expect(isOutOfCreditsSection(section!)).toBe(false);
  });

  it('marks the synthetic pull_request section as processing while a PR is creating', () => {
    const sections = getOrderedAutofixSections({
      ...makeState([makeBlock({message: {metadata: {step: 'code_changes'}}})]),
      repo_pr_states: {
        'org/repo': {repo_name: 'org/repo', pr_creation_status: 'creating'} as any,
      },
    });

    expect(sections[sections.length - 1]!.status).toBe('processing');
  });
  describe('single runs', () => {
    function rootCause(headline: string, cause: string): Artifact {
      return {key: 'single_run_root_cause', reason: 'found', data: {headline, cause}};
    }

    function makeSingleRun(
      blocks: Block[],
      overrides: Partial<ExplorerAutofixState> = {}
    ): ExplorerAutofixState {
      return {...makeState(blocks), feature_id: 'autofix_single_run', ...overrides};
    }

    it('builds root cause and code changes sections', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {role: 'user', metadata: {step: 'single_run'}}}),
          makeBlock({artifacts: [rootCause('H', 'C')]}),
          makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
        ])
      );

      expect(sections.map(s => s.step)).toEqual(['root_cause', 'code_changes']);
      expect(getAutofixArtifactFromSection(sections[0]!)).toEqual(
        expect.objectContaining({
          data: {one_line_description: 'H', cause: 'C', five_whys: []},
        })
      );
    });

    it('keeps single-run sections when a reply carries PR feedback', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {role: 'user', metadata: {step: 'single_run'}}}),
          makeBlock({artifacts: [rootCause('H', 'C')]}),
          makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
          makeBlock({
            message: {
              role: 'user',
              metadata: {step: 'pr_iteration', iteration_index: '1'},
            },
          }),
          makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py', 'diff2')]}),
        ])
      );

      expect(sections.map(s => s.step)).toEqual(['root_cause', 'code_changes']);
      expect(getAutofixArtifactFromSection(sections[0]!)).toEqual(
        expect.objectContaining({
          data: {one_line_description: 'H', cause: 'C', five_whys: []},
        })
      );
    });

    it('reads the root cause the API returns under the root_cause key', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {metadata: {step: 'single_run'}}}),
          makeBlock({
            artifacts: [
              {key: 'root_cause', reason: 'found', data: {headline: 'H', cause: 'C'}},
            ],
          }),
        ])
      );

      expect(getAutofixArtifactFromSection(sections[0]!)).toEqual(
        expect.objectContaining({
          data: {one_line_description: 'H', cause: 'C', five_whys: []},
        })
      );
    });

    it('keeps why the run stopped on the root cause section', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {metadata: {step: 'single_run'}}}),
          makeBlock({
            artifacts: [
              {key: 'stop', reason: 'stop', data: {reason: 'R', suggestion: 'N'}},
            ],
          }),
        ])
      );

      expect(getSingleRunStop(sections[0]!)).toEqual({reason: 'R', suggestion: 'N'});
    });

    it('drops the stop once the run has code changes', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {metadata: {step: 'single_run'}}}),
          makeBlock({
            artifacts: [
              {key: 'stop', reason: 'stop', data: {reason: 'R', suggestion: 'N'}},
            ],
            merged_file_patches: [makePatch('org/repo', 'a.py')],
          }),
        ])
      );

      expect(getSingleRunStop(sections[0]!)).toBeNull();
    });

    it('has only a root cause section without patches', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {metadata: {step: 'single_run'}}}),
          makeBlock({artifacts: [rootCause('H', 'C')]}),
        ])
      );

      expect(sections.map(s => s.step)).toEqual(['root_cause']);
    });

    it('uses the latest root cause', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([
          makeBlock({message: {metadata: {step: 'single_run'}}}),
          makeBlock({artifacts: [rootCause('Old', 'old')]}),
          makeBlock({artifacts: [rootCause('New', 'new')]}),
        ])
      );

      expect(getAutofixArtifactFromSection(sections[0]!)).toEqual(
        expect.objectContaining({
          data: {one_line_description: 'New', cause: 'new', five_whys: []},
        })
      );
    });

    it('keeps root cause processing while the run works without one', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([makeBlock({message: {metadata: {step: 'single_run'}}})], {
          status: 'processing',
        })
      );

      expect(sections.map(s => s.status)).toEqual(['processing']);
    });

    it('keeps root cause processing while the run waits for the user', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([makeBlock({message: {metadata: {step: 'single_run'}}})], {
          status: 'awaiting_user_input',
        })
      );

      expect(sections.map(s => s.status)).toEqual(['processing']);
    });

    it('shows an error when the run failed before a root cause', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun([makeBlock({message: {metadata: {step: 'single_run'}}})], {
          status: 'error',
        })
      );

      expect(sections.map(s => s.status)).toEqual(['error']);
    });

    it('keeps the root cause and shows an error on code changes when the run failed after finding it', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {metadata: {step: 'single_run'}}}),
            makeBlock({artifacts: [rootCause('H', 'C')]}),
          ],
          {status: 'error'}
        )
      );

      expect(sections.map(s => [s.step, s.status])).toEqual([
        ['root_cause', 'completed'],
        ['code_changes', 'error'],
      ]);
      expect(getAutofixArtifactFromSection(sections[0]!)).toEqual(
        expect.objectContaining({
          data: {one_line_description: 'H', cause: 'C', five_whys: []},
        })
      );
    });

    it('shows an error on code changes when the run failed after editing', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {metadata: {step: 'single_run'}}}),
            makeBlock({artifacts: [rootCause('H', 'C')]}),
            makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
          ],
          {status: 'error'}
        )
      );

      expect(sections.map(s => s.status)).toEqual(['completed', 'error']);
    });

    it('marks the section the run stopped in with its failure reason', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {metadata: {step: 'single_run'}}}),
            makeBlock({artifacts: [rootCause('H', 'C')]}),
            makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
          ],
          {status: 'error', failure_reason: 'out_of_credits'}
        )
      );

      expect(sections.map(s => [s.step, s.failureReason])).toEqual([
        ['root_cause', undefined],
        ['code_changes', 'out_of_credits'],
      ]);
    });

    it('keeps code changes completed once a PR exists', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {role: 'user', metadata: {step: 'single_run'}}}),
            makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
            makeBlock({message: {role: 'user', content: 'was this obvious?'}}),
          ],
          {
            status: 'processing',
            repo_pr_states: {
              'org/repo': {repo_name: 'org/repo', pr_creation_status: 'completed'} as any,
            },
          }
        )
      );

      expect(sections.find(s => s.step === 'code_changes')?.status).toBe('completed');
    });

    it('marks code changes processing while writing the first fix', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {role: 'user', metadata: {step: 'single_run'}}}),
            makeBlock({merged_file_patches: [makePatch('org/repo', 'a.py')]}),
          ],
          {status: 'processing'}
        )
      );

      expect(sections.find(s => s.step === 'code_changes')?.status).toBe('processing');
    });

    it('still adds the pull request section', () => {
      const sections = getOrderedAutofixSections(
        makeSingleRun(
          [
            makeBlock({message: {metadata: {step: 'single_run'}}}),
            makeBlock({artifacts: [rootCause('H', 'C')]}),
          ],
          {
            repo_pr_states: {
              'org/repo': {repo_name: 'org/repo', pr_creation_status: 'completed'} as any,
            },
          }
        )
      );

      expect(sections.map(s => s.step)).toEqual(['root_cause', 'pull_request']);
    });
  });
});

describe('isPrIterationBlock', () => {
  function block(metadata?: Record<string, string>): Block {
    return {
      id: 'block-1',
      timestamp: '2026-01-01T00:00:00Z',
      message: {content: 'hello', role: 'assistant', metadata},
    };
  }

  it('is true only for blocks whose step is pr_iteration', () => {
    expect(isPrIterationBlock(block({step: 'pr_iteration'}))).toBe(true);
    expect(isPrIterationBlock(block({step: 'code_changes'}))).toBe(false);
    expect(isPrIterationBlock(block())).toBe(false);
  });
});

describe('isLastStepPrIteration', () => {
  let blockId = 0;
  function block(step?: string): Block {
    return {
      id: `block-${blockId++}`,
      timestamp: '2026-01-01T00:00:00Z',
      message: {content: 'hello', role: 'assistant', metadata: step ? {step} : undefined},
    };
  }
  function state(blocks: Block[]): ExplorerAutofixState {
    return {run_id: 1, status: 'completed', updated_at: '2026-01-01T00:00:00Z', blocks};
  }

  it('is true when the last block carrying a step is pr_iteration', () => {
    expect(
      isLastStepPrIteration(state([block('code_changes'), block('pr_iteration')]))
    ).toBe(true);
  });

  it('ignores trailing step-less blocks when finding the last step', () => {
    expect(
      isLastStepPrIteration(
        state([block('pr_iteration'), block(undefined), block(undefined)])
      )
    ).toBe(true);
  });

  it('is false when the last step is not pr_iteration', () => {
    expect(
      isLastStepPrIteration(state([block('pr_iteration'), block('code_changes')]))
    ).toBe(false);
  });

  it('is false when there are no blocks with a step or no run state', () => {
    expect(isLastStepPrIteration(state([block(undefined)]))).toBe(false);
    expect(isLastStepPrIteration(null)).toBe(false);
  });
});

describe('hideErroredPrIteration', () => {
  let blockId = 0;
  function block(step?: string, feedback?: Record<PropertyKey, unknown>): Block {
    return {
      id: `hide-block-${blockId++}`,
      timestamp: '2026-01-01T00:00:00Z',
      message: {
        content: 'hello',
        role: 'assistant',
        metadata: step
          ? {step, ...(feedback ? {feedback: JSON.stringify(feedback)} : {})}
          : undefined,
      },
    };
  }
  function state(
    blocks: Block[],
    status: ExplorerAutofixState['status']
  ): ExplorerAutofixState {
    return {run_id: 1, status, updated_at: '2026-01-01T00:00:00Z', blocks};
  }

  it('leaves a failed bot-review pr_iteration untouched', () => {
    const blocks = [
      block('code_changes'),
      block('pr_iteration', {
        text: 'coverage dropped',
        source: {type: 'github-pr-review-body', author_is_bot: true, review_id: 1},
      }),
    ];
    const runState = state(blocks, 'error');
    expect(hideErroredPrIteration(runState)).toBe(runState);
  });

  it('leaves a failed manual pr_iteration untouched', () => {
    const blocks = [
      block('code_changes'),
      block('pr_iteration', {text: 'please fix', source: {type: 'user-ui'}}),
      block(undefined),
    ];
    const runState = state(blocks, 'error');
    expect(hideErroredPrIteration(runState)).toBe(runState);
  });

  it('drops a failed automated pr_iteration', () => {
    const blocks = [
      block('code_changes'),
      block('pr_iteration', {
        text: 'CI failed',
        source: {
          type: 'check-suite',
          app_name: 'GitHub Actions',
          event: {
            check_suite: {head_sha: 'abc', id: 1},
            repository: {html_url: 'https://github.com/org/repo'},
          },
        },
      }),
      block(undefined),
    ];
    expect(hideErroredPrIteration(state(blocks, 'error'))).toEqual(
      state([blocks[0]!], 'completed')
    );
  });

  it('keeps an errored iteration whose pull request failed to push', () => {
    const runState = {
      ...state([block('code_changes'), block('pr_iteration')], 'error'),
      repo_pr_states: {
        'org/repo': {
          repo_name: 'org/repo',
          pr_number: 2,
          pr_url: 'https://github.com/org/repo/pull/2',
          pr_creation_status: 'error' as const,
          pr_creation_error: 'remote rejected',
        },
      },
    } as unknown as ExplorerAutofixState;
    expect(hideErroredPrIteration(runState)).toBe(runState);
  });

  it('hides a failed automated iteration whose earlier pull request pushed fine', () => {
    const blocks = [
      block('code_changes'),
      block('pr_iteration', {
        text: 'CI failed',
        source: {
          type: 'check-suite',
          app_name: 'GitHub Actions',
          event: {
            check_suite: {head_sha: 'abc', id: 1},
            repository: {html_url: 'https://github.com/org/repo'},
          },
        },
      }),
    ];
    const runState = {
      ...state(blocks, 'error'),
      repo_pr_states: {
        'org/repo': {
          repo_name: 'org/repo',
          pr_number: 2,
          pr_url: 'https://github.com/org/repo/pull/2',
          pr_creation_status: 'completed' as const,
          pr_creation_error: null,
        },
      },
    } as unknown as ExplorerAutofixState;
    const hidden = hideErroredPrIteration(runState)!;
    expect(hidden.status).toBe('completed');
    expect(hidden.blocks).toEqual([blocks[0]]);
    expect(hidden.repo_pr_states).toEqual(runState.repo_pr_states);
  });

  it('leaves an errored code_changes run untouched', () => {
    const runState = state([block('code_changes'), block(undefined)], 'error');
    expect(hideErroredPrIteration(runState)).toBe(runState);
  });

  it('leaves a pr_iteration that did not error untouched', () => {
    const runState = state([block('code_changes'), block('pr_iteration')], 'completed');
    expect(hideErroredPrIteration(runState)).toBe(runState);
  });

  it('keeps a run whose only step is a failed pr_iteration', () => {
    const runState = state([block('pr_iteration')], 'error');
    expect(hideErroredPrIteration(runState)).toBe(runState);
    expect(hideErroredPrIteration(null)).toBeNull();
  });
});

const GROUP_ID = '123';
const MOCK_GROUP = GroupFixture({id: GROUP_ID});

describe('useExplorerAutofix - polling state', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;

  it('polls for queued feedback without reporting user-initiated processing', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {
        autofix: {
          run_id: 42,
          blocks: [],
          status: 'completed',
          updated_at: '2026-01-01T00:00:00Z',
          queued_feedback: [{text: 'make it blue', source: {type: 'user-ui'}}],
        },
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));
    expect(result.current.isPolling).toBe(true);
    expect(result.current.isProcessing).toBe(false);
  });
});

describe('useExplorerAutofix - startStep', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;

  it('reports a single run start', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {run_id: 776, feature_id: 'autofix_single_run'},
    });
    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));
    const run = await act(() => result.current.startStep('root_cause'));

    expect(run).toEqual({runId: 776, isSingleRun: true});
    expect(mockPostMessage).toHaveBeenCalledWith(
      expect.objectContaining({data: expect.objectContaining({stepOptions: {}})})
    );
  });
});

describe('useExplorerAutofix - createPR', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;

  beforeEach(() => {
    jest.spyOn(toast, 'error').mockClear();
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
  });

  it('sends correct POST request without repoName', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.createPR(42));

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        method: 'POST',
        query: {mode: 'explorer'},
        data: {step: 'open_pr', run_id: 42, referrer: 'api.web'},
      })
    );
  });

  it('includes repo_name when repoName is provided', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.createPR(42, 'org/repo'));

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        method: 'POST',
        query: {mode: 'explorer'},
        data: {step: 'open_pr', run_id: 42, repo_name: 'org/repo', referrer: 'api.web'},
      })
    );
  });

  it('sends sentry_run_id instead of run_id when given a UUID', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.createPR('f00dcafe-0000-0000-0000-000000000000'));

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        method: 'POST',
        query: {mode: 'explorer'},
        data: {
          step: 'open_pr',
          sentry_run_id: 'f00dcafe-0000-0000-0000-000000000000',
          referrer: 'api.web',
        },
      })
    );
  });

  it.each([
    [
      null,
      "Seer couldn't push changes to org/repo#7 because your organization does not have enough credit.",
    ],
    [
      'not_enough_credits',
      "Seer couldn't push changes to org/repo#7 because your organization does not have enough credit.",
    ],
    [
      'daily_cap_exceeded',
      "Seer couldn't push changes to org/repo#7 because your organization hit its daily usage limit.",
    ],
  ] as const)(
    'says a push was refused for credits (denialReason %s) and rechecks credits',
    async (denialReason, message) => {
      const errorSpy = jest.spyOn(toast, 'error');
      const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
      const creditCheck = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/credit-check/`,
        body: {hasEnoughCredits: true},
      });
      MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'GET',
        body: {
          autofix: {
            run_id: 42,
            billing_feature: 1,
            blocks: [],
            status: 'completed',
            updated_at: '2026-01-01T00:00:00Z',
            repo_pr_states: {
              'org/repo': {
                repo_name: 'org/repo',
                branch_name: 'seer/fix',
                commit_sha: 'abc1234',
                pr_creation_status: 'error',
                pr_creation_error: null,
                pr_id: 7,
                pr_number: 7,
                pr_url: 'https://github.com/org/repo/pull/7',
                title: 'Fix',
              },
            },
          },
        },
      });
      MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'POST',
        statusCode: 402,
        body: {
          detail:
            'Your organization does not have enough credit to continue your Autofix run.',
          code: 'seer_out_of_credits',
          denialReason,
        },
      });

      const {result} = renderHookWithProviders(
        () => ({
          autofix: useExplorerAutofix(MOCK_GROUP),
          credits: useSeerCreditCheck('autofix_open_pr'),
        }),
        {organization}
      );
      await waitFor(() => expect(result.current.autofix.runState?.run_id).toBe(42));
      await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(1));

      await expect(
        act(() => result.current.autofix.createPR(42, 'org/repo'))
      ).rejects.toThrow();

      expect(errorSpy).toHaveBeenCalledWith(message);
      await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(2));
    }
  );

  it('shows an error toast and throws on API error', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 500,
      body: {detail: 'Server error'},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await expect(act(() => result.current.createPR(42))).rejects.toThrow();

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Server error');
    });
  });
});

describe('useExplorerAutofix - startStep pr_iteration', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;
  const baseState = {
    run_id: 42,
    billing_feature: 1,
    blocks: [],
    status: 'processing' as const,
    updated_at: '2026-01-01T00:00:00Z',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: baseState},
    });
  });

  it.each([42, 'f00dcafe-0000-0000-0000-000000000000'])(
    'prevents every continuation action for an unattributed run addressed as %s',
    async runId => {
      MockApiClient.clearMockResponses();
      MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'GET',
        body: {
          autofix: {
            ...baseState,
            billing_feature: null,
            sentry_run_id: 'f00dcafe-0000-0000-0000-000000000000',
          },
        },
      });
      const mockPost = MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'POST',
        body: {},
      });

      const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));
      await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

      await act(async () => {
        await result.current.startStep('solution', {runId});
        await result.current.createPR(runId);
        await result.current.triggerCodingAgentHandoff(runId, {
          id: '7',
          name: 'Coding agent',
          provider: 'claude_code',
        });
      });

      expect(mockPost).not.toHaveBeenCalled();
      expect(toast.error).toHaveBeenCalledTimes(3);
      expect(toast.error).toHaveBeenLastCalledWith(
        'Start a new Autofix run to continue.'
      );
    }
  );

  it('refuses continuation when billing attribution is absent', async () => {
    MockApiClient.clearMockResponses();
    const legacyState: ExplorerAutofixState = {
      ...baseState,
      sentry_run_id: 'f00dcafe-0000-0000-0000-000000000000',
    };
    delete legacyState.billing_feature;
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: legacyState},
    });
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {},
    });
    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));
    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

    await act(() => result.current.createPR('f00dcafe-0000-0000-0000-000000000000'));

    expect(mockPost).not.toHaveBeenCalled();
    expect(toast.error).toHaveBeenCalledWith('Start a new Autofix run to continue.');
  });

  it('sends the POST with user_context', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {run_id: 42},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() =>
      result.current.startStep('pr_iteration', {runId: 42, userContext: 'make it blue'})
    );

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        method: 'POST',
        query: {mode: 'explorer'},
        data: {
          step: 'pr_iteration',
          run_id: 42,
          user_context: 'make it blue',
          referrer: 'api.web',
        },
      })
    );
  });

  it('continues via sentry_run_id when given a UUID', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {run_id: 42},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() =>
      result.current.startStep('pr_iteration', {
        runId: 'f00dcafe-0000-0000-0000-000000000000',
        userContext: 'make it blue',
      })
    );

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        method: 'POST',
        query: {mode: 'explorer'},
        data: {
          step: 'pr_iteration',
          sentry_run_id: 'f00dcafe-0000-0000-0000-000000000000',
          user_context: 'make it blue',
          referrer: 'api.web',
        },
      })
    );
  });

  it('awaits the refetch so queued feedback is present once it resolves', async () => {
    MockApiClient.addMockResponse({url: AUTOFIX_URL, method: 'POST', body: {run_id: 42}});

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));
    expect(result.current.runState?.queued_feedback).toBeUndefined();

    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {
        autofix: {
          ...baseState,
          queued_feedback: [{text: 'make it blue', source: {type: 'user-ui'}}],
        },
      },
    });

    await act(() =>
      result.current.startStep('pr_iteration', {runId: 42, userContext: 'make it blue'})
    );

    expect(result.current.runState?.queued_feedback).toHaveLength(1);
  });

  it('refetches the run when feedback is refused for credits', async () => {
    const errorSpy = jest.spyOn(toast, 'error');
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 402,
      body: {
        detail:
          'Your organization does not have enough credit to continue your Autofix run.',
        code: 'seer_out_of_credits',
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));
    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

    // The backend holds the refused feedback on the queue.
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {
        autofix: {
          ...baseState,
          status: 'completed',
          pr_iteration_out_of_credits: {unfinished_action: null, denial_reason: null},
          queued_feedback: [{text: 'make it blue', source: {type: 'user-ui'}}],
        },
      },
    });

    await expect(
      act(() =>
        result.current.startStep('pr_iteration', {runId: 42, userContext: 'make it blue'})
      )
    ).rejects.toThrow();

    expect(errorSpy).toHaveBeenCalledWith(
      "Seer couldn't start on this feedback because your organization does not have enough credit. Seer continues the next time it iterates on the pull request."
    );
    await waitFor(() =>
      expect(result.current.runState?.pr_iteration_out_of_credits).toBeTruthy()
    );
  });
});

describe('useExplorerAutofix - codingAgentErrors', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;
  const integration = {id: '42', name: 'Claude Agent', provider: 'claude_code' as const};

  beforeEach(() => {
    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
  });

  it('accumulates generic failures across multiple launch attempts', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {
        successes: [],
        failures: [{error_message: 'first error', repo_name: 'org/repo'}],
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.triggerCodingAgentHandoff(1, integration));
    await waitFor(() => {
      expect(result.current.codingAgentErrors.map(e => e.message)).toEqual([
        'first error',
      ]);
    });

    MockApiClient.clearMockResponses();
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {
        successes: [],
        failures: [{error_message: 'second error', repo_name: 'org/repo'}],
      },
    });

    await act(() => result.current.triggerCodingAgentHandoff(1, integration));
    await waitFor(() => {
      expect(result.current.codingAgentErrors.map(e => e.message)).toEqual([
        'first error',
        'second error',
      ]);
    });
  });

  it('appends API-level errors (rejected request) to the list', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 500,
      body: {detail: 'boom'},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await expect(
      act(() => result.current.triggerCodingAgentHandoff(1, integration))
    ).rejects.toBeDefined();

    await waitFor(() => {
      expect(result.current.codingAgentErrors.map(e => e.message)).toEqual(['boom']);
    });
  });

  it('sends the legacy run_id for an integer run', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {successes: [], failures: []},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.triggerCodingAgentHandoff(1, integration));

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        data: expect.objectContaining({
          step: 'coding_agent_handoff',
          run_id: 1,
          integration_id: 42,
        }),
      })
    );
    expect(mockPost.mock.calls[0][1].data.sentry_run_id).toBeUndefined();
  });

  it('sends sentry_run_id for a UUID run', async () => {
    const mockPost = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {successes: [], failures: []},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() =>
      result.current.triggerCodingAgentHandoff(
        'f00dcafe-0000-0000-0000-000000000000',
        integration
      )
    );

    expect(mockPost).toHaveBeenCalledWith(
      AUTOFIX_URL,
      expect.objectContaining({
        data: expect.objectContaining({
          step: 'coding_agent_handoff',
          sentry_run_id: 'f00dcafe-0000-0000-0000-000000000000',
          integration_id: 42,
        }),
      })
    );
    expect(mockPost.mock.calls[0][1].data.run_id).toBeUndefined();
  });

  it('dismissCodingAgentError removes the error with the given id', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      body: {
        successes: [],
        failures: [
          {error_message: 'a', repo_name: 'org/repo'},
          {error_message: 'b', repo_name: 'org/repo'},
          {error_message: 'c', repo_name: 'org/repo'},
        ],
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await act(() => result.current.triggerCodingAgentHandoff(1, integration));
    await waitFor(() => {
      expect(result.current.codingAgentErrors.map(e => e.message)).toEqual([
        'a',
        'b',
        'c',
      ]);
    });

    const bId = result.current.codingAgentErrors[1]!.id;
    act(() => result.current.dismissCodingAgentError(bId));
    expect(result.current.codingAgentErrors.map(e => e.message)).toEqual(['a', 'c']);
  });
});

describe('useExplorerAutofix - startStep errors', () => {
  const AUTOFIX_URL = `/organizations/org-slug/issues/${GROUP_ID}/autofix/`;
  const existingRun = {
    run_id: 42,
    billing_feature: 1,
    blocks: [
      {
        id: 'block-1',
        message: {
          role: 'assistant',
          content: 'Here is the root cause',
          metadata: {step: 'root_cause'},
        },
        timestamp: '2026-01-01T00:00:00Z',
        loading: false,
      },
    ],
    status: 'completed' as const,
    updated_at: '2026-01-01T00:00:00Z',
  };

  beforeEach(() => {
    MockApiClient.clearMockResponses();
  });

  it('keeps the existing run and shows an error message when a step fails', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: existingRun},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Something went wrong'},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

    await expect(
      act(() => result.current.startStep('pr_iteration', {runId: 42}))
    ).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith('Something went wrong');
    expect(result.current.runState).toEqual(existingRun);
  });

  it('does not surface a serializer validation error', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: existingRun},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 400,
      body: {userContext: ['Ensure this field has no more than 1000 characters.']},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

    await expect(
      act(() =>
        result.current.startStep('pr_iteration', {
          runId: 42,
          userContext: 'x'.repeat(1001),
        })
      )
    ).rejects.toThrow();

    expect(toast.error).toHaveBeenCalledWith('An error occurred');
    expect(result.current.runState).toEqual(existingRun);
  });

  it('recovers quietly when a step loses the race to a run already in flight', async () => {
    const getMock = MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: existingRun},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 409,
      body: {
        detail: 'A step is already running for this autofix run',
        code: 'run_in_flight',
        run_id: 42,
        sentry_run_id: null,
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));
    getMock.mockClear();

    // Resolves with the live run instead of throwing, so an awaiting caller stays
    // on its success path and does not undo the UI it just put into loading.
    await act(async () => {
      await expect(result.current.startStep('solution', {runId: 42})).resolves.toEqual({
        runId: 42,
        isSingleRun: false,
      });
    });

    expect(toast.error).not.toHaveBeenCalled();
    expect(result.current.runState).toEqual(existingRun);
    // Refetched, so the live run takes the view over.
    expect(getMock).toHaveBeenCalled();
  });

  it('does not replace a missing run with the error state on an in-flight 409', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 409,
      body: {
        detail: 'A step is already running for this autofix run',
        code: 'run_in_flight',
        run_id: 42,
        sentry_run_id: null,
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await act(async () => {
      await expect(result.current.startStep('solution', {runId: 42})).resolves.toEqual({
        runId: 42,
        isSingleRun: false,
      });
    });

    expect(toast.error).not.toHaveBeenCalled();
    expect(result.current.runState?.status).not.toBe('error');
  });

  it('still surfaces the re-run 409, which carries no recovery code', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: existingRun},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 409,
      body: {
        detail: 'Cannot re-run a step after a pull request or coding agent has started',
      },
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.runState?.run_id).toBe(42));

    await act(async () => {
      await expect(
        result.current.startStep('solution', {runId: 42, insertIndex: 0})
      ).rejects.toThrow();
    });

    expect(toast.error).toHaveBeenCalledWith(
      'Cannot re-run a step after a pull request or coding agent has started'
    );
  });

  it.each([
    [
      null,
      "Seer couldn't start on the root cause because your organization does not have enough credit.",
    ],
    [
      'not_enough_credits',
      "Seer couldn't start on the root cause because your organization does not have enough credit.",
    ],
    [
      'daily_cap_exceeded',
      "Seer couldn't start on the root cause because your organization hit its daily usage limit.",
    ],
  ] as const)(
    'says a kickoff was refused for credits (denialReason %s), rechecks credits, and paints no failed run',
    async (denialReason, message) => {
      const errorSpy = jest.spyOn(toast, 'error');
      const organization = OrganizationFixture({features: ['token-billed-seer-enabled']});
      const creditCheck = MockApiClient.addMockResponse({
        url: `/organizations/${organization.slug}/seer/credit-check/`,
        body: {hasEnoughCredits: true},
      });
      MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'GET',
        body: {autofix: null},
      });
      MockApiClient.addMockResponse({
        url: AUTOFIX_URL,
        method: 'POST',
        statusCode: 402,
        body: {
          detail:
            'Your organization does not have enough credit to start an Autofix run.',
          code: 'seer_out_of_credits',
          denialReason,
        },
      });

      const {result} = renderHookWithProviders(
        () => ({
          autofix: useExplorerAutofix(MOCK_GROUP),
          credits: useSeerCreditCheck('autofix_root_cause'),
        }),
        {organization}
      );
      await waitFor(() => expect(result.current.autofix.isLoading).toBe(false));
      await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(1));

      await expect(
        act(() => result.current.autofix.startStep('root_cause'))
      ).rejects.toThrow();

      expect(errorSpy).toHaveBeenCalledWith(message);
      expect(result.current.autofix.runState).toBeNull();
      await waitFor(() => expect(creditCheck).toHaveBeenCalledTimes(2));
    }
  );

  it('falls back to the error state when a kickoff fails with no existing run', async () => {
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'GET',
      body: {autofix: null},
    });
    MockApiClient.addMockResponse({
      url: AUTOFIX_URL,
      method: 'POST',
      statusCode: 400,
      body: {detail: 'Something went wrong'},
    });

    const {result} = renderHookWithProviders(() => useExplorerAutofix(MOCK_GROUP));

    await waitFor(() => expect(result.current.isLoading).toBe(false));

    await expect(act(() => result.current.startStep('root_cause'))).rejects.toThrow();

    await waitFor(() => expect(result.current.runState?.status).toBe('error'));
    expect(result.current.runState?.blocks[0]?.message.content).toBe(
      'Error: Something went wrong'
    );
    expect(toast.error).not.toHaveBeenCalled();
  });
});
