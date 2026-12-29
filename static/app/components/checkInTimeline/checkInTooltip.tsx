import {Fragment} from 'react';
import {useTheme} from '@emotion/react';
import styled from '@emotion/styled';

import {DateTime} from '@sentry/scraps/dateTime';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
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
      <StatusCountTable columns={COLUMNS} customSections density="comfortable">
        <VisuallyHiddenHead>
          <Table.Row>
            <Table.CustomHeaderCell>{t('Status')}</Table.CustomHeaderCell>
            <Table.CustomHeaderCell>{t('Count')}</Table.CustomHeaderCell>
            <Table.CustomHeaderCell>{t('Unit')}</Table.CustomHeaderCell>
          </Table.Row>
        </VisuallyHiddenHead>
        <Table.Body>
          {(Object.entries(stats) as Array<[Status, number]>).map(
            ([status, count]) =>
              count > 0 && (
                <Table.Row key={status}>
                  <Table.RowCell
                    padding="0"
                    style={{
                      color:
                        labelColors[status]?.labelColor ?? theme.tokens.content.disabled,
                    }}
                  >
                    {statusLabel[status]}
                  </Table.RowCell>
                  <Table.RowCell padding="0">
                    <Text tabular trim={false}>
                      {count}
                    </Text>
                  </Table.RowCell>
                  <Table.RowCell padding="0">
                    <Text trim={false} variant="muted">
                      {makeUnit(count)}
                    </Text>
                  </Table.RowCell>
                </Table.Row>
              )
          )}
        </Table.Body>
      </StatusCountTable>
    </Stack>
  );

  return (
    <Tooltip
      aria-label={t('Check-in details')}
      title={tooltipTitle}
      skipWrapper
      maxWidth="none"
      {...props}
    >
      {children}
    </Tooltip>
  );
}

const StatusCountTable = styled(Table)`
  background: none;
  border: 0;
  border-radius: 0;
  column-gap: ${p => p.theme.space.md};
  text-align: left;
  width: auto;
`;

const VisuallyHiddenHead = styled(Table.Head)`
  ${p => p.theme.visuallyHidden}
`;
