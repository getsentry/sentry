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
  isDetailOpen,
  onCloseDetail,
  sizeStorageKey = DEFAULT_STORAGE_KEY,
}: {
  isDetailOpen: boolean;
  left: React.ReactNode;
  onCloseDetail: () => void;
  right: (isSheet: boolean) => React.ReactNode;
  sizeStorageKey?: string;
}) {
  const {ref: measureRef, width} = useDimensions();
  const isSheet = width < LEFT_PANEL_MIN + DIVIDER_WIDTH + RIGHT_PANEL_MIN;

  // Wait for the container to be measured before mounting the SplitPanel.
  // useLocalStorageState captures its default on first mount, so we need
  // width > 0 to compute a sensible half-width default for fresh visits.
  return (
    <Flex ref={measureRef} flex="1" minHeight="0" overflow="hidden">
      {width === 0 ? null : isSheet ? (
        <Fragment>
          {left}
          <SpanDetailSheet isOpen={isDetailOpen} onClose={onCloseDetail}>
            {right(isSheet)}
          </SpanDetailSheet>
        </Fragment>
      ) : (
        <MeasuredSplitPanel width={width} sizeStorageKey={sizeStorageKey}>
          {{left, right: right(isSheet)}}
        </MeasuredSplitPanel>
      )}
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

function SpanDetailSheet({
  children,
  isOpen,
  onClose,
}: {
  children: React.ReactNode;
  isOpen: boolean;
  onClose: () => void;
}) {
  return (
    <BottomSheet
      aria-label={t('Span details')}
      isOpen={isOpen}
      onOpenChange={open => {
        if (!open) {
          onClose();
        }
      }}
    >
      {children}
    </BottomSheet>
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

export function ConversationContentLayout({
  left,
  right,
  onCloseDetail,
  leftPadding = 'md',
  contentRef,
}: {
  left: React.ReactNode;
  onCloseDetail: () => void;
  right: (isSheet: boolean) => React.ReactNode;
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
              renderDetail={right}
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
  renderDetail: (isSheet: boolean) => React.ReactNode;
}) {
  const [storedSize, setStoredSize] = useLocalStorageState(
    SPLIT_LAYOUT_STORAGE_KEY,
    MAX_CONTENT_WIDTH
  );
  const isSheet = useResponsivePropValue({zero: true, '2xl': false});
  const [isMeasured, setIsMeasured] = useState(false);
  useEffect(() => {
    // oxlint-disable-next-line react/set-state-in-effect
    setIsMeasured(true);
  }, []);
  const detail = renderDetail(isSheet);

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
      <SpanDetailSheet
        isOpen={isMeasured && isSheet && Boolean(detail)}
        onClose={onCloseDetail}
      >
        {detail}
      </SpanDetailSheet>
    </Fragment>
  );
}
