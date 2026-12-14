import {createContext, useContext, useReducer, type ReactNode} from 'react';

import type {PlatformKey} from 'sentry/types/platform';

import type {ChecklistProduct} from './getPlatformProducts';
import type {RepoSelection} from './useChecklistScmData';

export const CHECKLIST_STEPS = [
  'scm-provider',
  'repo',
  'framework',
  'products',
  'install',
] as const;

export type ChecklistStepId = (typeof CHECKLIST_STEPS)[number];

/**
 * The stages the user sees. Steps are the finer screens inside them. Verify has
 * no step yet: it waits for the first event, which this flow does not listen for.
 */
export const CHECKLIST_STAGES = ['connect-code', 'set-up', 'verify'] as const;

export type ChecklistStageId = (typeof CHECKLIST_STAGES)[number];

const STAGE_OF_STEP: Record<ChecklistStepId, ChecklistStageId> = {
  'scm-provider': 'connect-code',
  repo: 'connect-code',
  framework: 'set-up',
  products: 'set-up',
  install: 'set-up',
};

/**
 * A null provider or repo means nothing is picked yet, or that the user went on
 * without one. The current step tells the two apart.
 */
export interface ChecklistSelections {
  platform: PlatformKey | null;
  products: ChecklistProduct[] | null;
  provider: string | null;
  repo: RepoSelection | null;
}

export interface ChecklistState {
  selections: ChecklistSelections;
  step: ChecklistStepId;
}

export type ChecklistAction =
  | {provider: string | null; type: 'select-provider'}
  | {repo: RepoSelection | null; type: 'select-repo'}
  | {platform: PlatformKey; type: 'select-platform'}
  | {products: ChecklistProduct[]; type: 'submit-products'}
  | {type: 'back'};

export const INITIAL_CHECKLIST_STATE: ChecklistState = {
  step: 'scm-provider',
  selections: {provider: null, repo: null, platform: null, products: null},
};

function isSameRepo(a: RepoSelection | null, b: RepoSelection | null) {
  return a?.integrationId === b?.integrationId && a?.identifier === b?.identifier;
}

function previousStep({step, selections}: ChecklistState): ChecklistStepId {
  if (step === 'framework' && selections.provider === null) {
    return 'scm-provider';
  }
  const index = CHECKLIST_STEPS.indexOf(step);
  return CHECKLIST_STEPS[Math.max(index - 1, 0)] ?? 'scm-provider';
}

/**
 * Each pick moves to the next step. Later picks depend on earlier ones (the
 * repo on the provider, the framework on the repo scan, the products on the
 * framework), so changing a pick clears every pick after it. Picking the same
 * value again keeps them, so stepping back to look does not lose anything.
 */
export function checklistReducer(
  state: ChecklistState,
  action: ChecklistAction
): ChecklistState {
  const {selections} = state;
  switch (action.type) {
    case 'select-provider':
      return {
        step: action.provider === null ? 'framework' : 'repo',
        selections:
          action.provider === selections.provider
            ? selections
            : {provider: action.provider, repo: null, platform: null, products: null},
      };
    case 'select-repo':
      return {
        step: 'framework',
        selections: isSameRepo(action.repo, selections.repo)
          ? selections
          : {...selections, repo: action.repo, platform: null, products: null},
      };
    case 'select-platform':
      return {
        step: 'products',
        selections:
          action.platform === selections.platform
            ? selections
            : {...selections, platform: action.platform, products: null},
      };
    case 'submit-products':
      return {step: 'install', selections: {...selections, products: action.products}};
    case 'back':
      return {...state, step: previousStep(state)};
    default:
      return state;
  }
}

interface ChecklistStepContextValue {
  canGoBack: boolean;
  goBack: () => void;
  stage: ChecklistStageId;
  stageCount: number;
  stageNumber: number;
  step: ChecklistStepId;
  stepCount: number;
  stepNumber: number;
}

interface ChecklistSelectionsContextValue {
  selectPlatform: (platform: PlatformKey) => void;
  selectProvider: (provider: string | null) => void;
  selectRepo: (repo: RepoSelection | null) => void;
  selections: ChecklistSelections;
  submitProducts: (products: ChecklistProduct[]) => void;
}

const ChecklistStepContext = createContext<ChecklistStepContextValue | null>(null);
const ChecklistSelectionsContext = createContext<ChecklistSelectionsContextValue | null>(
  null
);

/**
 * The step and the selections live in one reducer because every pick also
 * moves the step. They are split into two contexts so a component that only
 * reads the step does not re-render on every pick, and the other way around.
 */
export function ChecklistProvider({
  children,
  initialState = INITIAL_CHECKLIST_STATE,
}: {
  children: ReactNode;
  initialState?: ChecklistState;
}) {
  const [state, dispatch] = useReducer(checklistReducer, initialState);

  const stepValue: ChecklistStepContextValue = {
    step: state.step,
    stepNumber: CHECKLIST_STEPS.indexOf(state.step) + 1,
    stage: STAGE_OF_STEP[state.step],
    stageNumber: CHECKLIST_STAGES.indexOf(STAGE_OF_STEP[state.step]) + 1,
    stageCount: CHECKLIST_STAGES.length,
    stepCount: CHECKLIST_STEPS.length,
    canGoBack: state.step !== CHECKLIST_STEPS[0],
    goBack: () => dispatch({type: 'back'}),
  };
  const selectionsValue: ChecklistSelectionsContextValue = {
    selections: state.selections,
    selectProvider: provider => dispatch({type: 'select-provider', provider}),
    selectRepo: repo => dispatch({type: 'select-repo', repo}),
    selectPlatform: platform => dispatch({type: 'select-platform', platform}),
    submitProducts: products => dispatch({type: 'submit-products', products}),
  };

  return (
    <ChecklistStepContext value={stepValue}>
      <ChecklistSelectionsContext value={selectionsValue}>
        {children}
      </ChecklistSelectionsContext>
    </ChecklistStepContext>
  );
}

export function useChecklistStep() {
  const context = useContext(ChecklistStepContext);
  if (!context) {
    throw new Error('useChecklistStep must be used inside ChecklistProvider');
  }
  return context;
}

export function useChecklistSelections() {
  const context = useContext(ChecklistSelectionsContext);
  if (!context) {
    throw new Error('useChecklistSelections must be used inside ChecklistProvider');
  }
  return context;
}
