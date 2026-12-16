import {useEffect} from 'react';

import {screen, userEvent, waitFor} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';

import {
  openAdminConfirmModal,
  type AdminConfirmRenderProps,
} from 'admin/components/adminConfirmationModal';

describe('Admin confirmation modal', () => {
  const mockOnConfirm = jest.fn();

  beforeEach(() => {
    jest.clearAllMocks();
  });

  const setTicketURL = async (url: string) => {
    await userEvent.clear(screen.getByRole('textbox', {name: 'TicketURL'}));
    await userEvent.type(screen.getByRole('textbox', {name: 'TicketURL'}), url);
  };

  const setNotes = async (notes: string) => {
    await userEvent.clear(screen.getByRole('textbox', {name: 'Notes'}));
    await userEvent.type(screen.getByRole('textbox', {name: 'Notes'}), notes);
  };

  it('renders default fields', () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm});
    renderGlobalModal();

    expect(screen.getByRole('textbox', {name: 'TicketURL'})).toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Notes'})).toBeInTheDocument();
  });

  it('closes from the header without confirming', async () => {
    openAdminConfirmModal({header: 'Title', onConfirm: mockOnConfirm});
    const {waitForModalToHide} = renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'Close Modal'}));

    await waitForModalToHide();
    expect(mockOnConfirm).not.toHaveBeenCalled();
  });

  it('obeys showAuditFields prop', () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm, showAuditFields: false});
    renderGlobalModal();

    expect(screen.queryByRole('textbox', {name: 'TicketURL'})).not.toBeInTheDocument();
    expect(screen.queryByRole('textbox', {name: 'Notes'})).not.toBeInTheDocument();
  });

  it('obeys showTicketURL prop', () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm, showTicketURL: false});
    renderGlobalModal();

    expect(screen.queryByRole('textbox', {name: 'TicketURL'})).not.toBeInTheDocument();
    expect(screen.getByRole('textbox', {name: 'Notes'})).toBeInTheDocument();
  });

  it('renders text content', () => {
    openAdminConfirmModal({
      onConfirm: mockOnConfirm,
      modalSpecificContent: 'random text',
    });
    renderGlobalModal();

    expect(screen.getByRole('dialog')).toHaveTextContent('random text');
  });

  it('renders jsx content', () => {
    openAdminConfirmModal({
      onConfirm: mockOnConfirm,
      modalSpecificContent: <div data-test-id="top-half-div">Hello</div>,
    });
    renderGlobalModal();

    expect(screen.getByTestId('top-half-div')).toBeInTheDocument();
  });

  it('lets render content decide what to confirm with', async () => {
    function ActionContent({onConfirm, setConfirmCallback}: AdminConfirmRenderProps) {
      useEffect(() => {
        setConfirmCallback(params => onConfirm?.({...params, extra: 'value'}));
      }, [onConfirm, setConfirmCallback]);
      return <div>Action content</div>;
    }

    openAdminConfirmModal({
      onConfirm: mockOnConfirm,
      renderModalSpecificContent: deps => <ActionContent {...deps} />,
    });
    const {waitForModalToHide} = renderGlobalModal();

    expect(await screen.findByText('Action content')).toBeInTheDocument();
    await setNotes('notes');
    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    expect(mockOnConfirm).toHaveBeenCalledWith({notes: 'notes', extra: 'value'});
    await waitForModalToHide();
  });

  it('passes notes and ticket url to parent', async () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm});
    renderGlobalModal();

    await setTicketURL('http://im.a.cool.website');
    await setNotes('notes');

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));

    expect(mockOnConfirm).toHaveBeenCalledWith({
      ticketURL: 'http://im.a.cool.website',
      notes: 'notes',
    });
  });

  it('keeps confirm enabled on initial render', () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm});
    renderGlobalModal();

    expect(screen.getByRole('button', {name: 'Confirm'})).toBeEnabled();
  });

  it.each(['1invalid', 'ttp://example.com'])(
    'shows the URL error on confirm and stays open for %s',
    async url => {
      openAdminConfirmModal({onConfirm: mockOnConfirm});
      renderGlobalModal();

      await setTicketURL(url);

      const confirmButton = screen.getByRole('button', {name: 'Confirm'});
      expect(confirmButton).toBeEnabled();
      await userEvent.click(confirmButton);

      expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();
      expect(screen.getByRole('dialog')).toBeInTheDocument();
      expect(mockOnConfirm).not.toHaveBeenCalled();
    }
  );

  it('clears the URL error once the URL is fixed', async () => {
    openAdminConfirmModal({onConfirm: mockOnConfirm});
    renderGlobalModal();

    await setTicketURL('1invalid');
    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    expect(await screen.findByText('Invalid ticket URL')).toBeInTheDocument();

    await setTicketURL('https://sentry.zendesk.com/agent/tickets/1234');
    await waitFor(() =>
      expect(screen.queryByText('Invalid ticket URL')).not.toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole('button', {name: 'Confirm'}));
    await waitFor(() =>
      expect(mockOnConfirm).toHaveBeenCalledWith({
        ticketURL: 'https://sentry.zendesk.com/agent/tickets/1234',
      })
    );
  });
});
