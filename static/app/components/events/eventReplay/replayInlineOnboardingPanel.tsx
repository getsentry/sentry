import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import replayInlineOnboarding from 'sentry-images/spot/replay-inline-onboarding-v2.svg';

import {Button} from '@sentry/scraps/button';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Flex, Container} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {usePrompt} from 'sentry/actionCreators/prompts';
import {FoldSection} from 'sentry/components/foldSection/foldSection';
import {SectionKey} from 'sentry/components/foldSection/sectionKey';
import {otherPlatform, allPlatforms as platforms} from 'sentry/data/platforms';
import {t, tct} from 'sentry/locale';
import type {PlatformKey} from 'sentry/types/platform';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useReplayOnboardingSidebarPanel} from 'sentry/utils/replays/hooks/useReplayOnboarding';
import {useOrganization} from 'sentry/utils/useOrganization';

type OnboardingCTAProps = {platform: PlatformKey; projectId: string};

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function ReplayInlineOnboardingPanel({
  platform,
  projectId,
}: OnboardingCTAProps) {
  const organization = useOrganization();
  const {activateSidebar} = useReplayOnboardingSidebarPanel();

  const platformKey = platforms.find(p => p.id === platform) ?? otherPlatform;
  const platformName = platformKey === otherPlatform ? '' : platformKey.name;

  const {isLoading, isError, isPromptDismissed, dismissPrompt, snoozePrompt} = usePrompt({
    feature: 'issue_replay_inline_onboarding',
    organization,
    projectId,
    daysToSnooze: 7,
  });

  if (isLoading || isError || isPromptDismissed) {
    return null;
  }

  return (
    <FoldSection sectionKey={SectionKey.REPLAY} title={t('Session Replay')}>
      <BannerWrapper>
        <div>
          <BannerTitle>
            {tct('Set up your [platform] app with Session Replay', {
              platform: <PurpleText>{platformName}</PurpleText>,
            })}
          </BannerTitle>
          <Container marginBottom="lg" maxWidth="340px">
            {t('Watch the errors and latency issues your users face')}
          </Container>
          <Flex gap="md">
            <Button
              analyticsEventName="Clicked Replay Onboarding CTA Set Up Button in Issue Details"
              analyticsEventKey="issue_details.replay-onboarding-cta-set-up-button-clicked"
              analyticsParams={{platform}}
              onClick={() => activateSidebar(projectId)}
            >
              {t('Set Up Now')}
            </Button>
          </Flex>
        </div>
        <Container display={{zero: 'none', xl: 'block'}}>
          <Background image={replayInlineOnboarding} />
        </Container>
        <CloseDropdownMenu
          position="bottom-end"
          trigger={triggerProps => (
            <OverlayTrigger.IconButton
              {...triggerProps}
              variant="transparent"
              icon={<IconClose variant="muted" />}
              aria-label={t('Close')}
            />
          )}
          size="xs"
          items={[
            {
              key: 'dismiss',
              label: t('Dismiss'),
              onAction: () => {
                dismissPrompt();
                trackAnalytics('issue-details.replay-cta-dismiss', {
                  organization,
                  type: 'dismiss',
                });
              },
            },
            {
              key: 'snooze',
              label: t('Snooze'),
              onAction: () => {
                snoozePrompt();
                trackAnalytics('issue-details.replay-cta-dismiss', {
                  organization,
                  type: 'snooze',
                });
              },
            },
          ]}
        />
      </BannerWrapper>
    </FoldSection>
  );
}

const PurpleText = styled('span')`
  color: ${p => p.theme.tokens.content.accent};
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const BannerWrapper = styled('div')`
  position: relative;
  border: 1px solid ${p => p.theme.tokens.border.primary};
  border-radius: ${p => p.theme.radius.md};
  padding: ${p => p.theme.space.xl};
  margin: ${p => p.theme.space.md} 0;
  background: linear-gradient(
    90deg,
    color-mix(in srgb, ${p => p.theme.tokens.background.secondary} 0%, transparent) 0%,
    ${p => p.theme.tokens.background.secondary} 70%,
    ${p => p.theme.tokens.background.secondary} 100%
  );
`;

const BannerTitle = styled('div')`
  font-size: ${p => p.theme.font.size.xl};
  margin-bottom: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.medium};
`;

const CloseDropdownMenu = styled(DropdownMenu)`
  position: absolute;
  display: block;
  top: ${p => p.theme.space.md};
  right: ${p => p.theme.space.md};
  color: ${p => p.theme.colors.white};
  cursor: pointer;
  z-index: 1;
`;

const Background = styled('div')<{image: string}>`
  display: flex;
  justify-self: flex-end;
  position: absolute;
  top: 0px;
  right: 25px;
  height: 100%;
  width: 100%;
  max-width: 250px;
  background-image: url(${p => p.image});
  background-repeat: no-repeat;
  background-size: contain;
`;
