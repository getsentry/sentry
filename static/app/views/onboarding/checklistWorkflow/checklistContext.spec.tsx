import {ProductSolution} from 'sentry/components/onboarding/gettingStartedDoc/types';

import {
  checklistReducer,
  INITIAL_CHECKLIST_STATE,
  type ChecklistAction,
  type ChecklistState,
} from './checklistContext';

const web = {integrationId: '7', identifier: 'example-org/web'};
const api = {integrationId: '7', identifier: 'example-org/api'};

function run(actions: ChecklistAction[], state = INITIAL_CHECKLIST_STATE) {
  return actions.reduce<ChecklistState>(checklistReducer, state);
}

const completed = run([
  {type: 'select-provider', provider: 'github'},
  {type: 'select-repo', repo: web},
  {type: 'select-platform', platform: 'javascript-react'},
  {type: 'submit-products', products: [ProductSolution.ERROR_MONITORING]},
]);

describe('checklistReducer', () => {
  it('moves to the next step on each pick', () => {
    expect(completed).toEqual({
      step: 'install',
      selections: {
        provider: 'github',
        repo: web,
        platform: 'javascript-react',
        products: [ProductSolution.ERROR_MONITORING],
      },
    });
  });

  it('skips the repo step when going on without source control', () => {
    const state = run([{type: 'select-provider', provider: null}]);
    expect(state.step).toBe('framework');
    expect(run([{type: 'back'}], state).step).toBe('scm-provider');
  });

  it('keeps later picks when going back', () => {
    const state = run([{type: 'back'}, {type: 'back'}, {type: 'back'}], completed);
    expect(state.step).toBe('repo');
    expect(state.selections).toEqual(completed.selections);
  });

  it('keeps later picks when the same value is picked again', () => {
    const state = run(
      [
        {type: 'back'},
        {type: 'back'},
        {type: 'select-platform', platform: 'javascript-react'},
      ],
      completed
    );
    expect(state.step).toBe('products');
    expect(state.selections).toEqual(completed.selections);
  });

  it('clears every pick after the one that changed', () => {
    expect(run([{type: 'select-repo', repo: api}], completed).selections).toEqual({
      provider: 'github',
      repo: api,
      platform: null,
      products: null,
    });
    expect(
      run([{type: 'select-platform', platform: 'python'}], completed).selections
    ).toEqual({provider: 'github', repo: web, platform: 'python', products: null});
    expect(
      run([{type: 'select-provider', provider: 'gitlab'}], completed).selections
    ).toEqual({provider: 'gitlab', repo: null, platform: null, products: null});
  });

  it('does not go back past the first step', () => {
    expect(run([{type: 'back'}])).toEqual(INITIAL_CHECKLIST_STATE);
  });
});
