import {SnapshotApproverFixture} from 'sentry-fixture/preprod';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {SnapshotStatusBadge} from './snapshotStatusBadge';

describe('SnapshotStatusBadge', () => {
  it('shows Failed when a failed comparison is not approved', () => {
    render(
      <SnapshotStatusBadge
        comparisonState="failed"
        approvalStatus={null}
        errorMessage={null}
      />
    );
    expect(screen.getByText('Failed')).toBeInTheDocument();
  });

  it('shows Approved when a failed comparison was approved', () => {
    render(
      <SnapshotStatusBadge
        comparisonState="failed"
        approvalStatus="approved"
        errorMessage={null}
      />
    );
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.queryByText('Failed')).not.toBeInTheDocument();
  });

  it('leads a forced approval with its approver', () => {
    render(
      <SnapshotStatusBadge
        comparisonState="failed"
        approvalStatus="approved"
        errorMessage={null}
        approvers={[SnapshotApproverFixture({name: 'Alice Chen'})]}
      />
    );
    expect(screen.getAllByTestId(/-avatar$/)).toHaveLength(1);
    expect(screen.getByText('Approved by: Alice Chen')).toBeInTheDocument();
  });

  it('shows Approved when a no-base build was approved', () => {
    render(
      <SnapshotStatusBadge
        comparisonState="no_base_build"
        approvalStatus="approved"
        errorMessage={null}
      />
    );
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.queryByText('No base build')).not.toBeInTheDocument();
  });

  it('keeps No base build when not approved', () => {
    render(
      <SnapshotStatusBadge
        comparisonState="no_base_build"
        approvalStatus={null}
        errorMessage={null}
      />
    );
    expect(screen.getByText('No base build')).toBeInTheDocument();
  });
});
