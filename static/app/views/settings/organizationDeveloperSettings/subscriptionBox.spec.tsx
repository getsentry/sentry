import type {ComponentProps} from 'react';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {SubscriptionBox} from './subscriptionBox';

function ExampleSubscriptionBox(props: Partial<ComponentProps<typeof SubscriptionBox>>) {
  return (
    <SubscriptionBox
      resource="issue"
      checked={false}
      selectedEvents={[]}
      disabledFromPermissions={false}
      onChange={jest.fn()}
      onEventChange={jest.fn()}
      isNew={false}
      {...props}
    />
  );
}

describe('SubscriptionBox', () => {
  it('renders a checkbox per event alongside the resource checkbox', () => {
    render(<ExampleSubscriptionBox selectedEvents={['issue.created']} />);

    expect(screen.getAllByRole('checkbox')).toHaveLength(6);
    expect(screen.getByRole('checkbox', {name: 'issue.created'})).toBeChecked();
    expect(screen.getByRole('checkbox', {name: 'issue.resolved'})).not.toBeChecked();
  });

  it('calls onChange prop when checking the resource checkbox', async () => {
    const onChange = jest.fn();
    render(<ExampleSubscriptionBox onChange={onChange} />);

    await userEvent.click(screen.getByRole('checkbox', {name: 'issue'}));
    expect(onChange).toHaveBeenCalledWith('issue', true);
  });

  it('calls onEventChange when toggling an event', async () => {
    const onChange = jest.fn();
    const onEventChange = jest.fn();
    render(<ExampleSubscriptionBox onChange={onChange} onEventChange={onEventChange} />);

    await userEvent.click(screen.getByRole('checkbox', {name: 'issue.resolved'}));
    expect(onEventChange).toHaveBeenCalledWith('issue.resolved', true);
    expect(onChange).not.toHaveBeenCalled();
  });

  it('disables the checkboxes from permissions', async () => {
    render(<ExampleSubscriptionBox disabledFromPermissions />);

    expect(screen.getByRole('checkbox', {name: 'issue'})).toBeDisabled();
    expect(screen.getByRole('checkbox', {name: 'issue.created'})).toBeDisabled();

    await userEvent.hover(screen.getByRole('checkbox', {name: 'issue'}));
    expect(
      await screen.findByText("Must have at least 'Read' permissions enabled for Event")
    ).toBeInTheDocument();
  });

  describe('error.created resource subscription', () => {
    it('checkbox disabled without integrations-event-hooks flag', async () => {
      render(<ExampleSubscriptionBox resource="error" />);

      expect(screen.getByRole('checkbox', {name: 'error'})).toBeDisabled();

      await userEvent.hover(screen.getByRole('checkbox', {name: 'error'}));
      expect(
        await screen.findByText(
          'Your organization does not have access to the error subscription resource.'
        )
      ).toBeInTheDocument();
    });

    it('checkbox visible with integrations-event-hooks flag', () => {
      render(<ExampleSubscriptionBox resource="error" />, {
        organization: OrganizationFixture({features: ['integrations-event-hooks']}),
      });

      expect(screen.getByRole('checkbox', {name: 'error'})).toBeEnabled();
    });
  });

  describe('preprod_artifact resource subscription', () => {
    it('renders preprod_artifact checkbox enabled', () => {
      render(<ExampleSubscriptionBox resource="preprod_artifact" />);

      expect(screen.getByRole('checkbox', {name: 'preprod_artifact'})).toBeEnabled();
    });
  });
});
