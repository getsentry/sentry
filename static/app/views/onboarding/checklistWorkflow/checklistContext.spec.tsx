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
  {type: 'select-repo', repo: web},
  {type: 'select-platform', platform: 'javascript-react'},
  {
    type: 'submit-products',
    products: [ProductSolution.ERROR_MONITORING],
    dataCollection: {userInfo: false},
  },
]);

describe('checklistReducer', () => {
  it('saves features without leaving the step, and moves on when they are submitted', () => {
    const onFeatures = run([
      {type: 'select-repo', repo: web},
      {type: 'select-platform', platform: 'javascript-react'},
    ]);
    const changed = run(
      [
        {
          type: 'set-products',
          products: [ProductSolution.ERROR_MONITORING],
          dataCollection: {userInfo: false},
        },
      ],
      onFeatures
    );
    expect(changed).toEqual({
      step: 'products',
      selections: {
        ...onFeatures.selections,
        products: [ProductSolution.ERROR_MONITORING],
        dataCollection: {userInfo: false},
      },
    });
  });

  it('moves to the next step on each pick', () => {
    expect(completed).toEqual({
      step: 'install',
      selections: {
        repo: web,
        platform: 'javascript-react',
        products: [ProductSolution.ERROR_MONITORING],
        dataCollection: {userInfo: false},
      },
    });
  });

  it('moves on without code, and back to connecting code', () => {
    const state = run([{type: 'select-repo', repo: null}]);
    expect(state).toEqual({
      step: 'framework',
      selections: {repo: null, platform: null, products: null, dataCollection: null},
    });
    expect(run([{type: 'back'}], state).step).toBe('connect-code');
  });

  it('keeps later picks when going back', () => {
    const state = run([{type: 'back'}, {type: 'back'}, {type: 'back'}], completed);
    expect(state.step).toBe('connect-code');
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
      repo: api,
      platform: null,
      products: null,
      dataCollection: null,
    });
    expect(run([{type: 'select-repo', repo: null}], completed).selections).toEqual({
      repo: null,
      platform: null,
      products: null,
      dataCollection: null,
    });
    expect(
      run([{type: 'select-platform', platform: 'python'}], completed).selections
    ).toEqual({repo: web, platform: 'python', products: null, dataCollection: null});
  });

  it('does not go back past the first step', () => {
    expect(run([{type: 'back'}])).toEqual(INITIAL_CHECKLIST_STATE);
  });
});
