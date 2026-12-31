import {useEffect} from 'react';

import feedbackOnboardingImg from 'sentry-images/spot/feedback-onboarding.svg';

import {Button} from '@sentry/scraps/button';
import {EmptyState} from '@sentry/scraps/emptyState';
import {Image} from '@sentry/scraps/image';
import {Text} from '@sentry/scraps/text';

import {Panel} from 'sentry/components/panels/panel';
import {t} from 'sentry/locale';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

import {useFeedbackOnboardingSidebarPanel} from './useFeedbackOnboarding';

export function FeedbackSetupPanel() {
  const organization = useOrganization();
  const {activateSidebar} = useFeedbackOnboardingSidebarPanel();

  useEffect(() => {
    trackAnalytics('feedback.index-setup-viewed', {organization});
  }, [organization]);

  return (
    <Panel style={{margin: 0}}>
      <EmptyState
        padding="3xl"
        align="center"
        justify="center"
        illustration={
          <Image
            width="auto"
            height={{zero: '150px', lg: '185px'}}
            loading="eager"
            src={feedbackOnboardingImg}
            alt={t(
              'Illustration of a purple character pushing a wheelbarrow filled with feedback speech bubbles'
            )}
          />
        }
        title={
          <Text display="block" size="lg" textWrap="balance">
            {t('Collect Feedback from Users and Agents')}
          </Text>
        }
        description={t(
          'Give your users a way to report those sneaky bugs right from your app. Building an MCP server? Let AI agents report missing or broken tools, too. Get all your feedback in one place, alongside related replays, traces, and errors.'
        )}
        action={
          <Button
            onClick={activateSidebar}
            variant="primary"
            analyticsEventName="Clicked Feedback Onboarding Setup - Feedback Index"
            analyticsEventKey="feedback.index-click-onboarding-setup"
          >
            {t('Set Up Now')}
          </Button>
        }
      />
    </Panel>
  );
}
