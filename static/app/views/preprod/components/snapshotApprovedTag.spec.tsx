import {SnapshotApproverFixture} from 'sentry-fixture/preprod';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SnapshotApprovedTag} from './snapshotApprovedTag';

const alice = SnapshotApproverFixture({id: '1', name: 'Alice Chen'});
const bob = SnapshotApproverFixture({id: '2', name: 'Bob Lee'});
const carol = SnapshotApproverFixture({id: '3', name: 'Carol Diaz'});

describe('SnapshotApprovedTag', () => {
  it('leads with the approver avatar in place of the icon', () => {
    render(
      <SnapshotApprovedTag
        label="Approved"
        approvers={[alice]}
        icon={<span data-test-id="fallback-icon" />}
      />
    );

    expect(screen.getAllByTestId(/-avatar$/)).toHaveLength(1);
    expect(screen.queryByTestId('fallback-icon')).not.toBeInTheDocument();
    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.getByText('Approved by: Alice Chen')).toBeInTheDocument();
  });

  it('shows two avatars and counts the rest', () => {
    render(<SnapshotApprovedTag label="Approved" approvers={[alice, bob, carol]} />);

    expect(screen.getAllByTestId(/-avatar$/)).toHaveLength(2);
    expect(screen.getByText('+1')).toBeInTheDocument();
    expect(
      screen.getByText('Approved by: Alice Chen, Bob Lee, Carol Diaz')
    ).toBeInTheDocument();
  });

  it('keeps the icon when nobody is named', () => {
    render(
      <SnapshotApprovedTag
        label="Auto-approved"
        approvers={[]}
        icon={<span data-test-id="fallback-icon" />}
      />
    );

    expect(screen.getByTestId('fallback-icon')).toBeInTheDocument();
    expect(screen.queryByTestId(/-avatar$/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^Approved by:/)).not.toBeInTheDocument();
  });

  it('names the approvers and the reason in one tooltip', async () => {
    render(
      <SnapshotApprovedTag
        label="Approved"
        approvers={[alice]}
        tooltip="Approved despite failed comparison"
      />
    );

    await userEvent.hover(screen.getByText('Approved'));

    expect(
      await screen.findByText('Approved despite failed comparison')
    ).toBeInTheDocument();
    expect(screen.getAllByText('Approved by: Alice Chen')).toHaveLength(2);
  });
});
