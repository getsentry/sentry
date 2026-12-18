import {createContext, useContext, useReducer, type ReactNode} from 'react';

import type {PlatformKey} from 'sentry/types/platform';

import type {ChecklistProduct} from './getPlatformProducts';
import type {RepoSelection} from './useChecklistScmData';

export const CHECKLIST_STEPS = [
  'connect-code',
  'framework',
  'products',
  'install',
  'verify',
] as const;

export type ChecklistStepId = (typeof CHECKLIST_STEPS)[number];

/**
 * The stages the user sees. Steps are the finer screens inside them.
 */
export const CHECKLIST_STAGES = ['connect-code', 'set-up', 'verify'] as const;

export type ChecklistStageId = (typeof CHECKLIST_STAGES)[number];

const STAGE_OF_STEP: Record<ChecklistStepId, ChecklistStageId> = {
  'connect-code': 'connect-code',
  framework: 'set-up',
  products: 'set-up',
  install: 'set-up',
  verify: 'verify',
};

/**
 * A null repo means nothing is picked yet, or that the user went on without
 * code. The current step tells the two apart. The provider is the repo's
 * integration's, so it is not stored apart.
 */
/**
 * The SDK's `dataCollection` option. Only JavaScript SDKs have it.
 */
interface ChecklistDataCollection {
  userInfo: boolean;
}

interface ChecklistSelections {
  /**
   * Null until a feature is changed, and for SDKs without the option.
   */
  dataCollection: ChecklistDataCollection | null;
  platform: PlatformKey | null;
  /**
   * Null until a feature is changed: every available feature is on until then.
   */
  products: ChecklistProduct[] | null;
  repo: RepoSelection | null;
}

export interface ChecklistState {
  selections: ChecklistSelections;
  step: ChecklistStepId;
}

export type ChecklistAction =
  | {repo: RepoSelection | null; type: 'select-repo'}
  | {platform: PlatformKey; type: 'select-platform'}
  | {
      dataCollection: ChecklistDataCollection | null;
      products: ChecklistProduct[];
      type: 'set-products';
    }
  | {
      dataCollection: ChecklistDataCollection | null;
      products: ChecklistProduct[];
      type: 'submit-products';
    }
  | {type: 'finish-install'}
  | {type: 'back'};

export const INITIAL_CHECKLIST_STATE: ChecklistState = {
  step: 'connect-code',
  selections: {repo: null, platform: null, products: null, dataCollection: null},
};

function isSameRepo(a: RepoSelection | null, b: RepoSelection | null) {
  return a?.integrationId === b?.integrationId && a?.identifier === b?.identifier;
}

function previousStep(step: ChecklistStepId): ChecklistStepId {
  const index = CHECKLIST_STEPS.indexOf(step);
  return CHECKLIST_STEPS[Math.max(index - 1, 0)] ?? 'connect-code';
}

/**
 * Each pick moves to the next step. Later picks depend on earlier ones (the
 * framework on the repo scan, the products on the framework), so changing a
 * pick clears every pick after it. Picking the same
 * value again keeps them, so stepping back to look does not lose anything.
 */
export function checklistReducer(
  state: ChecklistState,
  action: ChecklistAction
): ChecklistState {
  const {selections} = state;
  switch (action.type) {
    case 'select-repo':
      return {
        step: 'framework',
        selections: isSameRepo(action.repo, selections.repo)
          ? selections
          : {
              ...selections,
              repo: action.repo,
              platform: null,
              products: null,
              dataCollection: null,
            },
      };
    case 'select-platform':
      return {
        step: 'products',
        selections:
          action.platform === selections.platform
            ? selections
            : {
                ...selections,
                platform: action.platform,
                products: null,
                dataCollection: null,
              },
      };
    case 'set-products':
      // Each switch saves as it flips, without leaving the step.
      return {
        ...state,
        selections: {
          ...selections,
          products: action.products,
          dataCollection: action.dataCollection,
        },
      };
    case 'submit-products':
      return {
        step: 'install',
        selections: {
          ...selections,
          products: action.products,
          dataCollection: action.dataCollection,
        },
      };
    case 'finish-install':
      return {...state, step: 'verify'};
    case 'back':
      return {...state, step: previousStep(state.step)};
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
  finishInstall: () => void;
  selectPlatform: (platform: PlatformKey) => void;
  selectRepo: (repo: RepoSelection | null) => void;
  selections: ChecklistSelections;
  setProducts: (
    products: ChecklistProduct[],
    dataCollection: ChecklistDataCollection | null
  ) => void;
  submitProducts: (
    products: ChecklistProduct[],
    dataCollection: ChecklistDataCollection | null
  ) => void;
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
    selectRepo: repo => dispatch({type: 'select-repo', repo}),
    selectPlatform: platform => dispatch({type: 'select-platform', platform}),
    setProducts: (products, dataCollection) =>
      dispatch({type: 'set-products', products, dataCollection}),
    submitProducts: (products, dataCollection) =>
      dispatch({type: 'submit-products', products, dataCollection}),
    finishInstall: () => dispatch({type: 'finish-install'}),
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
