import {IconLock} from '@sentry/icons/lock';
import {motion} from 'motion/react';

import {Button} from '@sentry/scraps/button';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {ScmIntegrationConnect} from 'sentry/components/onboarding/scm/scmIntegrationConnect';
import {ScmRepositoryAccessInfo} from 'sentry/components/onboarding/scm/scmRepositoryAccessInfo';
import {ScmStepHeader} from 'sentry/components/onboarding/scm/scmStepHeader';
import {ScmStepLayout} from 'sentry/components/onboarding/scm/scmStepLayout';
import {useScmProviders} from 'sentry/components/onboarding/scm/useScmProviders';
import {t} from 'sentry/locale';
import type {Integration, Repository} from 'sentry/types/integrations';

import {ONBOARDING_ENTER} from './animations';
import type {StepProps} from './types';

interface ScmConnectProps {
  // Fired once per user-driven repo change so callers can invalidate state
  // derived from the repo (platform, features, created project). See
  // ScmRepoSelector for why this is separate from onRepositoryChange.
  onClearDerivedState: () => void;
  onComplete: StepProps['onComplete'];
  onIntegrationChange: (integration: Integration | undefined) => void;
  onRepositoryChange: (repo: Repository | undefined) => void;
  selectedIntegration: Integration | undefined;
  selectedRepository: Repository | undefined;
  genBackButton?: StepProps['genBackButton'];
}

export function ScmConnect({
  onClearDerivedState,
  onComplete,
  onIntegrationChange,
  onRepositoryChange,
  selectedIntegration,
  selectedRepository,
  genBackButton,
}: ScmConnectProps) {
  // React Query dedupes with ScmIntegrationConnect's call; only the
  // activeIntegrationExisting fallback is needed here for the footer's
  // analyticsParams and the "commit auto-detected integration on Continue"
  // behavior.
  const {activeIntegrationExisting} = useScmProviders();
  const effectiveIntegration = selectedIntegration ?? activeIntegrationExisting;

  return (
    <Stack>
      <ScmStepLayout>
        <ScmStepHeader
          heading={t('Connect your code')}
          subtitle={t(
            'With your repo linked, Sentry detects your platform, shows you the exact line that caused each error, and more.'
          )}
        />

        <MotionStack gap="xl" width="100%" {...ONBOARDING_ENTER}>
          <ScmIntegrationConnect
            analyticsFlow="onboarding"
            onClearDerivedState={onClearDerivedState}
            onIntegrationChange={onIntegrationChange}
            onRepositoryChange={onRepositoryChange}
            selectedIntegration={selectedIntegration}
            selectedRepository={selectedRepository}
            pillsJustify="center"
          />

          <MotionFlex
            gap="sm"
            align="center"
            justify={effectiveIntegration ? 'start' : 'center'}
          >
            <IconLock size="sm" variant="secondary" locked aria-hidden />
            <Text variant="secondary" size="md" density="comfortable">
              {t('Revoke access any time in settings')}
            </Text>
          </MotionFlex>
        </MotionStack>

        <MotionGrid
          {...ONBOARDING_ENTER}
          columns={{zero: '1fr', md: '1fr 1fr'}}
          gap="2xl"
          width="100%"
          background="secondary"
          borderColor="primary"
          radius="xl"
          padding="xl"
        >
          <ScmRepositoryAccessInfo />
        </MotionGrid>

        <MotionFlex
          {...ONBOARDING_ENTER}
          align="center"
          justify="between"
          gap="md"
          width="100%"
          paddingTop="2xl"
        >
          <Flex align="center">{genBackButton?.()}</Flex>
          <Flex align="center" gap="md" minWidth={0}>
            {/* Skipping is only on offer while nothing is selected: with a repo
                chosen, Continue carries it forward and this would not. */}
            {!selectedRepository && (
              <Button
                analyticsEventKey="onboarding.scm_connect_skip_clicked"
                analyticsEventName="Onboarding: SCM Connect Skip Clicked"
                analyticsParams={{has_integration: !!effectiveIntegration}}
                onClick={() => onComplete()}
                variant="transparent"
                style={{minWidth: 0}}
              >
                <Text ellipsis variant="inherit">
                  {t('Continue without a repo')}
                </Text>
              </Button>
            )}

            <Button
              variant="primary"
              analyticsEventKey="onboarding.scm_connect_continue_clicked"
              analyticsEventName="Onboarding: SCM Connect Continue Clicked"
              analyticsParams={{
                provider: effectiveIntegration?.provider.key ?? '',
                repo: selectedRepository?.name ?? '',
              }}
              onClick={() => {
                if (effectiveIntegration && !selectedIntegration) {
                  onIntegrationChange(effectiveIntegration);
                }
                onComplete();
              }}
              disabled={!selectedRepository?.id}
            >
              {t('Continue')}
            </Button>
          </Flex>
        </MotionFlex>
      </ScmStepLayout>
    </Stack>
  );
}

const MotionFlex = motion.create(Flex);
const MotionStack = motion.create(Stack);
const MotionGrid = motion.create(Grid);
