import type {PlatformKey} from 'sentry/types/platform';
import {PreprodOnboardingPanel} from 'sentry/views/preprod/components/preprodOnboardingPanel';

interface PreprodOnboardingProps {
  projectPlatform: PlatformKey | null;
}

export function PreprodOnboarding({projectPlatform}: PreprodOnboardingProps) {
  return <PreprodOnboardingPanel platform={projectPlatform} />;
}
