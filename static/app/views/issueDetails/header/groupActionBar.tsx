import styled from '@emotion/styled';
// eslint-disable-next-line no-restricted-imports
import color from 'color';

import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {resolveTheme} from '@sentry/scraps/theme';

import {AnalyticsArea} from 'sentry/components/analyticsArea';
import {ImpactBadge} from 'sentry/components/issues/impact/impactBadge';
import {useAssessedImpact} from 'sentry/components/issues/impact/utils';
import {TourElement} from 'sentry/components/tours/components';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import type {Project} from 'sentry/types/project';
import {GroupActions} from 'sentry/views/issueDetails/actions/index';
import {GroupPriority} from 'sentry/views/issueDetails/groupPriority';
import {
  IssueDetailsTour,
  IssueDetailsTourContext,
} from 'sentry/views/issueDetails/issueDetailsTour';

import {GroupHeaderAssigneeSelector} from './assigneeSelector';

interface GroupActionBarProps {
  event: Event | null;
  group: Group;
  project: Project;
}

export function GroupActionBar({event, group, project}: GroupActionBarProps) {
  const isComplete = group.status === 'resolved' || group.status === 'ignored';
  const impact = useAssessedImpact(group);

  return (
    <TourElement<IssueDetailsTour>
      tourContext={IssueDetailsTourContext}
      id={IssueDetailsTour.WORKFLOWS}
      title={t('Take action')}
      description={t(
        "Now that you've learned about this issue, it's time to assign an owner, update priority, and take additional actions."
      )}
      position="bottom-end"
    >
      {tourProps => (
        <div {...tourProps}>
          <ActionBar
            justify="between"
            gap="md"
            wrap="wrap"
            paddingTop="md"
            paddingBottom="md"
            borderBottomColor="primary"
            position="relative"
            background={isComplete ? undefined : 'primary'}
            role="banner"
          >
            <GroupActions group={group} project={project} event={event} showMerge />
            <Flex justify={{zero: 'start', '4xl': 'end'}} gap="0 xl" wrap="wrap">
              <Flex align="center" gap="xs">
                <Text variant="muted">{t('Priority')}</Text>
                <GroupPriority group={group} />
              </Flex>
              {impact && (
                <Flex align="center" gap="xs">
                  <Text variant="muted">{t('Impact')}</Text>
                  <ImpactBadge impact={impact} group={group} hovercard />
                </Flex>
              )}
              <Flex align="center" gap="xs">
                <Text variant="muted">{t('Assignee')}</Text>
                <AnalyticsArea name="issue_details">
                  <GroupHeaderAssigneeSelector
                    group={group}
                    project={project}
                    event={event}
                  />
                </AnalyticsArea>
              </Flex>
            </Flex>
          </ActionBar>
        </div>
      )}
    </TourElement>
  );
}

const ActionBar = styled(Flex)`
  /* Run under the notch, like the EntityHeader above. */
  margin-left: calc(-1 * var(--page-inset-left, 0px));
  margin-right: calc(-1 * var(--page-inset-right, 0px));
  padding-left: calc(
    var(--issue-details-inset, ${p => p.theme.space['2xl']}) + var(--page-inset-left, 0px)
  );
  padding-right: calc(
    var(--issue-details-inset, ${p => p.theme.space['2xl']}) +
      var(--page-inset-right, 0px)
  );
  transition: background 0.3s ease-in-out;

  &:before {
    z-index: -1;
    position: absolute;
    inset: 0;
    content: '';
    background: linear-gradient(
      to right,
      ${p => p.theme.tokens.background.primary},
      ${p => color(resolveTheme(p.theme).tokens.content.success).lighten(0.5).alpha(0.15).string()}
    );
  }
`;
