import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {
  defaultInviteProps,
  InviteMembersContext,
  type InviteMembersContextValue,
} from './inviteMembersContext';
import {InviteMembersFooter} from './inviteMembersFooter';

function ExampleInviteMembersFooter(props: Partial<InviteMembersContextValue>) {
  return (
    <InviteMembersContext value={{...defaultInviteProps, ...props, willInvite: true}}>
      <InviteMembersFooter canSend />
    </InviteMembersContext>
  );
}

describe('InviteRowControlNew', () => {
  it('disables send button when there are no emails', () => {
    render(<ExampleInviteMembersFooter />);

    const sendButton = screen.getByLabelText(/send invite/i);
    expect(sendButton).toBeDisabled();
  });

  it('enables send button when there are emails', async () => {
    const mockSetInviteStatus = jest.fn();
    const mockSendInvites = jest.fn();
    render(
      <ExampleInviteMembersFooter
        invites={[
          {
            email: 'moo-deng@email.com',
            role: 'member',
            teams: new Set<string>(['moo-deng']),
          },
        ]}
        setInviteStatus={mockSetInviteStatus}
        sendInvites={mockSendInvites}
      />
    );

    const sendButton = screen.getByRole('button', {name: 'Send invite'});
    expect(sendButton).toBeEnabled();
    await userEvent.click(sendButton);
    expect(mockSetInviteStatus).toHaveBeenCalled();
    expect(mockSendInvites).toHaveBeenCalled();
  });

  it('displays correct status message for sent invites', () => {
    render(
      <ExampleInviteMembersFooter
        complete
        inviteStatus={{'moo-deng': {sent: true}, 'moo-waan': {sent: true}}}
      />
    );
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(
      screen.getByRole('alert', {name: textWithMarkupMatcher('2 invites sent')})
    ).toBeInTheDocument();
  });

  it('displays correct status message for failed invites', () => {
    render(
      <ExampleInviteMembersFooter
        complete
        inviteStatus={{
          'moo-deng': {sent: false, error: 'Error'},
          'moo-waan': {sent: false, error: 'Error'},
        }}
      />
    );
    expect(screen.getAllByRole('alert')).toHaveLength(1);
    expect(
      screen.getByRole('alert', {name: textWithMarkupMatcher('2 invites failed to send')})
    ).toBeInTheDocument();
  });

  it('displays correct status message for sent and failed invites', () => {
    render(
      <ExampleInviteMembersFooter
        complete
        inviteStatus={{
          'moo-deng': {sent: true},
          'moo-waan': {sent: true},
          'moo-toon': {sent: false, error: 'Error'},
        }}
      />
    );
    expect(screen.getAllByRole('alert')).toHaveLength(2);
    expect(
      screen.getByRole('alert', {name: textWithMarkupMatcher('2 invites sent')})
    ).toBeInTheDocument();
    expect(
      screen.getByRole('alert', {name: textWithMarkupMatcher('1 invite failed to send')})
    ).toBeInTheDocument();
  });
});
