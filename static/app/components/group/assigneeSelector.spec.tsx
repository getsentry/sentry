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

  describe('trigger tooltip', () => {
    const frodo = UserFixture({id: '91', name: 'Frodo'});
    const frodoActor = {id: frodo.id, name: frodo.name, type: 'user' as const};

    function renderSelector({
      assignedTo = null,
      ...props
    }: Partial<React.ComponentProps<typeof AssigneeSelector>> & {
      assignedTo?: typeof frodoActor | null;
    } = {}) {
      render(
        <AssigneeSelector
          group={GroupFixture({assignedTo})}
          memberList={assignedTo ? [frodo] : []}
          assigneeLoading={false}
          handleAssigneeChange={jest.fn()}
          {...props}
        />
      );

      return screen.getByRole('button', {name: 'Modify issue assignee'});
    }

    it('describes the trigger as unassigned on keyboard focus', async () => {
      const trigger = renderSelector();

      await userEvent.tab();

      expect(trigger).toHaveFocus();
      expect(await screen.findByText('Unassigned')).toBeInTheDocument();
      expect(trigger).toHaveAccessibleDescription(/^Unassigned/);
    });

    it('describes the trigger with the assignee on keyboard focus', async () => {
      const trigger = renderSelector({assignedTo: frodoActor});

      await userEvent.tab();

      expect(trigger).toHaveFocus();
      expect(await screen.findByText('Assigned to Frodo')).toBeInTheDocument();
      expect(trigger).toHaveAccessibleDescription('Assigned to Frodo');
    });

    it('opens the assignee menu from the keyboard', async () => {
      const trigger = renderSelector();

      await userEvent.tab();
      await userEvent.keyboard('{Enter}');

      expect(trigger).toHaveAttribute('aria-expanded', 'true');
    });

    it('shows the assignee when the name is visible', async () => {
      renderSelector({assignedTo: frodoActor, showLabel: true});

      await userEvent.hover(screen.getByText('Frodo'));

      expect(await screen.findByText('Assigned to Frodo')).toBeInTheDocument();
    });

    it('shows the assignment reason', async () => {
      const trigger = renderSelector({
        assignedTo: frodoActor,
        assignmentDetails: {source: 'ownershipRule'},
      });

      await userEvent.hover(trigger);

      expect(await screen.findByText('Matching Issue Owners Rule')).toBeInTheDocument();
      expect(screen.getByText('Assigned to Frodo')).toBeInTheDocument();
    });

    it('shows when the assignee assigned themselves', async () => {
      const trigger = renderSelector({
        assignedTo: frodoActor,
        assignmentDetails: {actorLabel: 'Frodo', isSelfAssigned: true},
      });

      await userEvent.hover(trigger);

      expect(await screen.findByText('Self-assigned')).toBeInTheDocument();
    });

    it('shows who assigned the assignee', async () => {
      const trigger = renderSelector({
        assignedTo: frodoActor,
        assignmentDetails: {actorLabel: 'Sam'},
      });

      await userEvent.hover(trigger);
      const tooltipLine = await screen.findByText('By Sam');

      expect(tooltipLine.closest('[data-tooltip="true"]')?.textContent).toBe(
        'Assigned to FrodoBy Sam'
      );
    });
  });
});
