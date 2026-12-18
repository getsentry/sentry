import {Fragment, useCallback, useEffect, useLayoutEffect, useState} from 'react';
import {closestCorners, DndContext} from '@dnd-kit/core';
import {css, Global, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {AnimatePresence} from 'motion/react';

import {Backdrop} from '@sentry/scraps/backdrop';
import {Container, Flex} from '@sentry/scraps/layout';
import {useMedia} from '@sentry/scraps/useMedia';

import {useDimensions} from 'sentry/utils/useDimensions';
import {useWindowSize} from 'sentry/utils/window/useWindowSize';
import {
  type DashboardDetails,
  type DashboardFilters,
  type Widget,
} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import type {OnDataFetchedParams} from 'sentry/views/dashboards/widgetCard';
import {useTopOffset} from 'sentry/views/navigation/useTopOffset';

import {
  DEFAULT_WIDGET_DRAG_POSITIONING,
  snapPreviewToCorners,
} from './common/draggableUtils';
import {WidgetBuilderSlideout} from './widgetBuilderSlideout';
import {WidgetPreviewContainer} from './widgetPreviewContainer';

const SLIDEOUT_WIDTH_RATIO = 0.4;
const SLIDEOUT_MIN_WIDTH = 450;
const MIN_PREVIEW_COLUMN_WIDTH = 250;
const MIN_PREVIEW_COLUMN_HEIGHT = 500;

export interface ThresholdMetaState {
  dataType?: string;
  dataUnit?: string;
}

type WidgetBuilderV2Props = {
  dashboard: DashboardDetails;
  dashboardFilters: DashboardFilters;
  isOpen: boolean;
  onClose: () => void;
  onSave: ({index, widget}: {index: number | undefined; widget: Widget}) => void;
  openWidgetTemplates: boolean;
  setOpenWidgetTemplates: (openWidgetTemplates: boolean) => void;
  widgetInterval?: string;
};

export function WidgetBuilderV2({
  isOpen,
  onClose,
  onSave,
  dashboardFilters,
  dashboard,
  setOpenWidgetTemplates,
  openWidgetTemplates,
  widgetInterval,
}: WidgetBuilderV2Props) {
  const [queryConditionsValid, setQueryConditionsValid] = useState(true);
  const theme = useTheme();
  const [isPreviewDraggable, setIsPreviewDraggable] = useState(false);
  const [thresholdMetaState, setThresholdMetaState] = useState<ThresholdMetaState>({});

  // Preserve viewport sizing for the widget builder during the hook move.
  // oxlint-disable-next-line @sentry/scraps/prefer-container-responsive-props
  const isSmallScreen = useMedia(`(max-width: ${theme.breakpoints.sm})`);
  // oxlint-disable-next-line @sentry/scraps/prefer-container-responsive-props
  const isMediumScreen = useMedia(`(max-width: ${theme.breakpoints.md})`);

  const [translate, setTranslate] = useState(DEFAULT_WIDGET_DRAG_POSITIONING);

  const {ref: measureNavigation, ...dimensions} = useDimensions();
  // The navigation always has a size once it's on the page (a sidebar, or a
  // top bar on mobile), so a measurement means it was found.
  const hasNavigation = dimensions.width > 0 || dimensions.height > 0;

  // The navigation lives outside this tree, so find it and measure it directly
  useEffect(() => {
    const navigationElement = document.querySelector<HTMLDivElement>(
      '[data-navigation-component="navigation-layout"]'
    );
    if (!navigationElement) {
      return;
    }

    return measureNavigation(navigationElement);
  }, [measureNavigation]);

  const [contentPaneInsets, setContentPaneInsets] = useState({bottom: 0, right: 0});

  useLayoutEffect(() => {
    const contentPane = document.querySelector(
      '[data-seer-explorer-component="content-pane"]'
    );
    if (!isOpen || !contentPane) {
      return;
    }

    const measure = () => {
      const {bottom, right} = contentPane.getBoundingClientRect();
      const {clientHeight, clientWidth} = document.documentElement;
      setContentPaneInsets({
        bottom: Math.max(0, clientHeight - bottom),
        right: Math.max(0, clientWidth - right),
      });
    };

    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(contentPane);
    // Collapsing the navigation can slide the pane without resizing it
    const navigation = document.querySelector(
      '[data-navigation-component="navigation-layout"]'
    );
    if (navigation) {
      observer.observe(navigation);
    }
    window.addEventListener('resize', measure);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', measure);
    };
  }, [isOpen]);

  const {
    ref: measureBuilder,
    width: builderWidth,
    height: builderHeight,
  } = useDimensions();
  const {innerWidth} = useWindowSize();
  const isCompact =
    isSmallScreen ||
    (contentPaneInsets.right > 0 &&
      builderWidth - Math.max(innerWidth * SLIDEOUT_WIDTH_RATIO, SLIDEOUT_MIN_WIDTH) <
        MIN_PREVIEW_COLUMN_WIDTH) ||
    (contentPaneInsets.bottom > 0 && builderHeight < MIN_PREVIEW_COLUMN_HEIGHT);

  const {contentTop} = useTopOffset();

  const handleDragEnd = ({over}: any) => {
    setTranslate(snapPreviewToCorners(over));
  };

  const handleDragMove = ({delta}: any) => {
    setTranslate(previousTranslate => ({
      ...previousTranslate,
      initialTranslate: previousTranslate.initialTranslate,
      translate: {
        x: previousTranslate.initialTranslate.x + delta.x,
        y: previousTranslate.initialTranslate.y + delta.y,
      },
    }));
  };

  const handleWidgetDataFetched = useCallback((results: OnDataFetchedParams) => {
    let dataType: string | undefined;
    let dataUnit: string | undefined;

    if (results.tableResults?.length) {
      const tableMeta = {...results.tableResults[0]!.meta};
      const keys = Object.keys(tableMeta);
      const field = keys[0]!;
      dataType = tableMeta[field];
      dataUnit = tableMeta.units?.[field];
    } else if (results.timeseriesResults?.length) {
      const meta = results.timeseriesResults[0]?.timeSeries.meta;
      dataType = meta?.valueType;
      dataUnit = meta?.valueUnit ?? undefined;
    }

    setThresholdMetaState({dataType, dataUnit});
  }, []);

  // reset the drag position when the draggable preview is not visible
  useEffect(() => {
    if (!isPreviewDraggable) {
      // oxlint-disable-next-line react/set-state-in-effect
      setTranslate(DEFAULT_WIDGET_DRAG_POSITIONING);
    }
  }, [isPreviewDraggable]);

  return (
    <AnimatePresence>
      {isOpen && (
        <Fragment>
          <Global
            styles={css`
              body {
                overflow: hidden;
              }
            `}
          />
          {/* contain="paint" holds the fixed builder and its floating preview inside this area */}
          <BuilderArea
            data-test-id="widget-builder-area"
            position="fixed"
            top="0"
            left="0"
            contain="paint"
            style={{
              bottom: `${contentPaneInsets.bottom}px`,
              right: `${contentPaneInsets.right}px`,
            }}
          >
            <Backdrop zIndex="widgetBuilderDrawer" />
            <WidgetBuilderProvider>
              <ContainerWithoutSidebar
                ref={measureBuilder}
                data-test-id="widget-builder-container"
                left={{zero: '0', 'screen:md': 'auto'}}
                style={
                  hasNavigation
                    ? isMediumScreen
                      ? {left: 0, top: contentTop, willChange: 'top'}
                      : {
                          left: `${dimensions.width}px`,
                          top: contentTop,
                          willChange: 'left',
                        }
                    : undefined
                }
              >
                <WidgetBuilderContainer>
                  <Container height="100%" width={isCompact ? '100%' : undefined}>
                    <WidgetBuilderSlideout
                      isCompact={isCompact}
                      onClose={() => {
                        onClose();
                        setTranslate(DEFAULT_WIDGET_DRAG_POSITIONING);
                      }}
                      onSave={onSave}
                      onQueryConditionChange={setQueryConditionsValid}
                      dashboard={dashboard}
                      dashboardFilters={dashboardFilters}
                      widgetInterval={widgetInterval}
                      setIsPreviewDraggable={setIsPreviewDraggable}
                      isQueryConditionInvalid={!queryConditionsValid}
                      openWidgetTemplates={openWidgetTemplates}
                      setOpenWidgetTemplates={setOpenWidgetTemplates}
                      onDataFetched={handleWidgetDataFetched}
                      thresholdMetaState={thresholdMetaState}
                    />
                  </Container>
                  {(!isCompact || (isSmallScreen && isPreviewDraggable)) && (
                    <DndContext
                      onDragEnd={handleDragEnd}
                      onDragMove={handleDragMove}
                      collisionDetection={closestCorners}
                    >
                      <Flex
                        justify="center"
                        align="center"
                        width="100%"
                        minWidth="0"
                        height="100%"
                        padding="0 xl"
                        overflowX="hidden"
                        overflowY="auto"
                      >
                        <WidgetPreviewContainer
                          isCompact={isCompact}
                          dashboardFilters={dashboardFilters}
                          dashboard={dashboard}
                          widgetInterval={widgetInterval}
                          dragPosition={translate}
                          isDraggable={isPreviewDraggable}
                          isQueryConditionInvalid={!queryConditionsValid}
                          onDataFetched={handleWidgetDataFetched}
                          openWidgetTemplates={openWidgetTemplates}
                        />
                      </Flex>
                    </DndContext>
                  )}
                </WidgetBuilderContainer>
              </ContainerWithoutSidebar>
            </WidgetBuilderProvider>
          </BuilderArea>
        </Fragment>
      )}
    </AnimatePresence>
  );
}

const BuilderArea = styled(Container)`
  z-index: ${p => p.theme.zIndex.widgetBuilderDrawer};
`;

const ContainerWithoutSidebar = styled(Container)`
  z-index: ${p => p.theme.zIndex.widgetBuilderDrawer};
  position: fixed;
  top: 0;
  right: 0;
  bottom: 0;
`;

const WidgetBuilderContainer = styled('div')`
  z-index: ${p => p.theme.zIndex.widgetBuilderDrawer};
  display: flex;
  align-items: center;
  position: absolute;
  inset: 0;
`;
