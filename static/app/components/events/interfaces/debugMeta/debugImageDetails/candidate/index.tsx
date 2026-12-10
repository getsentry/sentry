import {Table} from '@sentry/scraps/table';

import {INTERNAL_SOURCE} from 'sentry/components/events/interfaces/debugMeta/debugImageDetails/utils';
import type {ImageCandidate} from 'sentry/types/debugImage';
import type {Organization} from 'sentry/types/organization';
import type {Project} from 'sentry/types/project';

import {StatusTooltip} from './status/statusTooltip';
import {Actions} from './actions';
import {Information} from './information';

type Props = {
  candidate: ImageCandidate;
  hasReprocessWarning: boolean;
  haveCandidatesAtLeastOneAction: boolean;
  onDelete: (debugFileId: string) => void;
  organization: Organization;
  projSlug: Project['slug'];
  eventDateReceived?: string;
};

export function Candidate({
  candidate,
  organization,
  projSlug,
  haveCandidatesAtLeastOneAction,
  hasReprocessWarning,
  onDelete,
  eventDateReceived,
}: Props) {
  const {source} = candidate;
  const isInternalSource = source === INTERNAL_SOURCE;

  return (
    <Table.Row>
      <Table.RowCell align="center">
        <StatusTooltip candidate={candidate} hasReprocessWarning={hasReprocessWarning} />
      </Table.RowCell>

      <Table.RowCell direction="column" align="start">
        <Information
          candidate={candidate}
          isInternalSource={isInternalSource}
          eventDateReceived={eventDateReceived}
          hasReprocessWarning={hasReprocessWarning}
        />
      </Table.RowCell>

      {haveCandidatesAtLeastOneAction && (
        <Table.RowCell
          justify="end"
          column={{zero: '2', lg: '3'}}
          row={{zero: '2', lg: '1'}}
          padding={{zero: '0 xl lg xl', lg: 'lg xl'}}
        >
          <Actions
            onDelete={onDelete}
            projSlug={projSlug}
            organization={organization}
            candidate={candidate}
            isInternalSource={isInternalSource}
          />
        </Table.RowCell>
      )}
    </Table.Row>
  );
}
