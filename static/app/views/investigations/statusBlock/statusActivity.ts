import type {InvestigationToolActivity} from 'sentry/views/investigations/types';

/** The agent's reasoning, placed between the calls in a running status block. */
export type SeerStatusThought = {id: string; kind: 'thought'; text: string};

/** What a running status block lists: a phase's calls and the reasoning between them. */
export type SeerStatusActivity = InvestigationToolActivity | SeerStatusThought;

export function isThought(activity: SeerStatusActivity): activity is SeerStatusThought {
  return 'text' in activity;
}

export function isCall(
  activity: SeerStatusActivity
): activity is InvestigationToolActivity {
  return !isThought(activity);
}
