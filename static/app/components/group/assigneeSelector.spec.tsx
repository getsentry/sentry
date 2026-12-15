import {GroupFixture} from 'sentry-fixture/group';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {UserFixture} from 'sentry-fixture/user';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {AssigneeSelector} from './assigneeSelector';

describe('AssigneeSelector', () => {
  it('uses the assigned owner source as fallback tooltip details', async () => {
    const assignedUser = UserFixture({
      id: '91',
      email: 'frodo@example.com',
      name: 'Frodo',
    });
    const group = GroupFixture({
      assignedTo: {id: assignedUser.id, name: assignedUser.name, type: 'user'},
      owners: [{type: 'suspectCommit', owner: `user:${assignedUser.id}`, date_added: ''}],
    });

    render(
      <AssigneeSelector
        group={group}
        memberList={[assignedUser]}
        assigneeLoading={false}
        handleAssigneeChange={jest.fn()}
        showLabel
      />,
      {organization: OrganizationFixture({features: ['issue-priority-assignee-ui']})}
    );

    await userEvent.hover(await screen.findByText(assignedUser.name));
    const tooltipLine = await screen.findByText('Based on commit data');

    expect(tooltipLine.closest('[data-tooltip="true"]')?.textContent).toBe(
      `Assigned to ${assignedUser.name}Based on commit data`
    );
  });

  it('uses explicit empty assignment details instead of the owner source fallback', async () => {
    const assignedUser = UserFixture({
      id: '91',
      email: 'frodo@example.com',
      name: 'Frodo',
    });
    const group = GroupFixture({
      assignedTo: {id: assignedUser.id, name: assignedUser.name, type: 'user'},
      owners: [{type: 'suspectCommit', owner: `user:${assignedUser.id}`, date_added: ''}],
    });

    render(
      <AssigneeSelector
        group={group}
        memberList={[assignedUser]}
        assigneeLoading={false}
        handleAssigneeChange={jest.fn()}
        showLabel
        useOwnerAssignmentDetails={false}
      />
    );

    await userEvent.hover(await screen.findByText(assignedUser.name));
    const tooltipLine = await screen.findByText(`Assigned to ${assignedUser.name}`);

    expect(tooltipLine.closest('[data-tooltip="true"]')?.textContent).toBe(
      `Assigned to ${assignedUser.name}`
    );
  });

  it('shows the unassigned tooltip as the trigger description on keyboard focus', async () => {
    render(
      <AssigneeSelector
        group={GroupFixture({assignedTo: null})}
        memberList={[]}
        assigneeLoading={false}
        handleAssigneeChange={jest.fn()}
      />
    );

    await userEvent.tab();

    const trigger = screen.getByRole('button', {name: 'Modify issue assignee'});
    expect(trigger).toHaveFocus();
    expect(await screen.findByText('Unassigned')).toBeInTheDocument();
    expect(trigger).toHaveAccessibleDescription(/^Unassigned/);
  });

  it('shows the assigned tooltip as the trigger description on keyboard focus', async () => {
    const assignedUser = UserFixture({id: '91', name: 'Frodo'});

    render(
      <AssigneeSelector
        group={GroupFixture({
          assignedTo: {id: assignedUser.id, name: assignedUser.name, type: 'user'},
        })}
        memberList={[assignedUser]}
        assigneeLoading={false}
        handleAssigneeChange={jest.fn()}
      />
    );

    await userEvent.tab();

    const trigger = screen.getByRole('button', {name: 'Modify issue assignee'});
    expect(trigger).toHaveFocus();
    expect(await screen.findByText('Assigned to Frodo')).toBeInTheDocument();
    expect(trigger).toHaveAccessibleDescription('Assigned to Frodo');
  });

  it('opens the assignee menu from the keyboard', async () => {
    render(
      <AssigneeSelector
        group={GroupFixture({assignedTo: null})}
        memberList={[]}
        assigneeLoading={false}
        handleAssigneeChange={jest.fn()}
      />
    );

    await userEvent.tab();
    await userEvent.keyboard('{Enter}');

    expect(screen.getByRole('button', {name: 'Modify issue assignee'})).toHaveAttribute(
      'aria-expanded',
      'true'
    );
  });

  describe('assigned tooltip', () => {
    const assignedUser = UserFixture({id: '91', name: 'Frodo'});

    function renderAssigned(
      props: Partial<React.ComponentProps<typeof AssigneeSelector>> = {}
    ) {
      render(
        <AssigneeSelector
          group={GroupFixture({
            assignedTo: {id: assignedUser.id, name: assignedUser.name, type: 'user'},
          })}
          memberList={[assignedUser]}
          assigneeLoading={false}
          handleAssigneeChange={jest.fn()}
          {...props}
        />
      );
    }

    it('shows the assignee when the name is hidden', async () => {
      renderAssigned();

      await userEvent.hover(screen.getByRole('button', {name: 'Modify issue assignee'}));

      expect(await screen.findByText('Assigned to Frodo')).toBeInTheDocument();
    });

    it('shows the assignee when the name is visible', async () => {
      renderAssigned({showLabel: true});

      await userEvent.hover(screen.getByText('Frodo'));

      expect(await screen.findByText('Assigned to Frodo')).toBeInTheDocument();
    });

    it('shows the assignment reason', async () => {
      renderAssigned({assignmentDetails: {source: 'ownershipRule'}});

      await userEvent.hover(screen.getByRole('button', {name: 'Modify issue assignee'}));

      expect(await screen.findByText('Matching Issue Owners Rule')).toBeInTheDocument();
      expect(screen.getByText('Assigned to Frodo')).toBeInTheDocument();
    });

    it('shows when the assignee assigned themselves', async () => {
      renderAssigned({assignmentDetails: {actorLabel: 'Frodo', isSelfAssigned: true}});

      await userEvent.hover(screen.getByRole('button', {name: 'Modify issue assignee'}));

      expect(await screen.findByText('Self-assigned')).toBeInTheDocument();
    });

    it('shows who assigned the assignee', async () => {
      renderAssigned({assignmentDetails: {actorLabel: 'Sam'}});

      await userEvent.hover(screen.getByRole('button', {name: 'Modify issue assignee'}));
      const tooltipLine = await screen.findByText('By Sam');

      expect(tooltipLine.closest('[data-tooltip="true"]')?.textContent).toBe(
        'Assigned to FrodoBy Sam'
      );
    });
  });
});
