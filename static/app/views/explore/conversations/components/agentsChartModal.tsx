import {Fragment, useState} from 'react';

import {LinkButton} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {Pagination} from '@sentry/scraps/pagination';

import {getZoomRange} from 'sentry/components/charts/useChartZoom';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';
import {getUtcDateString} from 'sentry/utils/dates';
import {decodeColumnOrder} from 'sentry/utils/discover/decodeColumnOrder';
import {getPaginationProps} from 'sentry/utils/pagination';
import {decodeSorts, encodeSort} from 'sentry/utils/queryString';
import {useOrganization} from 'sentry/utils/useOrganization';
import {DisplayType, type Widget} from 'sentry/views/dashboards/types';
import {getWidgetExploreUrl} from 'sentry/views/dashboards/utils/getWidgetExploreUrl';
import {SpansWidgetQueries} from 'sentry/views/dashboards/widgetCard/spansWidgetQueries';
import {useWidgetChartLayers} from 'sentry/views/dashboards/widgetCard/useWidgetChartLayers';
import {VisualizationWidget} from 'sentry/views/dashboards/widgetCard/visualizationWidget';
import {TableWidgetVisualization} from 'sentry/views/dashboards/widgets/tableWidget/tableWidgetVisualization';
import {
  convertTableDataToTabularData,
  decodeColumnAliases,
} from 'sentry/views/dashboards/widgets/tableWidget/utils';

const TABLE_LIMIT = 10;

interface AgentsChartModalProps extends ModalRenderProps {
  widget: Widget;
}

export function AgentsChartModal({Header, Body, Footer, widget}: AgentsChartModalProps) {
  const organization = useOrganization();
  const {selection: pageSelection} = usePageFilters();
  const [selection, setSelection] = useState(pageSelection);
  const [orderby, setOrderby] = useState(widget.queries[0]!.orderby);
  const [cursor, setCursor] = useState<string>();
  const [columnWidths, setColumnWidths] = useState<number[]>([]);
  const chartLayers = useWidgetChartLayers({
    widget,
    interval: widget.interval,
    hidden: true,
  });

  const query = {...widget.queries[0]!, orderby};
  const chartWidget: Widget = {...widget, queries: [query]};
  const tableWidget: Widget = {...chartWidget, displayType: DisplayType.TABLE};
  const exploreUrl = getWidgetExploreUrl(chartWidget, undefined, selection, organization);

  return (
    <Fragment>
      <Header title={widget.title} description={widget.description} />
      <Body>
        <SpansWidgetQueries
          widget={tableWidget}
          selection={selection}
          limit={TABLE_LIMIT}
          cursor={cursor}
        >
          {({tableResults, loading, pageLinks}) => {
            const columns = decodeColumnOrder(
              query.fields!.map(field => ({field})),
              tableResults?.[0]?.meta
            ).map((column, index) => ({
              key: column.key,
              type: column.type === 'never' ? null : column.type,
              sortable: true,
              width: columnWidths[index] ?? -1,
            }));
            const aliases = decodeColumnAliases(columns, query.fieldAliases ?? []);
            const {previous, next} = getPaginationProps(pageLinks);
            const hasPages = previous?.disabled === false || next?.disabled === false;

            return (
              <Stack height="100%">
                <Stack flex="1" gap="xl" overflowY="auto">
                  <Stack height="300px" flexShrink={0}>
                    <VisualizationWidget
                      isFullScreen
                      showConfidenceWarning
                      widget={chartWidget}
                      selection={selection}
                      widgetInterval={widget.interval}
                      showReleases={chartLayers.showReleases}
                      showConfidence={chartLayers.showConfidence}
                      layerControl={chartLayers.layerControl}
                      onZoom={event => {
                        const range = getZoomRange(event);
                        if (!range) {
                          return;
                        }
                        setCursor(undefined);
                        setSelection({
                          ...selection,
                          datetime: {
                            ...selection.datetime,
                            start: getUtcDateString(range.startValue),
                            end: getUtcDateString(range.endValue),
                            period: null,
                          },
                        });
                      }}
                    />
                  </Stack>
                  <Stack flexShrink={0}>
                    {loading ? (
                      <TableWidgetVisualization.LoadingPlaceholder
                        columns={columns}
                        aliases={aliases}
                      />
                    ) : (
                      <TableWidgetVisualization
                        tableData={convertTableDataToTabularData(tableResults?.[0])}
                        columns={columns}
                        aliases={aliases}
                        sort={decodeSorts(orderby)[0]}
                        onChangeSort={sort => {
                          setCursor(undefined);
                          setOrderby(encodeSort(sort));
                        }}
                        onResizeColumn={resized =>
                          setColumnWidths(resized.map(({width}) => width ?? -1))
                        }
                      />
                    )}
                  </Stack>
                </Stack>
                {hasPages && (
                  <Pagination previous={previous} next={next} onCursor={setCursor} />
                )}
              </Stack>
            );
          }}
        </SpansWidgetQueries>
      </Body>
      <Footer>
        {exploreUrl && (
          <LinkButton to={exploreUrl} variant="primary">
            {t('Open in Explore')}
          </LinkButton>
        )}
      </Footer>
    </Fragment>
  );
}
