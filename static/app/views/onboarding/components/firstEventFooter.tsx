import {useEffect, useState} from 'react';
import styled from '@emotion/styled';
import {IconCheckmark} from '@sentry/icons/checkmark';
import {IconWarning} from '@sentry/icons/warning';
import {useQuery} from '@tanstack/react-query';
import type {Variants} from 'framer-motion';
import {motion} from 'framer-motion';

import {Button, LinkButton} from '@sentry/scraps/button';
import {InfoTip} from '@sentry/scraps/info';
import {Container, Flex, Grid, type GridProps} from '@sentry/scraps/layout';

import {CreateSampleEventButton} from 'sentry/components/onboarding/createSampleEventButton';
import {useOnboardingContext} from 'sentry/components/onboarding/onboardingContext';
import {PeekingBug} from 'sentry/components/peekingBug/peekingBug';
import {frontend} from 'sentry/data/platformCategories';
import {t} from 'sentry/locale';
import {pulsingIndicatorStyles} from 'sentry/styles/pulsingIndicator';
import type {Group} from 'sentry/types/group';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';
import {trackAnalytics} from 'sentry/utils/analytics';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {findFirstIssue} from 'sentry/utils/useEventWaiter';
import {ONBOARDING_ENTER, ONBOARDING_STAGGER} from 'sentry/views/onboarding/animations';

import {GridFooter} from './genericFooter';

// Long enough for a typical SDK install and test run, so the hint shows up for
// users who are stuck rather than ones who are still working through the docs.
const TROUBLESHOOTING_HINT_DELAY_MS = 2 * 60 * 1000;

function useShowTroubleshootingHint(isWaiting: boolean) {
  const [delayElapsed, setDelayElapsed] = useState(false);

  useEffect(() => {
    if (!isWaiting) {
      return;
    }
    const timeout = window.setTimeout(
      () => setDelayElapsed(true),
      TROUBLESHOOTING_HINT_DELAY_MS
    );
    return () => window.clearTimeout(timeout);
  }, [isWaiting]);

  return isWaiting && delayElapsed;
}

// `frontend` also lists Dart and Unity, which do not run in a browser, so ad
// blockers and the devtools console do not apply to them.
function isBrowserPlatform(platform: Project['platform']) {
  return !!platform && platform.startsWith('javascript') && frontend.includes(platform);
}

function getTroubleshootingTip(platform: Project['platform']) {
  return isBrowserPlatform(platform)
    ? t(
        'Not seeing your error? Ad blockers and privacy extensions can block events sent from the browser, so try disabling them for this page. Errors thrown from the browser developer console are not captured; trigger the error from your application code instead.'
      )
    : t(
        'Not seeing your error? Check that your SDK is initialized with the DSN shown above, and that your app keeps running long enough to send the event before it exits. Turning on the SDK debug option logs what it sends.'
      );
}

type FirstEventStatus = 'waiting' | 'received' | 'unavailable';

interface FirstEventFooterProps {
  onClickSetupLater: () => void;
  organization: Organization;
  project: Project;
  /**
   * Sentry stopped checking the project for its first event because it could
   * not load it, for example because it was deleted.
   */
  isProjectUnavailable?: boolean;
  leading?: React.ReactNode;
}

export function FirstEventFooter({
  organization,
  project,
  onClickSetupLater,
  isProjectUnavailable,
  leading,
}: FirstEventFooterProps) {
  const {discardOnboardingSession} = useOnboardingContext();
  const status: FirstEventStatus = project.firstEvent
    ? 'received'
    : isProjectUnavailable
      ? 'unavailable'
      : 'waiting';
  const showTroubleshootingHint = useShowTroubleshootingHint(status === 'waiting');
  const {data: issues} = useQuery({
    ...apiOptions.as<Group[]>()(
      '/projects/$organizationIdOrSlug/$projectIdOrSlug/issues/',
      {
        path: {organizationIdOrSlug: organization.slug, projectIdOrSlug: project.slug},
        staleTime: Infinity,
      }
    ),

    enabled: !!project.firstEvent,
  });

  const firstIssue =
    project.firstEvent && issues ? findFirstIssue(issues, project.firstEvent) : undefined;

  return (
    <GridFooter>
      <Flex align="center">{leading}</Flex>
      <Flex align="center" justify="center">
        {flexProps => (
          <motion.div
            {...flexProps}
            initial="initial"
            animate="animate"
            exit="exit"
            {...ONBOARDING_STAGGER}
          >
            {status === 'received' ? (
              <IconCheckmark variant="success" />
            ) : status === 'unavailable' ? (
              <IconWarning variant="warning" />
            ) : (
              <WaitingIndicator variants={indicatorAnimation} />
            )}
            <AnimatedText status={status} variants={indicatorAnimation}>
              {status === 'received'
                ? t('Error Received')
                : status === 'unavailable'
                  ? t("Can't check for errors")
                  : showTroubleshootingHint
                    ? t('Still waiting for error')
                    : t('Waiting for error')}
            </AnimatedText>
            {status === 'unavailable' || showTroubleshootingHint ? (
              <Container as="span" display="inline-flex" marginLeft="sm">
                <InfoTip
                  size="sm"
                  variant="muted"
                  title={
                    status === 'unavailable'
                      ? t(
                          "Sentry can't load this project. It may have been deleted, or you may no longer have access to it. Reload the page to try again."
                        )
                      : getTroubleshootingTip(project.platform)
                  }
                />
              </Container>
            ) : null}
          </motion.div>
        )}
      </Flex>
      <OnboardingButtonBar>
        {/* if hasn't sent first event, allow leaving without giving up on setup */}
        {project.firstEvent ? null : (
          // Phones lack the width for two actions; the header Skip covers them.
          <Container display={{zero: 'none', xs: 'block'}}>
            <Button variant="transparent" onClick={onClickSetupLater}>
              {t('Set up later')}
            </Button>
          </Container>
        )}
        {status === 'unavailable' ? (
          // A sample error needs the project too, so offer a fresh load instead.
          <Button variant="primary" onClick={() => window.location.reload()}>
            {t('Reload')}
          </Button>
        ) : project.firstEvent ? (
          <PeekingBug>
            <LinkButton
              onClick={event => {
                trackAnalytics('onboarding.scm_take_to_error_clicked', {
                  organization,
                  platform: project.platform,
                });
                // A modified click opens the issue in a new tab and leaves this
                // tab in onboarding, so only a plain click ends the session.
                if (event.metaKey || event.altKey || event.ctrlKey || event.shiftKey) {
                  return;
                }
                discardOnboardingSession();
              }}
              to={
                firstIssue
                  ? `/organizations/${organization.slug}/issues/${firstIssue.id}/?referrer=onboarding-first-event-footer`
                  : `/organizations/${organization.slug}/issues/?project=${project.id}&referrer=onboarding-first-event-footer`
              }
              variant="primary"
            >
              {t('Take me to my error')}
            </LinkButton>
          </PeekingBug>
        ) : (
          <PeekingBug>
            <CreateSampleEventButton
              project={project}
              source="targeted-onboarding"
              variant="primary"
              hasScmOnboarding
            >
              {t('View Sample Error')}
            </CreateSampleEventButton>
          </PeekingBug>
        )}
      </OnboardingButtonBar>
    </GridFooter>
  );
}

function OnboardingButtonBar(props: GridProps) {
  return <Grid flow="column" align="center" gap="xl" justifySelf="end" {...props} />;
}

const AnimatedText = styled(motion.div, {shouldForwardProp: prop => prop !== 'status'})<{
  status: FirstEventStatus;
}>`
  margin-left: ${p => p.theme.space.md};
  font-size: ${p => p.theme.font.size.md};
  color: ${p =>
    p.status === 'received'
      ? p.theme.tokens.content.success
      : p.status === 'unavailable'
        ? p.theme.tokens.content.warning
        : p.theme.colors.pink500};
`;

const indicatorAnimation: Variants = ONBOARDING_ENTER.variants;

const WaitingIndicator = styled(motion.div)`
  ${pulsingIndicatorStyles};
  background-color: ${p => p.theme.colors.pink400};
`;
