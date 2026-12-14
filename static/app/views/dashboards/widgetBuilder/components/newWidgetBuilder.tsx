import {Fragment, useCallback, useEffect, useState} from 'react';
import {closestCorners, DndContext} from '@dnd-kit/core';
import {css, Global, useTheme} from '@emotion/react';
import styled from '@emotion/styled';
import {AnimatePresence} from 'motion/react';

import {Backdrop} from '@sentry/scraps/backdrop';
import {Container, Flex} from '@sentry/scraps/layout';
import {useMedia} from '@sentry/scraps/useMedia';

import {useDimensions} from 'sentry/utils/useDimensions';
import {
  type DashboardDetails,
  type DashboardFilters,
  type Widget,
} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import type {OnDataFetchedParams} from 'sentry/views/dashboards/widgetCard';
import {useTopOffset} from 'sentry/views/navigation/useTopOffset';
import {useSuppressSeerExplorerSidebar} from 'sentry/views/seerExplorer/useSeerExplorerContext';

import {
  DEFAULT_WIDGET_DRAG_POSITIONING,
  snapPreviewToCorners,
} from './common/draggableUtils';
import {WidgetBuilderSlideout} from './widgetBuilderSlideout';
import {WidgetPreviewContainer} from './widgetPreviewContainer';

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

  useSuppressSeerExplorerSidebar(isOpen);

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
          <Backdrop zIndex="widgetBuilderDrawer" />
          <WidgetBuilderProvider>
            <ContainerWithoutSidebar
              data-test-id="widget-builder-container"
              left={{zero: '0', 'screen:md': 'auto'}}
              style={
                hasNavigation
                  ? isMediumScreen
                    ? {left: 0, top: contentTop, willChange: 'top'}
                    : {left: `${dimensions.width}px`, top: contentTop, willChange: 'left'}
                  : undefined
              }
            >
              <WidgetBuilderContainer>
                <Container height="100%">
                  <WidgetBuilderSlideout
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
                {(!isSmallScreen || isPreviewDraggable) && (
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
                    >
                      <WidgetPreviewContainer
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
        </Fragment>
      )}
    </AnimatePresence>
  );
}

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
