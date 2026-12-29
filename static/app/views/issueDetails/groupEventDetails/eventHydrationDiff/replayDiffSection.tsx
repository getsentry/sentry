import {lazy} from 'react';
import styled from '@emotion/styled';

import {NegativeSpaceContainer} from 'sentry/components/container/negativeSpaceContainer';
import {ErrorBoundary} from 'sentry/components/errorBoundary';
import {REPLAY_LOADING_HEIGHT} from 'sentry/components/events/eventReplay/constants';
import {LazyLoad} from 'sentry/components/lazyLoad';
import {LazyRender} from 'sentry/components/lazyRender';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {Group} from 'sentry/types/group';
import {useOrganization} from 'sentry/utils/useOrganization';
import {SectionKey} from 'sentry/views/issueDetails/context';
import {SectionDivider, FoldSection} from 'sentry/views/issueDetails/foldSection';

interface Props {
  event: Event;
  group: Group | undefined;
  replayId: string;
}

const ReplayDiffContent = lazy(() => import('./replayDiffContent'));

export function ReplayDiffSection({event, group, replayId}: Props) {
  const organization = useOrganization();

  return (
    <ErrorBoundary mini>
      <LazyRender containerHeight={448}>
        <LazyLoad
          event={event}
          group={group}
          orgSlug={organization.slug}
          replaySlug={replayId}
          LazyComponent={ReplayDiffContent}
          loadingFallback={
            <FoldSection
              sectionKey={SectionKey.HYDRATION_DIFF}
              title={t('Hydration Error Diff')}
            >
              <StyledNegativeSpaceContainer data-test-id="replay-diff-loading-placeholder">
                <LoadingIndicator />
              </StyledNegativeSpaceContainer>
            </FoldSection>
          }
        />
      </LazyRender>
      {/* We have to manually add a section divider since LazyRender puts the section in a wrapper */}
      <SectionDivider orientation="horizontal" />
    </ErrorBoundary>
  );
}

const StyledNegativeSpaceContainer = styled(NegativeSpaceContainer)`
  height: ${REPLAY_LOADING_HEIGHT}px;
  margin-bottom: ${p => p.theme.space.xl};
`;
