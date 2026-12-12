import {Outlet} from 'react-router';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {useParams} from 'sentry/utils/useParams';

import {OnboardingStepId} from './types';

const STEP_IDS = new Set<string>(Object.values(OnboardingStepId));

export default function OnboardingLayout() {
  const {step} = useParams<{step?: string}>();

  // `:step` is user-controlled and unknown values redirect to a valid step, so
  // only known ids become part of the area name.
  const area = step && STEP_IDS.has(step) ? `onboarding.${step}` : 'onboarding';

  return (
    <AnalyticsArea name={area}>
      <Outlet />
    </AnalyticsArea>
  );
}
