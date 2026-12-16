import {MemberFixture} from 'sentry-fixture/member';
import {OrganizationFixture} from 'sentry-fixture/organization';
import {TeamFixture} from 'sentry-fixture/team';
import {UptimeRuleFixture} from 'sentry-fixture/uptimeRule';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {renderGlobalModal} from 'sentry-test/renderGlobalModal';
import {selectEvent} from 'sentry-test/selectEvent';

import {OrganizationStore} from 'sentry/stores/organizationStore';

import {UptimeRulesEdit} from './edit';

describe('uptime/edit', () => {
  const organization = OrganizationFixture();
  const uptimeRule = UptimeRuleFixture({id: '42', projectSlug: 'uptime-project'});
  const params = {projectId: uptimeRule.projectSlug, ruleId: uptimeRule.id};
  const ruleEndpoint = `/projects/${organization.slug}/${params.projectId}/uptime/${params.ruleId}/`;

  beforeEach(() => {
    OrganizationStore.onUpdate(organization);
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/members/`,
      body: [MemberFixture()],
    });
    MockApiClient.addMockResponse({
      url: `/organizations/${organization.slug}/teams/`,
      body: [TeamFixture()],
    });
    MockApiClient.addMockResponse({url: ruleEndpoint, method: 'GET', body: uptimeRule});
  });

  it('loads the rule specified by the route params', async () => {
    render(
      <UptimeRulesEdit
        onChangeTitle={jest.fn()}
        organization={organization}
        params={params}
      />,
      {organization}
    );
    await screen.findByText('Configure Request');

    const url = screen.getByRole('textbox', {name: 'URL'});
    expect(url).toHaveValue(uptimeRule.url);

    const name = screen.getByRole('textbox', {name: 'Uptime rule name'});
    expect(name).toHaveValue(uptimeRule.name);

    await selectEvent.openMenu(screen.getByRole('combobox', {name: 'Owner'}));
    expect(
      screen.getByRole('option', {name: 'Foo Bar', selected: true})
    ).toBeInTheDocument();
  });

  it('deletes the rule and returns to the monitor list', async () => {
    const {router} = render(
      <UptimeRulesEdit
        onChangeTitle={jest.fn()}
        organization={organization}
        params={params}
      />,
      {organization}
    );
    await screen.findByText('Configure Request');

    const deleteRule = MockApiClient.addMockResponse({
      url: ruleEndpoint,
      method: 'DELETE',
    });

    renderGlobalModal();
    await userEvent.click(screen.getByRole('button', {name: 'Delete Rule'}));
    const modal = await screen.findByRole('dialog');
    await userEvent.click(within(modal).getByRole('button', {name: 'Delete Rule'}));
    expect(deleteRule).toHaveBeenCalled();
    await waitFor(() => {
      expect(router.location.pathname).toBe(
        `/organizations/${organization.slug}/monitors/`
      );
    });
  });
});
