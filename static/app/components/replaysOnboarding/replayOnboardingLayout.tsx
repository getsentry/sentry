import {useMemo, useState} from 'react';
import styled from '@emotion/styled';
import {useStore} from 'zustand';
import {useShallow} from 'zustand/react/shallow';

import {Stack} from '@sentry/scraps/layout';

import {AuthTokenGeneratorProvider} from 'sentry/components/onboarding/gettingStartedDoc/authTokenGenerator';
import {OnboardingCopyMarkdownButton} from 'sentry/components/onboarding/gettingStartedDoc/onboardingCopyMarkdownButton';
import type {OnboardingLayoutProps} from 'sentry/components/onboarding/gettingStartedDoc/onboardingLayout';
import {TabSelectionScope} from 'sentry/components/onboarding/gettingStartedDoc/selectedCodeTabContext';
import {Step} from 'sentry/components/onboarding/gettingStartedDoc/step';
import type {DocsParams} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {StepType} from 'sentry/components/onboarding/gettingStartedDoc/types';
import {useSourcePackageRegistries} from 'sentry/components/onboarding/gettingStartedDoc/useSourcePackageRegistries';
import {useUrlPlatformOptions} from 'sentry/components/onboarding/platformOptionsControl';
import {ConfigStore} from 'sentry/stores/configStore';
import {useReplaySampleRates} from 'sentry/utils/replays/useReplaySampleRates';
import {useApi} from 'sentry/utils/useApi';
import {useOrganization} from 'sentry/utils/useOrganization';

import {ReplayConfigToggle} from './replayConfigToggle';

export function ReplayOnboardingLayout({
  docsConfig,
  dsn,
  platformKey,
  project,
  docsFlow,
  projectKeyId,
  configType = 'onboarding',
  hideMaskBlockToggles,
}: OnboardingLayoutProps & {hideMaskBlockToggles?: boolean}) {
  const api = useApi();
  const organization = useOrganization();
  const replaySampleRates = useReplaySampleRates();
  const {isPending: isLoadingRegistry, data: registryData} =
    useSourcePackageRegistries(organization);
  const selectedOptions = useUrlPlatformOptions(docsConfig.platformOptions);
  const [mask, setMask] = useState(true);
  const [block, setBlock] = useState(true);
  const {isSelfHosted, urlPrefix} = useStore(
    ConfigStore,
    useShallow(state => ({isSelfHosted: state.isSelfHosted, urlPrefix: state.urlPrefix}))
  );

  const {introduction, steps} = useMemo(() => {
    const doc = docsConfig[configType] ?? docsConfig.onboarding;

    const docParams: DocsParams<any> = {
      api,
      projectKeyId,
      dsn,
      organization,
      platformKey,
      project,
      isLogsSelected: false,
      isFeedbackSelected: false,
      isMetricsSelected: false,
      isPerformanceSelected: false,
      isProfilingSelected: false,
      isReplaySelected: true,
      sourcePackageRegistries: {isLoading: isLoadingRegistry, data: registryData},
      platformOptions: selectedOptions,
      docsFlow,
      replayOptions: {mask, block},
      replaySampleRates,
      isSelfHosted,
      urlPrefix,
    };

    return {
      introduction: doc.introduction?.(docParams),
      steps: [
        ...doc.install(docParams),
        ...doc.configure(docParams),
        ...doc.verify(docParams),
      ],
      nextSteps: doc.nextSteps?.(docParams) || [],
    };
  }, [
    docsConfig,
    dsn,
    isLoadingRegistry,
    docsFlow,
    organization,
    platformKey,
    project,
    registryData,
    selectedOptions,
    configType,
    mask,
    block,
    urlPrefix,
    isSelfHosted,
    api,
    projectKeyId,
    replaySampleRates,
  ]);

  const replayConfigToggle = (
    <ReplayConfigToggle
      blockToggle={block}
      maskToggle={mask}
      onBlockToggle={() => setBlock(!block)}
      onMaskToggle={() => setMask(!mask)}
    />
  );

  // TODO(aknaus): Move inserting the toggle into the docs definitions
  // once the content blocks migration is done. This logic here is very brittle.
  const transformedSteps = steps.map(step => {
    if (step.type !== StepType.CONFIGURE || hideMaskBlockToggles) {
      return step;
    }

    if (step.content) {
      const codeIndex = step.content?.findIndex(b => b.type === 'code');
      if (codeIndex === -1) {
        return step;
      }
      const newContent = [...step.content];
      if (codeIndex !== undefined) {
        newContent.splice(codeIndex, 0, {
          type: 'custom',
          bottomMargin: false,
          content: replayConfigToggle,
        });
      }
      return {...step, content: newContent};
    }

    return {...step, codeHeader: replayConfigToggle};
  });

  return (
    <AuthTokenGeneratorProvider projectSlug={project.slug}>
      <TabSelectionScope>
        <Wrapper>
          {introduction && <Stack margin="0 0 xl 0">{introduction}</Stack>}
          <Stack gap="lg">
            {transformedSteps.map((step, index) => (
              <Step
                key={step.title ?? step.type}
                stepIndex={index}
                {...step}
                trailingItems={
                  index === 0 ? (
                    <OnboardingCopyMarkdownButton
                      borderless
                      steps={transformedSteps}
                      source="replay_onboarding"
                    />
                  ) : undefined
                }
              />
            ))}
          </Stack>
        </Wrapper>
      </TabSelectionScope>
    </AuthTokenGeneratorProvider>
  );
}

const Wrapper = styled('div')`
  h4 {
    margin-bottom: 0.5em;
  }
  && {
    p {
      margin-bottom: 0;
    }
    h5 {
      margin-bottom: 0;
    }
  }
`;
