import {OrganizationFixture} from 'sentry-fixture/organization';

import {render, screen, userEvent} from 'sentry-test/reactTestingLibrary';

import {defaultFormOptions, useScrapsForm} from '@sentry/scraps/form';

import {ScmProjectDetailsCore} from './scmProjectDetailsCore';
import {
  SCM_PROJECT_DETAILS_DEFAULT_VALUES,
  scmProjectDetailsSchema,
} from './scmProjectDetailsForm';

const organization = OrganizationFixture();

function Core({
  defaultTeamSlug,
  isOrgMemberWithNoAccess = false,
  onSubmit = jest.fn(),
}: {
  defaultTeamSlug: string | undefined;
  isOrgMemberWithNoAccess?: boolean;
  onSubmit?: jest.Mock;
}) {
  const form = useScrapsForm({
    ...defaultFormOptions,
    defaultValues: SCM_PROJECT_DETAILS_DEFAULT_VALUES,
    validators: {onDynamic: scmProjectDetailsSchema},
    onSubmit: ({value}) => onSubmit(value),
  });
  return (
    <form.AppForm form={form}>
      <ScmProjectDetailsCore
        defaultProjectName="my-project"
        defaultTeamSlug={defaultTeamSlug}
        isOrgMemberWithNoAccess={isOrgMemberWithNoAccess}
      />
      <form.SubmitButton>Create</form.SubmitButton>
    </form.AppForm>
  );
}

describe('ScmProjectDetailsCore', () => {
  it('shows the default project name until the user edits it', async () => {
    const onSubmit = jest.fn();
    render(<Core defaultTeamSlug="my-team" onSubmit={onSubmit} />, {organization});

    const projectName = screen.getByRole('textbox', {name: 'Project name'});
    expect(projectName).toHaveValue('my-project');
    expect(screen.getByRole('combobox', {name: 'Team'})).toBeInTheDocument();

    await userEvent.clear(projectName);
    await userEvent.type(projectName, 'My API');
    expect(projectName).toHaveValue('my-api');

    await userEvent.click(screen.getByRole('button', {name: 'Create'}));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({projectName: 'my-api', teamSlug: undefined})
    );
  });

  it('requires a team when there is no admin team to default to', async () => {
    const onSubmit = jest.fn();
    render(<Core defaultTeamSlug={undefined} onSubmit={onSubmit} />, {organization});

    await userEvent.click(screen.getByRole('button', {name: 'Create'}));

    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByRole('combobox', {name: 'Team'})).toHaveAttribute(
      'aria-invalid',
      'true'
    );
    expect(await screen.findByText('Please select a team')).toBeInTheDocument();
  });

  it('hides the team selector for a no-access member', () => {
    render(<Core isOrgMemberWithNoAccess defaultTeamSlug={undefined} />, {organization});

    expect(screen.getByRole('textbox', {name: 'Project name'})).toBeInTheDocument();
    expect(screen.queryByRole('combobox', {name: 'Team'})).not.toBeInTheDocument();
  });
});
