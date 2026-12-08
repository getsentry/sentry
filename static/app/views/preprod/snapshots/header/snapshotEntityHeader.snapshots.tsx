import {MemoryRouter} from 'react-router';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {SnapshotApproverFixture, SnapshotDetailsFixture} from 'sentry-fixture/preprod';

import type {SnapshotDetailsApiResponse} from 'sentry/views/preprod/types/snapshotTypes';

import {SnapshotEntityHeader} from './snapshotEntityHeader';

// No email or avatar URL, so every approver renders as a letter avatar rather
// than an image the harness would have to fetch.
const approvers = [
  {name: 'Alice Chen', username: 'alice'},
  {name: 'Bob Lee', username: 'bob'},
  {name: 'Carol Diaz', username: 'carol'},
].map((approver, index) =>
  SnapshotApproverFixture({...approver, id: String(index + 1), email: null})
);

function Header({data}: {data: SnapshotDetailsApiResponse}) {
  return (
    <MemoryRouter>
      {/* Infinite gcTime keeps the query cache from scheduling cleanup timers
          that hold Jest open after the run. */}
      <QueryClientProvider
        client={new QueryClient({defaultOptions: {queries: {gcTime: Infinity}}})}
      >
        <SnapshotEntityHeader data={data} />
      </QueryClientProvider>
    </MemoryRouter>
  );
}

const cases: Array<[string, Partial<SnapshotDetailsApiResponse>]> = [
  ['approved by one', {approval_status: 'approved', approvers: approvers.slice(0, 1)}],
  ['approved by two', {approval_status: 'approved', approvers: approvers.slice(0, 2)}],
  ['approved by three', {approval_status: 'approved', approvers}],
  ['auto-approved', {approval_status: 'auto_approved', approvers: []}],
  [
    'approved despite failed comparison',
    {
      comparison_state: 'failed',
      approval_status: 'approved',
      approvers: approvers.slice(0, 1),
    },
  ],
  [
    'approved without base build',
    {
      comparison_state: 'no_base_build',
      approval_status: 'approved',
      approvers: approvers.slice(0, 2),
    },
  ],
  ['needs approval', {approval_status: 'requires_approval'}],
  ['failed', {comparison_state: 'failed', approval_status: null}],
  ['no base build', {comparison_state: 'no_base_build', approval_status: null}],
  ['waiting for base', {comparison_state: 'waiting_for_base', approval_status: null}],
  ['pending', {comparison_state: 'pending', approval_status: null}],
  ['processing', {comparison_state: 'processing', approval_status: null}],
  ['base', {comparison_state: null, approval_status: null}],
];

describe('SnapshotEntityHeader', () => {
  for (const [name, overrides] of cases) {
    const data = SnapshotDetailsFixture(overrides);
    it.snapshot(name, () => <Header data={data} />, {
      viewport: 640,
      tags: {state: name, area: 'snapshots'},
    });
  }
});
