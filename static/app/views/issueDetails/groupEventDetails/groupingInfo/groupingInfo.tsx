import {Fragment, useState} from 'react';
import styled from '@emotion/styled';

import {Flex} from '@sentry/scraps/layout';
import {SegmentedControl} from '@sentry/scraps/segmentedControl';

import {FeedbackButton} from 'sentry/components/feedbackButton/feedbackButton';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';

import {GroupInfoSummary} from './groupingSummary';
import {GroupingVariant} from './groupingVariant';
import {useEventGroupingInfo} from './useEventGroupingInfo';

interface GroupingInfoProps {
  event: Event;
  group: Group | undefined;
  projectSlug: string;
  showGroupingConfig: boolean;
}

// oxlint-disable-next-line @sentry/no-default-exports-outside-routes -- Existing lazy import outside routes.
export default function GroupingInfo({
  event,
  projectSlug,
  showGroupingConfig,
  group,
}: GroupingInfoProps) {
  const [showNonContributing, setShowNonContributing] = useState(false);

  const {groupInfo, isPending, isError} = useEventGroupingInfo({
    event,
    group,
    projectSlug,
  });

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (isError) {
    return <LoadingError message={t('Failed to fetch grouping info.')} />;
  }

  const variants = groupInfo?.variants
    ? Object.values(groupInfo.variants).sort((a, b) => {
        // Sort contributing variants before non-contributing ones
        if (a.contributes && !b.contributes) {
          return -1;
        }
        if (b.contributes && !a.contributes) {
          return 1;
        }

        // Sort by description alphabetically
        const descA = a.description?.toLowerCase() ?? '';
        const descB = b.description?.toLowerCase() ?? '';
        return descA.localeCompare(descB);
      })
    : [];

  const feedbackComponent = (
    <FeedbackButton
      variant="secondary"
      size="xs"
      feedbackOptions={{
        messagePlaceholder: t(
          'Is the grouping too eager, too specific, or is something else wrong?'
        ),
        tags: {'feedback.source': 'grouping', featureName: 'grouping'},
      }}
    />
  );

  return (
    <Fragment>
      <Flex justify="between" marginBottom="2xs" gap="md">
        <GroupInfoSummary groupInfo={groupInfo} showGroupingConfig={showGroupingConfig} />
        {feedbackComponent}
      </Flex>
      <ToggleContainer>
        <SegmentedControl
          aria-label={t('Filter by contribution')}
          size="xs"
          value={showNonContributing ? 'all' : 'relevant'}
          onChange={key => setShowNonContributing(key === 'all')}
        >
          <SegmentedControl.Item key="relevant">
            {t('Contributing Values')}
          </SegmentedControl.Item>
          <SegmentedControl.Item key="all">{t('All Values')}</SegmentedControl.Item>
        </SegmentedControl>
      </ToggleContainer>
      {variants
        .filter(variant => variant.contributes || showNonContributing)
        .map((variant, index, filteredVariants) => (
          <Fragment key={variant.key}>
            <GroupingVariant
              event={event}
              variant={variant}
              showNonContributing={showNonContributing}
            />
            {index < filteredVariants.length - 1 && <VariantDivider />}
          </Fragment>
        ))}
    </Fragment>
  );
}

const ToggleContainer = styled(Flex)`
  justify-content: flex-start;
  padding-bottom: ${p => p.theme.space.lg};
`;

const VariantDivider = styled('hr')`
  padding-top: ${p => p.theme.space.md};
  border-top: 1px solid ${p => p.theme.tokens.border.primary};
`;
