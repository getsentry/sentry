import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {Button} from '@sentry/scraps/button';
import {toast} from '@sentry/scraps/toast';

import {InvestigationDetailFixture} from './fixtures';
import {useOpenRenameInvestigationModal} from './renameInvestigationModal';

const detailUrl = '/organizations/org-slug/notebooks/investigation-1/';
const investigation = {
  id: 'investigation-1',
  title: 'Investigate database latency',
  version: 3,
};

function OpenRename({title = investigation.title}: {title?: string}) {
  const openRenameModal = useOpenRenameInvestigationModal();
  return (
    <Button onClick={() => openRenameModal({...investigation, title})}>Rename</Button>
  );
}

async function openModal() {
  await userEvent.click(screen.getByRole('button', {name: 'Rename'}));
  return screen.findByRole('dialog');
}

describe('RenameInvestigationModal', () => {
  beforeEach(() => {
    jest.spyOn(toast, 'success').mockImplementation();
    jest.spyOn(toast, 'error').mockImplementation();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  it('prefills the displayed title', async () => {
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();

    expect(within(dialog).getByRole('textbox', {name: 'Title'})).toHaveValue(
      'Investigate database latency'
    );
  });

  it('rejects a title longer than 255 characters', async () => {
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture(),
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    const input = within(dialog).getByRole('textbox', {name: 'Title'});
    await userEvent.clear(input);
    await userEvent.paste('a'.repeat(256));
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('Investigation titles cannot be longer than 255 characters')
    ).toBeInTheDocument();
    expect(input).toHaveValue('a'.repeat(256));
    expect(renameRequest).not.toHaveBeenCalled();
  });

  it('renames, closes and shows a toast', async () => {
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture({title: 'Renamed investigation', version: 4}),
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    const input = within(dialog).getByRole('textbox', {name: 'Title'});
    await userEvent.clear(input);
    await userEvent.type(input, '  Renamed investigation  ');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(renameRequest).toHaveBeenCalledWith(
      detailUrl,
      expect.objectContaining({
        method: 'PUT',
        data: {title: 'Renamed investigation', notebookVersion: 3},
      })
    );
    expect(toast.success).toHaveBeenCalledWith('Investigation renamed.');
  });

  it('rejects an empty or whitespace-only title', async () => {
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture(),
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    const input = within(dialog).getByRole('textbox', {name: 'Title'});
    await userEvent.clear(input);
    await userEvent.type(input, '   ');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('Please set a title for this investigation')
    ).toBeInTheDocument();
    expect(renameRequest).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('closes without a request when the trimmed title is unchanged', async () => {
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture(),
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    await userEvent.type(within(dialog).getByRole('textbox', {name: 'Title'}), ' ');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    expect(renameRequest).not.toHaveBeenCalled();
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('rejects a title that was already over the limit when opened', async () => {
    const renameRequest = MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      body: InvestigationDetailFixture(),
    });
    render(<OpenRename title={'a'.repeat(256)} />);
    renderGlobalModal();

    const dialog = await openModal();
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    expect(
      await screen.findByText('Investigation titles cannot be longer than 255 characters')
    ).toBeInTheDocument();
    expect(renameRequest).not.toHaveBeenCalled();
  });

  it('shows a toast and keeps the modal open when the rename fails', async () => {
    MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      statusCode: 500,
      body: {detail: 'Internal Error'},
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    const input = within(dialog).getByRole('textbox', {name: 'Title'});
    await userEvent.clear(input);
    await userEvent.type(input, 'Renamed investigation');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('Unable to rename investigation.')
    );
    expect(screen.queryByText('Unable to rename investigation.')).not.toBeInTheDocument();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(input).toHaveValue('Renamed investigation');
    expect(toast.success).not.toHaveBeenCalled();
  });

  it('explains a stale version in a toast and keeps the modal open', async () => {
    MockApiClient.addMockResponse({
      url: detailUrl,
      method: 'PUT',
      statusCode: 409,
      body: {detail: 'Notebook version mismatch.'},
    });
    render(<OpenRename />);
    renderGlobalModal();

    const dialog = await openModal();
    const input = within(dialog).getByRole('textbox', {name: 'Title'});
    await userEvent.clear(input);
    await userEvent.type(input, 'Renamed investigation');
    await userEvent.click(within(dialog).getByRole('button', {name: 'Save'}));

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith(
        'Someone else changed this investigation while you were editing. Close this and try again.'
      )
    );
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('closes on Escape', async () => {
    render(<OpenRename />);
    renderGlobalModal();

    await openModal();
    await userEvent.keyboard('{Escape}');

    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
  });
});
