import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen} from 'sentry-test/reactTestingLibrary';

import {DiffFileType, DiffLineType} from 'sentry/components/events/autofix/types';

import {UnpushedChanges} from './unpushedChanges';

const organization = OrganizationFixture();
const url = `/organizations/${organization.slug}/seer/explorer-chat/7/diff/`;

describe('UnpushedChanges', () => {
  it('shows the changes', async () => {
    const line = {
      diff_line_no: 1,
      line_type: DiffLineType.ADDED,
      source_line_no: null,
      target_line_no: 1,
      value: 'new_line()',
    };
    const hunk = {
      section_header: '',
      source_start: 0,
      source_length: 0,
      target_start: 1,
      target_length: 1,
      lines: [line],
    };
    const patch = {
      path: 'app.py',
      type: DiffFileType.ADDED,
      added: 1,
      removed: 0,
      source_file: '/dev/null',
      target_file: 'b/app.py',
      hunks: [hunk],
    };
    MockApiClient.addMockResponse({
      url,
      body: {expired: false, file_patches: [{repo_name: 'owner/repo', diff: '', patch}]},
    });
    render(<UnpushedChanges runId={7} />, {organization});

    expect(await screen.findByText('Unpushed changes')).toBeInTheDocument();
    expect(screen.getByText('app.py')).toBeInTheDocument();
    expect(screen.getByText('new_line()')).toBeInTheDocument();
  });

  it('says when the sandbox has expired', async () => {
    MockApiClient.addMockResponse({url, body: {expired: true, file_patches: []}});
    render(<UnpushedChanges runId={7} />, {organization});

    expect(await screen.findByText(/sandbox has expired/)).toBeInTheDocument();
  });
});
