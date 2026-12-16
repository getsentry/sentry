import {Fragment, lazy, Suspense, type ReactNode} from 'react';
import {css, useTheme, type Theme} from '@emotion/react';

import {Button, type ButtonProps} from '@sentry/scraps/button';
import {useModal} from '@sentry/scraps/modal/store';

import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import type {Event} from 'sentry/types/event';
import type {ReplayReader} from 'sentry/utils/replays/replayReader';
import type {HydrationErrorFrame} from 'sentry/utils/replays/types';
import {useOrganization} from 'sentry/utils/useOrganization';

const LazyComparisonModal = lazy(
  () => import('sentry/components/replays/breadcrumbs/replayComparisonModal')
);

interface Props {
  children: ReactNode;
  frameOrEvent: HydrationErrorFrame | Event;
  initialLeftOffsetMs: number;
  initialRightOffsetMs: number;
  replay: ReplayReader;
  surface: string;
  size?: ButtonProps['size'];
}

export function OpenReplayComparisonButton({
  children,
  frameOrEvent,
  initialLeftOffsetMs,
  initialRightOffsetMs,
  replay,
  size,
  surface,
}: Props) {
  const theme = useTheme();
  const {openModal} = useModal();

  const organization = useOrganization();

  return (
    <Button
      role="button"
      size={size}
      analyticsEventKey="replay.hydration-modal.opened"
      analyticsEventName="Hydration Modal Opened"
      analyticsParams={{surface, organization}}
      onClick={event => {
        event.stopPropagation();
        openModal(
          deps => (
            <Suspense
              fallback={
                <Fragment>
                  <deps.Header closeButton>
                    <deps.Header>
                      <h4>{t('Hydration Error')}</h4>
                    </deps.Header>
                  </deps.Header>
                  <deps.Body>
                    <LoadingIndicator />
                  </deps.Body>
                </Fragment>
              }
            >
              <LazyComparisonModal
                replay={replay}
                organization={organization}
                frameOrEvent={frameOrEvent}
                initialLeftOffsetMs={initialLeftOffsetMs}
                initialRightOffsetMs={initialRightOffsetMs}
                {...deps}
              />
            </Suspense>
          ),
          {modalCss: modalCss(theme)}
        );
      }}
    >
      {children}
    </Button>
  );
}

const modalCss = (theme: Theme) => css`
  /* Swap typical modal margin and padding
   * We want a minimal space around the modal (hence, 30px and the xl space)
   * But this space should also be clickable, so it's not the padding.
   */
  margin: 30px ${theme.space.xl} !important;
  padding: 0 !important;
  height: calc(100% - 60px);
  width: calc(100% - 2 * ${theme.space.xl});
  display: flex;
  & > * {
    flex-grow: 1;
    display: grid;
    grid-template-rows: max-content 1fr;
  }
`;
