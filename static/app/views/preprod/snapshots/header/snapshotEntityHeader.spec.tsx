import {
  PreprodVcsInfoFullFixture,
  SnapshotApproverFixture,
  SnapshotDetailsFixture,
} from 'sentry-fixture/preprod';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import type {SnapshotDetailsApiResponse} from 'sentry/views/preprod/types/snapshotTypes';

import {SnapshotEntityHeader} from './snapshotEntityHeader';

const snapshotDetails = SnapshotDetailsFixture({
  vcs_info: PreprodVcsInfoFullFixture({
    provider: 'github',
    head_repo_name: 'getsentry/sentry',
    head_ref: 'seer/spans-table',
    head_sha: '169d99deadbeef',
    pr_number: 125782,
  }),
});

function ExampleSnapshotEntityHeader(overrides: Partial<SnapshotDetailsApiResponse>) {
  return <SnapshotEntityHeader data={{...snapshotDetails, ...overrides}} />;
}

describe('SnapshotEntityHeader title', () => {
  it('names the app, as plain text', () => {
    render(<ExampleSnapshotEntityHeader />);

    expect(
      screen.getByRole('heading', {level: 2, name: 'App, sentry-frontend'})
    ).toBeVisible();
    expect(screen.queryByRole('link', {name: /sentry-frontend/})).not.toBeInTheDocument();
  });

  it('falls back to the same label the GitHub check uses', () => {
    render(<ExampleSnapshotEntityHeader app_id={null} />);

    expect(
      screen.getByRole('heading', {level: 2, name: 'App, Unknown App'})
    ).toBeVisible();
  });

  it('keeps the heading while loading', () => {
    render(<SnapshotEntityHeader data={undefined} />);

    expect(screen.getByRole('heading', {level: 2})).toBeInTheDocument();
  });
});

describe('SnapshotEntityHeader metadata', () => {
  it('renders the pull request, branch and commit in that order', () => {
    render(<ExampleSnapshotEntityHeader />);

    const items = screen.getAllByRole('listitem');
    expect(items).toHaveLength(3);
    expect(items[0]).toHaveTextContent('#125782');
    expect(items[1]).toHaveTextContent('seer/spans-table');
    expect(items[2]).toHaveTextContent('169d99d');
  });

  it('links the pull request, branch and commit out', () => {
    render(<ExampleSnapshotEntityHeader />);

    const pr = screen.getByRole('link', {name: 'Pull request #125782'});
    expect(pr).toHaveAttribute('href', 'https://github.com/getsentry/sentry/pull/125782');
    expect(pr).toHaveAttribute('target', '_blank');

    expect(screen.getByRole('link', {name: 'Branch seer/spans-table'})).toHaveAttribute(
      'href',
      'https://github.com/getsentry/sentry/tree/seer/spans-table'
    );
    expect(screen.getByRole('link', {name: 'Commit 169d99d'})).toHaveAttribute(
      'href',
      'https://github.com/getsentry/sentry/commit/169d99deadbeef'
    );
  });

  it('renders each item as text when it cannot be linked', () => {
    render(
      <ExampleSnapshotEntityHeader
        vcs_info={{
          pr_number: 125782,
          head_ref: 'seer/spans-table',
          head_sha: '169d99deadbeef',
        }}
      />
    );

    expect(screen.getByText('#125782')).toBeInTheDocument();
    expect(screen.getByText('seer/spans-table')).toBeInTheDocument();
    expect(screen.getByText('169d99d')).toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
  });

  it('drops each item the build has no data for', () => {
    render(<ExampleSnapshotEntityHeader vcs_info={{}} />);

    expect(screen.queryAllByRole('listitem')).toHaveLength(0);
  });
});

describe('SnapshotEntityHeader approval', () => {
  it('shows a needs-approval tag while approval is required', () => {
    render(<ExampleSnapshotEntityHeader />);

    expect(screen.getByText('Needs approval')).toBeInTheDocument();
  });

  it('shows Approved instead of Failed once force approved', () => {
    render(
      <ExampleSnapshotEntityHeader comparison_state="failed" approval_status="approved" />
    );

    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.queryByText('Failed')).not.toBeInTheDocument();
  });

  it('explains an auto-approval', async () => {
    render(
      <ExampleSnapshotEntityHeader approval_status="auto_approved" approvers={[]} />
    );

    await userEvent.hover(screen.getByText('Auto-approved'));

    expect(
      await screen.findByText(/previously approved build on this PR/)
    ).toBeInTheDocument();
  });
});

describe('SnapshotEntityHeader approvers', () => {
  it('names the approvers inside the approval tag', () => {
    render(
      <ExampleSnapshotEntityHeader
        approval_status="approved"
        approvers={[
          SnapshotApproverFixture({name: 'Alice Chen'}),
          SnapshotApproverFixture({source: 'github', name: null, username: 'bob-lee'}),
        ]}
      />
    );

    expect(screen.getByText('Approved by: Alice Chen, bob-lee')).toBeInTheDocument();
  });

  it('names a GitHub approver by its login rather than as an unknown author', () => {
    render(
      <ExampleSnapshotEntityHeader
        approval_status="approved"
        approvers={[{source: 'github', username: 'bob-lee'}]}
      />
    );

    expect(screen.getByText('Approved by: bob-lee')).toBeInTheDocument();
  });

  it('still names them when the comparison never succeeded', () => {
    render(
      <ExampleSnapshotEntityHeader
        comparison_state="failed"
        approval_status="approved"
        approvers={[SnapshotApproverFixture({name: 'Alice Chen'})]}
      />
    );

    expect(screen.getByText('Approved')).toBeInTheDocument();
    expect(screen.getByText('Approved by: Alice Chen')).toBeInTheDocument();
  });

  it('renders nothing when nobody has approved', () => {
    render(<ExampleSnapshotEntityHeader />);

    expect(screen.queryByText(/^Approved by:/)).not.toBeInTheDocument();
  });
});
