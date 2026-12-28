import type React from 'react';
import {Fragment, useEffect, useState} from 'react';

import {BottomSheet} from '@sentry/scraps/bottomSheet';
import {Container, Flex, Stack, useResponsivePropValue} from '@sentry/scraps/layout';
import {SplitPanel} from '@sentry/scraps/splitPanel';

import {t} from 'sentry/locale';
import {useDimensions} from 'sentry/utils/useDimensions';
import {useLocalStorageState} from 'sentry/utils/useLocalStorageState';

const LEFT_PANEL_MIN = 400;
const RIGHT_PANEL_MIN = 400;
const DIVIDER_WIDTH = 1;
const DEFAULT_STORAGE_KEY = 'conversation-split-size';

const CONTENT_MIN_WIDTH = 400;
const DETAIL_MIN_WIDTH = 400;
const MAX_CONTENT_WIDTH = 2000;
const SPLIT_LAYOUT_STORAGE_KEY = 'conversation-split-layout-size';

/**
 * Resizable two-column layout for conversation views.
 * Left panel holds messages/spans, right panel holds span details.
 * Uses SplitPanel for drag-to-resize with persisted size.
 */
export function ConversationSplitLayout({
  left,
  right,
  sizeStorageKey = DEFAULT_STORAGE_KEY,
}: {
  left: React.ReactNode;
  right: React.ReactNode;
  sizeStorageKey?: string;
}) {
  const {ref: measureRef, width} = useDimensions();

  // Wait for the container to be measured before mounting the SplitPanel.
  // useLocalStorageState captures its default on first mount, so we need
  // width > 0 to compute a sensible half-width default for fresh visits.
  return (
    <Flex ref={measureRef} flex="1" minHeight="0" overflow="hidden">
      {width > 0 ? (
        <MeasuredSplitPanel width={width} sizeStorageKey={sizeStorageKey}>
          {{left, right}}
        </MeasuredSplitPanel>
      ) : null}
    </Flex>
  );
}

function MeasuredSplitPanel({
  children: {left, right},
  sizeStorageKey,
  width,
}: {
  children: {left: React.ReactNode; right: React.ReactNode};
  sizeStorageKey: string;
  width: number;
}) {
  // The sized pane's max is derived inside SplitPanel from `fillMinSize`, so we
  // only need a sensible half-width default here.
  const defaultLeft = Math.max(LEFT_PANEL_MIN, (width - DIVIDER_WIDTH) * 0.5);

  const [storedSize, setStoredSize] = useLocalStorageState(sizeStorageKey, defaultLeft);

  return (
    <SplitPanel
      defaultSize={defaultLeft}
      initialSize={storedSize}
      minSize={LEFT_PANEL_MIN}
      fillMinSize={RIGHT_PANEL_MIN}
      onResizeEnd={({endSize}) => setStoredSize(endSize)}
      sized={left}
      fill={right}
    />
  );
}

export function ConversationLeftPanel({children}: {children: React.ReactNode}) {
  return (
    <Stack flex={1} minWidth="0" minHeight="0" overflow="hidden">
      {children}
    </Stack>
  );
}

export function SpanDetailCard({
  children,
  embedded,
  ref,
}: {
  children: React.ReactNode;
  embedded?: boolean;
  ref?: React.Ref<HTMLDivElement>;
}) {
  return (
    <Stack
      ref={ref}
      background="primary"
      borderColor={embedded ? undefined : 'primary'}
      radius={embedded ? undefined : 'md'}
      padding="xl"
      gap="lg"
      flex="1"
      minWidth="0"
      minHeight="0"
      height="100%"
      overflowY="auto"
      overflowX="hidden"
    >
      {children}
    </Stack>
  );
}

type RenderDetail = (props: {isSheet: boolean}) => React.ReactNode;

/**
 * Shows the detail beside the content, or in a bottom sheet when there is no
 * room for two columns.
 */
export function ConversationContentLayout({
  left,
  renderDetail,
  onCloseDetail,
  leftPadding = 'md',
  contentRef,
}: {
  left: React.ReactNode;
  onCloseDetail: () => void;
  /** Returns null when there is no detail to show. */
  renderDetail: RenderDetail;
  contentRef?: React.Ref<HTMLDivElement>;
  leftPadding?: React.ComponentProps<typeof Container>['padding'];
}) {
  return (
    <Flex flex="1" minWidth="0" minHeight="0" overflow="hidden">
      <ConversationLeftPanel>
        <Container
          containerType="inline-size"
          flex="1"
          minHeight="0"
          width="100%"
          background="secondary"
        >
          <Flex height="100%" width="100%" minHeight="0" minWidth="0">
            <MeasuredContentSplit
              renderDetail={renderDetail}
              onCloseDetail={onCloseDetail}
              content={
                <Container
                  ref={contentRef}
                  data-scrollable
                  flex="1"
                  minWidth="0"
                  minHeight="0"
                  padding={leftPadding}
                  background="primary"
                  borderColor="primary"
                  radius="md"
                  overflowX="hidden"
                  overflowY="auto"
                >
                  {left}
                </Container>
              }
            />
          </Flex>
        </Container>
      </ConversationLeftPanel>
    </Flex>
  );
}

function MeasuredContentSplit({
  content,
  renderDetail,
  onCloseDetail,
}: {
  content: React.ReactNode;
  onCloseDetail: () => void;
  renderDetail: RenderDetail;
}) {
  const [storedSize, setStoredSize] = useLocalStorageState(
    SPLIT_LAYOUT_STORAGE_KEY,
    MAX_CONTENT_WIDTH
  );
  const isSheet = useResponsivePropValue({zero: true, '2xl': false});
  // The breakpoint is `zero` until the container is measured on mount. Opening
  // the sheet before then would flash it on desktop when a link selects a span.
  const [isMeasured, setIsMeasured] = useState(false);
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setIsMeasured(true);
  }, []);
  const detail = renderDetail({isSheet});

  return (
    <Fragment>
      <SplitPanel
        defaultSize={MAX_CONTENT_WIDTH}
        initialSize={storedSize}
        minSize={CONTENT_MIN_WIDTH}
        maxSize={MAX_CONTENT_WIDTH}
        fillMinSize={DETAIL_MIN_WIDTH}
        onResizeEnd={({endSize}) => setStoredSize(endSize)}
        sized={
          <Stack
            flex="1"
            minWidth="0"
            minHeight="0"
            paddingRight={{zero: '0', '2xl': 'md'}}
            maxWidth={`${MAX_CONTENT_WIDTH}px`}
          >
            {content}
          </Stack>
        }
        fill={
          detail && !isSheet ? (
            <Stack flex="1" minWidth="0" minHeight="0" paddingLeft="md">
              {detail}
            </Stack>
          ) : undefined
        }
      />
      <BottomSheet
        aria-label={t('Span details')}
        isOpen={isMeasured && isSheet && Boolean(detail)}
        onOpenChange={isOpen => {
          if (!isOpen) {
            onCloseDetail();
          }
        }}
      >
        {detail}
      </BottomSheet>
    </Fragment>
  );
}

export function ConversationDetailPanel({children}: {children: React.ReactNode}) {
  return (
    <Stack
      flex={1}
      minHeight="0"
      background="primary"
      overflowY="auto"
      overflowX="hidden"
    >
      {children}
    </Stack>
  );
}
