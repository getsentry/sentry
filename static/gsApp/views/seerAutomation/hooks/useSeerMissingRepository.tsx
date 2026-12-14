import {useOutletContext} from 'react-router';

type SeerSCMRequiredOutletContext = {missingRepository: boolean};

/**
 * Whether the org has no repository, for pages the repository gate in scmRequired.tsx
 * renders anyway. The gate passes no context when the org has a repository or the gate
 * doesn't apply.
 */
export function useSeerMissingRepository(): boolean {
  return (
    useOutletContext<SeerSCMRequiredOutletContext | undefined>()?.missingRepository ??
    false
  );
}
