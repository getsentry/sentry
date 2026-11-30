import {Fragment} from 'react';
import styled from '@emotion/styled';

import {Container, Flex} from '@sentry/scraps/layout';
import {Table} from '@sentry/scraps/table';

import {Placeholder} from 'sentry/components/placeholder';
import {IssueCell} from 'sentry/components/workflowEngine/gridCell/issueCell';
import type {Detector} from 'sentry/types/workflowEngine/detectors';
import {defined} from 'sentry/utils/defined';
import {ListItemCheckbox} from 'sentry/utils/list/listItemSelectCheckbox';
import {DetectorLink} from 'sentry/views/detectors/components/detectorLink';
import {DetectorListConnectedAutomations} from 'sentry/views/detectors/components/detectorListConnectedAutomations';
import {useMonitorViewContext} from 'sentry/views/detectors/monitorViewContext';

import {DetectorAssigneeCell} from './detectorAssigneeCell';
import {DetectorTypeCell} from './detectorTypeCell';

interface DetectorListRowProps {
  detector: Detector;
  onSelect: (id: string) => void;
  selected: boolean;
}

export function DetectorListRow({detector, selected, onSelect}: DetectorListRowProps) {
  const {additionalColumns = [], renderVisualization} = useMonitorViewContext();

  return (
    <DetectorSimpleTableRow
      variant={detector.enabled ? 'default' : 'faded'}
      data-test-id="detector-list-row"
    >
      <Table.RowCell>
        <Flex gap="md">
          <Flex align="center" flexShrink={0} width="20px" height="20px">
            <ListItemCheckbox checked={selected} onChange={() => onSelect(detector.id)} />
          </Flex>

          <DetectorLink detector={detector} />
        </Flex>
      </Table.RowCell>
      <Table.RowCell>
        <DetectorTypeCell type={detector.type} />
      </Table.RowCell>
      <Table.RowCell>
        <IssueCell group={detector.latestGroup} />
      </Table.RowCell>
      <Table.RowCell>
        <DetectorAssigneeCell assignee={detector.owner} />
      </Table.RowCell>
      <Table.RowCell>
        {detector.projectId && (
          <DetectorListConnectedAutomations
            automationIds={detector.workflowIds}
            projectId={detector.projectId}
          />
        )}
      </Table.RowCell>
      {additionalColumns.map(col => (
        <Fragment key={col.id}>{col.renderCell(detector)}</Fragment>
      ))}
      {defined(renderVisualization) && renderVisualization({detector})}
    </DetectorSimpleTableRow>
  );
}

export function DetectorListRowSkeleton() {
  const {additionalColumns = [], renderVisualization} = useMonitorViewContext();

  return (
    <DetectorSimpleTableRow>
      <Table.RowCell>
        <Flex gap="md" width="100%">
          <Flex align="center" flexShrink={0} width="20px" height="20px" />
          <Container width="100%">
            <Placeholder height="20px" width="50%" style={{marginBottom: '4px'}} />
            <Placeholder height="16px" width="20%" />
          </Container>
        </Flex>
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder height="20px" />
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder height="20px" />
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder height="20px" />
      </Table.RowCell>
      <Table.RowCell>
        <Placeholder height="20px" />
      </Table.RowCell>
      {additionalColumns.map(col => (
        <Fragment key={col.id}>
          {col.renderPendingCell?.() ?? (
            <Table.RowCell>
              <Placeholder height="20px" />
            </Table.RowCell>
          )}
        </Fragment>
      ))}
      {defined(renderVisualization) ? renderVisualization({detector: null}) : null}
    </DetectorSimpleTableRow>
  );
}

const DetectorSimpleTableRow = styled(Table.Row)`
  min-height: 76px;

  &:hover {
    background-color: ${p =>
      p.theme.tokens.interactive.transparent.neutral.background.hover};
  }
`;
