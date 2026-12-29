import {useState} from 'react';
import styled from '@emotion/styled';
import {IconClose} from '@sentry/icons/close';

import {LinkButton} from '@sentry/scraps/button';
import {CodeBlock} from '@sentry/scraps/codeBlock';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Stack} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Heading, Text} from '@sentry/scraps/text';

import {usePrompt} from 'sentry/actionCreators/prompts';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Organization} from 'sentry/types/organization';
import {trackAnalytics} from 'sentry/utils/analytics';
import {useOrganization} from 'sentry/utils/useOrganization';

import {getHangProfileData} from './metricKitHangProfileSection';
import {useIsSampleEvent} from './utils';

const FLAMEGRAPH_DOCS_URL =
  'https://docs.sentry.io/platforms/apple/metric-kit/diagnostic-reports/#enable-flame-graph-attachments';

const CODE_TABS = [
  {
    label: 'Swift',
    value: 'swift',
    language: 'swift',
    code: `// Requires sentry-cocoa 9.35.0+
SentrySDK.start { options in
    options.experimental.metrickit.hangReportingMode = .flamegraphAttachment
}`,
  },
  {
    label: 'Objective-C (SentryObjC)',
    value: 'objc',
    language: 'objc',
    code: `// Requires sentry-cocoa 9.35.0+
#import <SentryObjC/SentryObjC.h>

[SentryObjCSDK startWithConfigureOptions:^(SentryObjCOptions *options) {
    options.experimental.metrickit.hangReportingMode =
        SentryObjCMetricKitHangReportingModeFlamegraphAttachment;
}];`,
  },
];

/**
 * In the legacy hang reporting mode, sentry-cocoa sends the MetricKit call
 * tree flattened into the stack trace, with `parentIndex` set on its frames.
 */
export function shouldShowMetricKitHangFlamegraphBanner(
  event: Event,
  organization: Organization
): boolean {
  const mechanism = event.tags?.find(({key}) => key === 'mechanism')?.value;
  return (
    organization.features.includes('event-attachments') &&
    organization.features.includes('flamegraph-attachments') &&
    event.sdk?.name === 'sentry.cocoa' &&
    mechanism === 'mx_hang_diagnostic' &&
    getHangProfileData(event) !== null
  );
}

export function MetricKitHangFlamegraphBanner({projectId}: {projectId: string}) {
  const organization = useOrganization();
  const isSampleEvent = useIsSampleEvent();
  const [codeTab, setCodeTab] = useState(CODE_TABS[0]!.value);

  const {isLoading, isError, isPromptDismissed, dismissPrompt, snoozePrompt} = usePrompt({
    feature: 'issue_metrickit_hang_flamegraph_onboarding',
    organization,
    projectId,
    daysToSnooze: 7,
  });

  if (isSampleEvent || isLoading || isError || isPromptDismissed) {
    return null;
  }

  const activeTab = CODE_TABS.find(tab => tab.value === codeTab) ?? CODE_TABS[0]!;

  return (
    <BannerWrapper>
      <Stack gap="md">
        <Heading as="h4">{t('Try Improved App Hang Reports')}</Heading>
        <Text as="p" style={{maxWidth: 460}}>
          {t(
            'A new reporting mode for MetricKit app hangs gives you a representative stack trace for grouping and a symbolicated flame graph of every sampled call tree. Turn it on in your SDK options. Flame graphs are sent as attachments and count toward your attachment quota.'
          )}
        </Text>
        <CodeBlock
          tabs={CODE_TABS.map(tab => ({label: tab.label, value: tab.value}))}
          selectedTab={codeTab}
          onTabClick={setCodeTab}
          language={activeTab.language}
        >
          {activeTab.code}
        </CodeBlock>
        <LinkButton
          style={{alignSelf: 'flex-start'}}
          href={FLAMEGRAPH_DOCS_URL}
          external
          variant="primary"
          size="sm"
          analyticsEventName="Clicked MetricKit Hang Flamegraph Onboarding CTA"
          analyticsEventKey="issue-details.metrickit-hang-flamegraph-onboarding-cta-clicked"
          analyticsParams={{organization}}
        >
          {t('Learn More')}
        </LinkButton>
      </Stack>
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
              trackAnalytics('issue-details.metrickit-hang-flamegraph-cta-dismiss', {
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
              trackAnalytics('issue-details.metrickit-hang-flamegraph-cta-dismiss', {
                organization,
                type: 'snooze',
              });
            },
          },
        ]}
      />
    </BannerWrapper>
  );
}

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

const CloseDropdownMenu = styled(DropdownMenu)`
  position: absolute;
  display: block;
  top: ${p => p.theme.space.md};
  right: ${p => p.theme.space.md};
  cursor: pointer;
  z-index: 1;
`;
