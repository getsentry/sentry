import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {TableCore, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';
import type {TooltipProps} from '@sentry/scraps/tooltip';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';

import type {JobTickData, TickStyle, TimeWindowConfig} from './types';

const COLUMNS: TableColumnConfig[] = [
  {key: 'status', width: 'max-content'},
  {key: 'count', width: 'max-content'},
  {key: 'unit', width: 'max-content'},
];

interface CheckInTooltipProps<Status extends string> extends Omit<TooltipProps, 'title'> {
  /**
   * The tick that the tooltip is rendered for
   */
  jobTick: JobTickData<Status>;
  /**
   * A function which returns the unit for the row given the count of check-ins.
   */
  makeUnit: (count: number) => React.ReactNode;
  /**
   * Maps the job tick status to a human readable label
   */
  statusLabel: Record<Status, string>;
  /**
   * Configures the styling of the tooltip labels
   */
  statusStyle: TickStyle<Status>;
  timeWindowConfig: TimeWindowConfig;
}

export function CheckInTooltip<Status extends string>({
  jobTick,
  timeWindowConfig,
  statusStyle,
  statusLabel,
  children,
  makeUnit,
  ...props
}: CheckInTooltipProps<Status>) {
  const {startTs, endTs, stats} = jobTick;
  const {dateLabelOptions} = timeWindowConfig;
  const representsSingleJob =
    Object.values<number>(stats).reduce((sum, count) => sum + count, 0) === 1;

  const theme = useTheme();
  const labelColors = statusStyle(theme);

  const tooltipTitle = (
    <Stack gap="md">
      <Flex justify="center">
        <DateTime date={startTs * 1000} {...dateLabelOptions} />
        {!representsSingleJob && (
          <Fragment>
            <Text>{'\u2014'}</Text>
            <DateTime date={endTs * 1000} {...dateLabelOptions} />
          </Fragment>
        )}
      </Flex>
      <StatusCountTable columns={COLUMNS}>
        <VisuallyHiddenHead>
          <TableCore.Row>
            <TableCore.HeadCell>{t('Status')}</TableCore.HeadCell>
            <TableCore.HeadCell>{t('Count')}</TableCore.HeadCell>
            <TableCore.HeadCell>{t('Unit')}</TableCore.HeadCell>
          </TableCore.Row>
        </VisuallyHiddenHead>
        <TableCore.Body>
          {(Object.entries(stats) as Array<[Status, number]>).map(
            ([status, count]) =>
              count > 0 && (
                <TableCore.Row key={status}>
                  <TableCore.Cell
                    style={{
                      color:
                        labelColors[status]?.labelColor ?? theme.tokens.content.disabled,
                    }}
                  >
                    {statusLabel[status]}
                  </TableCore.Cell>
                  <TableCore.Cell>
                    <Text tabular>{count}</Text>
                  </TableCore.Cell>
                  <TableCore.Cell>
                    <Text variant="muted">{makeUnit(count)}</Text>
                  </TableCore.Cell>
                </TableCore.Row>
              )
          )}
        </TableCore.Body>
      </StatusCountTable>
    </Stack>
  );

  return (
    <Tooltip title={tooltipTitle} skipWrapper maxWidth="none" {...props}>
      {children}
    </Tooltip>
  );
}

const StatusCountTable = styled(TableCore)`
  column-gap: ${p => p.theme.space.md};
  text-align: left;
`;

const VisuallyHiddenHead = styled(TableCore.Head)`
  ${p => p.theme.visuallyHidden}
`;
