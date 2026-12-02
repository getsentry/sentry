import {UserFixture} from 'sentry-fixture/user';

import {
  act,
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';

import type {SavedFormula} from 'sentry/views/explore/hooks/useGetSavedFormulas';

import {SavedFormulasTable} from './savedFormulasTable';

function SavedFormulaFixture(params: Partial<SavedFormula> = {}): SavedFormula {
  return {
    id: '1',
    name: 'formula.apdex',
    dataset: 'spans',
    description: null,
    formula: '{count_satisfied} / count()',
    params: [],
    references: [{name: 'count_satisfied', value: 'count_if(`span.duration:<100`)'}],
    type: 'number',
    unit: null,
    prebuilt: false,
    createdBy: null,
    updatedBy: null,
    ...params,
  };
}

describe('SavedFormulasTable', () => {
  it('shows the creator of a user formula', async () => {
    const user = UserFixture({name: 'Creator'});
    render(
      <SavedFormulasTable
        formulas={[SavedFormulaFixture({createdBy: user, updatedBy: user})]}
        isError={false}
        isPending={false}
        sort={{field: 'name', kind: 'asc'}}
      />
    );

    await userEvent.hover(await screen.findByTestId('letter_avatar-avatar'));
    expect(await screen.findByText('Creator (foo@example.com)')).toBeInTheDocument();
  });

  it('does not show an editor for an unedited prebuilt formula', async () => {
    render(
      <SavedFormulasTable
        formulas={[SavedFormulaFixture({prebuilt: true})]}
        isError={false}
        isPending={false}
        sort={{field: 'name', kind: 'asc'}}
      />
    );

    expect(await screen.findByText('apdex')).toBeInTheDocument();
    expect(screen.queryByTestId('letter_avatar-avatar')).not.toBeInTheDocument();
  });

  it('shows the editor of an edited prebuilt formula', async () => {
    render(
      <SavedFormulasTable
        formulas={[
          SavedFormulaFixture({prebuilt: true, updatedBy: UserFixture({name: 'Editor'})}),
        ]}
        isError={false}
        isPending={false}
        sort={{field: 'name', kind: 'asc'}}
      />
    );

    await userEvent.hover(await screen.findByTestId('letter_avatar-avatar'));
    expect(
      await screen.findByText('Edited by Editor (foo@example.com)')
    ).toBeInTheDocument();
  });

  it('pushes the next sort and clears the cursor when sorting by name', async () => {
    const {router} = render(
      <SavedFormulasTable
        formulas={[SavedFormulaFixture()]}
        isError={false}
        isPending={false}
        sort={{field: 'name', kind: 'asc'}}
      />,
      {
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/explore/saved-formulas/',
            query: {cursor: '0:20:0', sort: 'name'},
          },
        },
      }
    );

    await userEvent.click(screen.getByText('Name'));
    await waitFor(() => expect(router.location.query).toEqual({sort: '-name'}));
    act(() => router.navigate(-1));

    expect(router.location.query).toEqual({cursor: '0:20:0', sort: 'name'});
  });

  it('lists the queries and dashboards that use a formula before deleting it', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/saved/',
      match: [MockApiClient.matchQuery({formula: 'formula.apdex'})],
      body: [
        {
          id: 10,
          name: 'Checkout apdex',
          dataset: 'spans',
          projects: [],
          query: [{mode: 'samples', query: '', fields: [], orderby: ''}],
        },
      ],
    });
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/',
      match: [MockApiClient.matchQuery({formula: 'formula.apdex'})],
      body: [{id: '7', title: 'Web health'}],
    });
    const deleteRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/explore/formulas/1/',
      method: 'DELETE',
    });

    render(
      <SavedFormulasTable
        formulas={[SavedFormulaFixture()]}
        isError={false}
        isPending={false}
        sort={{field: 'name', kind: 'asc'}}
      />
    );
    renderGlobalModal();

    await userEvent.click(screen.getByRole('button', {name: 'More options'}));
    await userEvent.click(await screen.findByRole('menuitemradio', {name: 'Delete'}));

    expect(await screen.findByRole('link', {name: 'Checkout apdex'})).toBeInTheDocument();
    expect(screen.getByRole('link', {name: 'Web health'})).toHaveAttribute(
      'href',
      '/organizations/org-slug/dashboard/7/'
    );

    await userEvent.click(screen.getByRole('button', {name: 'Delete Formula'}));
    await waitFor(() => expect(deleteRequest).toHaveBeenCalled());
  });
});
