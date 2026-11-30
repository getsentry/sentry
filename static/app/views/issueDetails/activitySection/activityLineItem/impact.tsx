import {Fragment} from 'react';

import {FeatureBadge, Tag} from '@sentry/scraps/badge';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {TimeSince} from 'sentry/components/timeSince';
import {t, tct} from 'sentry/locale';
import {
  GroupActivityType,
  type Group,
  type GroupActivity,
  type GroupActivityImpactAssessment,
} from 'sentry/types/group';
import {getShortEventId} from 'sentry/utils/events';
import {useOrganization} from 'sentry/utils/useOrganization';
import {Timeline} from 'sentry/views/issueDetails/activitySection/timeline';
import {ImpactChip} from 'sentry/views/issueDetails/groupImpact';

import {ActivityLineHeadline} from './layout';
import {ActivityLineMarker} from './marker';

export function isImpactActivity(
  activity: GroupActivity
): activity is GroupActivityImpactAssessment {
  return activity.type === GroupActivityType.IMPACT_ASSESSMENT;
}

export function ActivityLineImpact({
  activity,
  group,
  timestampUnitStyle,
}: {
  activity: GroupActivityImpactAssessment;
  group: Group;
  timestampUnitStyle?: React.ComponentProps<typeof TimeSince>['unitStyle'];
}) {
  const {level, score} = activity.data;
  const assessed = level !== null && score !== null;

  return (
    <Timeline.Item
      marker={<ActivityLineMarker item={activity} />}
      headline={
        <ActivityLineHeadline
          title={assessed ? t('Impact assessed') : t("Impact wasn't assessed")}
          details={
            assessed
              ? tct('as [impact]', {impact: <ImpactChip level={level} score={score} />})
              : undefined
          }
          timestamp={
            <TimeSince date={activity.dateCreated} unitStyle={timestampUnitStyle} />
          }
          leadingItems={<FeatureBadge type="alpha" />}
        />
      }
    >
      <Container paddingTop="sm">
        <Container width="100%" padding="sm md" borderColor="secondary" radius="md">
          <ImpactActivityDetails activity={activity} group={group} />
        </Container>
      </Container>
    </Timeline.Item>
  );
}

function ImpactActivityDetails({
  activity,
  group,
}: {
  activity: GroupActivityImpactAssessment;
  group: Group;
}) {
  const organization = useOrganization();
  const {description, citations, sourceEventId} = activity.data;
  const eventUrl = `/organizations/${organization.slug}/issues/${group.id}/events/${sourceEventId}/`;
  const showCitations = organization.features.includes(
    'seer-impact-assessment-citations'
  );
  return (
    <Stack gap="md" data-test-id="impact-activity-details">
      <Text as="p" density="comfortable">
        {description}
      </Text>
      {showCitations && (
        <Flex gap="xs" wrap="wrap" borderTopColor="secondary" paddingTop="md">
          <Container>
            <Text bold size="xs">
              {t('Citations:')}
            </Text>
          </Container>
          {citations.map((citation, index) => (
            <Tooltip
              key={`${citation.source}:${citation.reference}:${index}`}
              title={
                <Fragment>
                  <Tooltip.Header
                    trailingItems={
                      <Link to={eventUrl}>{getShortEventId(sourceEventId)}</Link>
                    }
                  >
                    <Text size="sm">{t('Source Event')}</Text>
                  </Tooltip.Header>
                  <Text size="sm" align="left">
                    {citation.claim}
                  </Text>
                </Fragment>
              }
            >
              <Tag variant="muted">{citation.source}</Tag>
            </Tooltip>
          ))}
        </Flex>
      )}
    </Stack>
  );
}
