import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
} from 'sentry-test/reactTestingLibrary';
import {selectEvent} from 'sentry-test/selectEvent';

import {toast} from '@sentry/scraps/toast';

import {RequestError} from 'sentry/utils/requestError/requestError';

import {BackendJsonSubmitForm} from './backendJsonSubmitForm';
import type {JsonFormAdapterFieldConfig} from './types';

const org = OrganizationFixture();

describe('BackendJsonSubmitForm', () => {
  const onSubmit = jest.fn().mockResolvedValue({});

  beforeEach(() => {
    jest.spyOn(toast, 'error');
  });

  afterEach(() => {
    jest.clearAllMocks();
    MockApiClient.clearMockResponses();
  });

  describe('basic field rendering', () => {
    it('renders boolean field as Switch', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'sync_enabled',
              type: 'boolean',
              label: 'Enable Sync',
              help: 'Toggle sync on or off',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByText('Enable Sync')).toBeInTheDocument();
      expect(screen.getByRole('checkbox')).toBeInTheDocument();
    });

    it('renders text field as Input', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'webhook_url',
              type: 'string',
              label: 'Webhook URL',
              default: 'https://example.com',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByText('Webhook URL')).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: /webhook url/i})).toHaveValue(
        'https://example.com'
      );
    });

    it('renders textarea field', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'description',
              type: 'textarea',
              label: 'Description',
              default: 'Hello world',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByText('Description')).toBeInTheDocument();
      expect(screen.getByRole('textbox', {name: /description/i})).toHaveValue(
        'Hello world'
      );
    });

    it('renders select field with options', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'priority',
              type: 'select',
              label: 'Priority',
              choices: [
                ['high', 'High'],
                ['medium', 'Medium'],
                ['low', 'Low'],
              ],
              default: 'medium',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByText('Priority')).toBeInTheDocument();
      expect(screen.getByText('Medium')).toBeInTheDocument();
    });

    it('renders multiple fields together', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {name: 'title', type: 'string', label: 'Title'},
            {name: 'description', type: 'textarea', label: 'Description'},
            {
              name: 'priority',
              type: 'select',
              label: 'Priority',
              choices: [['high', 'High']],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByText('Title')).toBeInTheDocument();
      expect(screen.getByText('Description')).toBeInTheDocument();
      expect(screen.getByText('Priority')).toBeInTheDocument();
    });

    it('handles disabled fields', () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title', disabled: true}]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByRole('textbox', {name: /title/i})).toBeDisabled();
    });

    it('disables all fields when disabled', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {name: 'title', type: 'string', label: 'Title'},
            {
              name: 'priority',
              type: 'select',
              label: 'Priority',
              choices: [['high', 'High']],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
          disabled
        />,
        {organization: org}
      );

      expect(screen.getByRole('textbox', {name: /title/i})).toBeDisabled();
      expect(screen.getByRole('combobox', {name: 'Priority'})).toBeDisabled();
      expect(screen.getByRole('button', {name: 'Save'})).toBeDisabled();
    });

    it('does not disable field when disabledReason is set without disabled', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'title',
              type: 'string',
              label: 'Title',
              disabled: false,
              disabledReason: 'Not editable right now',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByRole('textbox', {name: /title/i})).toBeEnabled();
      expect(screen.queryByRole('img', {name: 'Disabled'})).not.toBeInTheDocument();
    });

    it('converts disabledReason to disabled string', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'title',
              type: 'string',
              label: 'Title',
              disabled: true,
              disabledReason: 'Not editable right now',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByRole('textbox', {name: /title/i})).toBeDisabled();

      const lockIcon = screen.getByRole('img', {name: 'Disabled'});
      expect(lockIcon).toBeInTheDocument();

      await userEvent.hover(lockIcon);

      await waitFor(() => {
        expect(screen.getByText('Not editable right now')).toBeInTheDocument();
      });
    });
  });

  describe('submission', () => {
    it('submit button calls onSubmit with all field values', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {name: 'title', type: 'string', label: 'Title', default: 'My Issue'},
            {
              name: 'priority',
              type: 'select',
              label: 'Priority',
              choices: [
                ['high', 'High'],
                ['low', 'Low'],
              ],
              default: 'high',
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({title: 'My Issue', priority: 'high'})
        );
      });
    });

    it('blocks submission when required fields are empty', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title', required: true}]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      expect(onSubmit).not.toHaveBeenCalled();
    });

    it('blocks submission when a required multi-select field is empty', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'labels',
              type: 'select',
              label: 'Labels',
              multiple: true,
              required: true,
              choices: [['bug', 'Bug']],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      expect(onSubmit).not.toHaveBeenCalled();
    });

    it('blocks submission when required fields contain only whitespace', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title', required: true}]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.type(screen.getByRole('textbox', {name: /title/i}), '   ');
      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      expect(onSubmit).not.toHaveBeenCalled();
      expect(screen.getByText('This field is required')).toBeInTheDocument();
    });

    it.each([
      [{non_field_errors: ['Issues are disabled']}, 'Issues are disabled'],
      [{nonFieldErrors: ['Issues are disabled']}, 'Issues are disabled'],
      [{title: ['Title is invalid']}, 'Title is invalid'],
      [{repo: 'Organization not found'}, 'Organization not found'],
      [{detail: 'Something went wrong'}, 'Something went wrong'],
      [{detail: {message: 'Something went wrong'}}, 'Something went wrong'],
      [{detail: 'Internal Error', errorId: '1234567890abcdef'}, 'Internal Error'],
      [{}, 'An error occurred while submitting'],
    ])('shows error toast on submit failure %#', async (responseJSON, expected) => {
      const error = new RequestError('POST', '/api/test/', new Error('Bad Request'));
      error.responseJSON = responseJSON;
      const failingSubmit = jest.fn().mockRejectedValue(error);

      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title', default: 'Test'}]}
          onSubmit={failingSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(toast.error).toHaveBeenCalledWith(expected);
      });
    });

    it('renders blank fields as nothing but disables submit', () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'error', type: 'blank', label: 'Error'}]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      expect(screen.getByRole('button', {name: 'Create'})).toBeDisabled();
    });

    it('respects submitDisabled prop', () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title'}]}
          onSubmit={onSubmit}
          submitLabel="Create"
          submitDisabled
        />,
        {organization: org}
      );

      expect(screen.getByRole('button', {name: 'Create'})).toBeDisabled();
    });

    it('shows loading indicator when isLoading', () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title'}]}
          onSubmit={onSubmit}
          submitLabel="Create"
          isLoading
        />,
        {organization: org}
      );

      expect(screen.getByTestId('loading-indicator')).toBeInTheDocument();
      expect(screen.queryByRole('textbox', {name: /title/i})).not.toBeInTheDocument();
    });

    it('supports initialValues override', () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {name: 'title', type: 'string', label: 'Title', default: 'Default Title'},
          ]}
          initialValues={{title: 'Overridden Title'}}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      expect(screen.getByRole('textbox', {name: /title/i})).toHaveValue(
        'Overridden Title'
      );
    });

    it('preserves explicit null initialValues over field defaults', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'priority',
              type: 'select',
              label: 'Priority',
              choices: [
                ['high', 'High'],
                ['medium', 'Medium'],
                ['low', 'Low'],
              ],
              default: 'medium',
            },
          ]}
          initialValues={{priority: null}}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({priority: null}));
      });
    });

    it('renders footer with SubmitButton when footer prop provided', () => {
      render(
        <BackendJsonSubmitForm
          fields={[{name: 'title', type: 'string', label: 'Title'}]}
          onSubmit={onSubmit}
          submitLabel="Create"
          footer={({SubmitButton, disabled}) => (
            <div data-test-id="custom-footer">
              <SubmitButton disabled={disabled}>Custom Submit</SubmitButton>
            </div>
          )}
        />,
        {organization: org}
      );

      expect(screen.getByTestId('custom-footer')).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Custom Submit'})).toBeInTheDocument();
    });
  });

  describe('select variants', () => {
    describe.each(['static', 'async'] as const)('%s multi-select values', variant => {
      it.each([
        {name: 'empty string default', defaultValue: '', selectedValues: []},
        {name: 'null default', defaultValue: null, selectedValues: []},
        {name: 'missing default', defaultValue: undefined, selectedValues: []},
        {name: 'scalar string default', defaultValue: 'bug', selectedValues: ['bug']},
        {name: 'scalar numeric default', defaultValue: 0, selectedValues: [0]},
        {name: 'array default', defaultValue: ['bug', 0], selectedValues: ['bug', 0]},
        {
          name: 'empty string initial value',
          defaultValue: ['bug'],
          initialValues: {labels: ''},
          selectedValues: [],
        },
        {
          name: 'null initial value',
          defaultValue: ['bug'],
          initialValues: {labels: null},
          selectedValues: [],
        },
        {
          name: 'scalar string initial value',
          defaultValue: [],
          initialValues: {labels: 'bug'},
          selectedValues: ['bug'],
        },
        {
          name: 'scalar numeric initial value',
          defaultValue: [],
          initialValues: {labels: 0},
          selectedValues: [0],
        },
      ])('handles $name', async ({defaultValue, initialValues, selectedValues}) => {
        render(
          <BackendJsonSubmitForm
            fields={[
              {
                name: 'labels',
                type: 'select',
                label: 'Labels',
                multiple: true,
                default: defaultValue,
                choices: [
                  ['bug', 'Bug'],
                  [0, 'Zero'],
                  ['feature', 'Feature'],
                ],
                url: variant === 'async' ? '/search' : undefined,
              },
            ]}
            initialValues={initialValues}
            onSubmit={onSubmit}
            submitLabel="Create"
          />,
          {organization: org}
        );

        for (const [value, label] of [
          ['bug', 'Bug'],
          [0, 'Zero'],
        ] as const) {
          if (selectedValues.some(selectedValue => selectedValue === value)) {
            expect(await screen.findByText(label)).toBeInTheDocument();
          } else {
            expect(screen.queryByText(label)).not.toBeInTheDocument();
          }
        }

        await selectEvent.select(
          screen.getByRole('combobox', {name: 'Labels'}),
          'Feature'
        );
        await userEvent.click(screen.getByRole('button', {name: 'Create'}));

        await waitFor(() => {
          expect(onSubmit).toHaveBeenCalledWith({labels: [...selectedValues, 'feature']});
        });
      });
    });

    it('preserves numeric choice values', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'externalIssue',
              type: 'select',
              label: 'Issue',
              choices: [[25, '#25 Example issue']],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Link"
        />,
        {organization: org}
      );

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Issue'}),
        '#25 Example issue'
      );
      await userEvent.click(screen.getByRole('button', {name: 'Link'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({externalIssue: 25})
        );
      });
    });

    it('renders multi-select field and allows multiple selections', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'labels',
              type: 'select',
              label: 'Labels',
              multiple: true,
              choices: [
                ['bug', 'bug'],
                ['feature', 'feature'],
                ['docs', 'docs'],
              ],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await selectEvent.select(screen.getByRole('combobox', {name: 'Labels'}), 'bug');
      await selectEvent.select(screen.getByRole('combobox', {name: 'Labels'}), 'feature');

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({labels: ['bug', 'feature']})
        );
      });
    });

    it('renders async select with static choices before search', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              choices: [
                ['repo-1', 'My Repo'],
                ['repo-2', 'Other Repo'],
              ],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      // Open the select — static choices should be available
      await userEvent.click(screen.getByRole('combobox', {name: 'Repository'}));
      expect(await screen.findByText('My Repo')).toBeInTheDocument();
      expect(screen.getByText('Other Repo')).toBeInTheDocument();
    });

    it('prefetches async select options and searches when the user types', async () => {
      MockApiClient.addMockResponse({url: '/search', body: []});
      const prefetchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [MockApiClient.matchQuery({field: 'repo', query: ''})],
        body: [{value: 'my-org/prefetched-repo', label: 'prefetched-repo'}],
      });
      const searchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [MockApiClient.matchQuery({field: 'repo', query: 'searched'})],
        body: [{value: 'my-org/searched-repo', label: 'searched-repo'}],
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              choices: [],
              prefetch: true,
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await waitFor(() => expect(prefetchResponse).toHaveBeenCalled());

      const textbox = screen.getByRole('combobox', {name: 'Repository'});
      await userEvent.click(textbox);
      expect(await screen.findByText('prefetched-repo')).toBeInTheDocument();

      await userEvent.type(textbox, 'searched');

      await waitFor(() => expect(searchResponse).toHaveBeenCalled());
      expect(await screen.findByText('searched-repo')).toBeInTheDocument();
    });

    it('shows a default that the prefetched options do not include', async () => {
      const searchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [MockApiClient.matchQuery({field: 'repo', query: ''})],
        body: [{value: 'my-org/recent-repo', label: 'recent-repo'}],
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              default: 'my-org/older-repo',
              choices: [
                ['my-org/older-repo', 'older-repo'],
                ['my-org/unselected-repo', 'unselected-repo'],
              ],
              prefetch: true,
              required: true,
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await waitFor(() => expect(searchResponse).toHaveBeenCalled());
      expect(await screen.findByText('older-repo')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('combobox', {name: 'Repository'}));
      expect(await screen.findByRole('option', {name: 'older-repo'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'recent-repo'})).toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'unselected-repo'})
      ).not.toBeInTheDocument();
    });

    it('shows the default and the error when the prefetch fails', async () => {
      MockApiClient.addMockResponse({
        url: '/search',
        statusCode: 429,
        body: {detail: 'Rate limit exceeded'},
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              default: 'my-org/saved-repo',
              choices: [['my-org/saved-repo', 'saved-repo']],
              prefetch: true,
              required: true,
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      expect(await screen.findByText('Rate limit exceeded')).toBeInTheDocument();
      expect(screen.getByText('saved-repo')).toBeInTheDocument();
    });

    it('keeps the default visible after an abandoned search', async () => {
      MockApiClient.addMockResponse({url: '/search', body: []});
      const searchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [MockApiClient.matchQuery({field: 'repo', query: 'other'})],
        body: [{value: 'my-org/other-repo', label: 'other-repo'}],
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              default: 'my-org/saved-repo',
              choices: [['my-org/saved-repo', 'saved-repo']],
              prefetch: true,
              required: true,
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await userEvent.type(screen.getByRole('combobox', {name: 'Repository'}), 'other');
      expect(await screen.findByRole('option', {name: 'other-repo'})).toBeInTheDocument();
      expect(searchResponse).toHaveBeenCalled();

      await userEvent.tab();
      expect(await screen.findByText('saved-repo')).toBeInTheDocument();
    });

    it('only waits for the fields declared as prefetch dependencies', async () => {
      const prefetchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [
          MockApiClient.matchQuery({
            field: 'labels',
            query: '',
            repo: 'my-org/my-repo',
            project: '',
          }),
        ],
        body: [{value: 'bug', label: 'bug'}],
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {name: 'repo', type: 'select', label: 'Repository', updatesForm: true},
            {name: 'project', type: 'select', label: 'Project', updatesForm: true},
            {
              name: 'labels',
              type: 'select',
              label: 'Labels',
              url: '/search',
              prefetch: true,
              dependsOn: ['repo'],
            },
          ]}
          dynamicFieldValues={{repo: 'my-org/my-repo', project: ''}}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await waitFor(() => expect(prefetchResponse).toHaveBeenCalled());
    });

    it('async select fetches from URL on search', async () => {
      // Catch-all for unmatched queries
      MockApiClient.addMockResponse({url: '/search', body: []});
      const searchResponse = MockApiClient.addMockResponse({
        url: '/search',
        match: [MockApiClient.matchQuery({field: 'repo', query: 'test'})],
        body: [{value: 'my-org/test-repo', label: 'test-repo'}],
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              choices: [],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      const textbox = screen.getByRole('combobox', {name: 'Repository'});
      await userEvent.click(textbox);
      await userEvent.type(textbox, 'test');

      await waitFor(() => expect(searchResponse).toHaveBeenCalled());
      expect(await screen.findByText('test-repo')).toBeInTheDocument();
    });

    it('async select gracefully handles non-array API response', async () => {
      // Simulate backend returning HTML error page or non-array response
      MockApiClient.addMockResponse({
        url: '/search',
        body: '<html>502 Bad Gateway</html>',
      });

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'repo',
              type: 'select',
              label: 'Repository',
              url: '/search',
              choices: [['fallback', 'Fallback Repo']],
            },
          ]}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      const textbox = screen.getByRole('combobox', {name: 'Repository'});
      await userEvent.click(textbox);
      await userEvent.type(textbox, '123');

      // Should not crash — falls back to empty options
      await waitFor(() => {
        // The select should still be interactive (no crash)
        expect(screen.getByRole('combobox', {name: 'Repository'})).toBeInTheDocument();
      });
    });
  });

  describe('dynamic fields', () => {
    it('calls onFieldChange when updatesForm field changes', async () => {
      const onFieldChange = jest.fn();

      render(
        <BackendJsonSubmitForm
          fields={[
            {
              name: 'project',
              type: 'select',
              label: 'Project',
              choices: [
                ['proj-1', 'Project 1'],
                ['proj-2', 'Project 2'],
              ],
              updatesForm: true,
            },
          ]}
          onSubmit={onSubmit}
          onFieldChange={onFieldChange}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Project'}),
        'Project 1'
      );

      expect(onFieldChange).toHaveBeenCalledWith('project', 'proj-1');
    });

    it('keeps current values when fields change unless a select value is no longer valid', async () => {
      const firstFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'title',
          type: 'string' as const,
          label: 'Title',
          default: 'Original title',
        },
        {
          name: 'priority',
          type: 'select' as const,
          label: 'Priority',
          choices: [
            ['low', 'Low'],
            ['high', 'High'],
          ],
          default: 'low',
        },
      ];
      const secondFields: JsonFormAdapterFieldConfig[] = [
        {name: 'title', type: 'string', label: 'Title', default: 'Server title'},
        {
          name: 'priority',
          type: 'select',
          label: 'Priority',
          choices: [['high', 'High']],
          default: 'high',
        },
      ];

      const {rerender} = render(
        <BackendJsonSubmitForm
          fields={firstFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      const titleInput = screen.getByRole('textbox', {name: /title/i});
      await userEvent.clear(titleInput);
      await userEvent.type(titleInput, 'User title');

      rerender(
        <BackendJsonSubmitForm
          fields={secondFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />
      );

      await waitFor(() => {
        expect(screen.getByRole('textbox', {name: /title/i})).toHaveValue('User title');
      });
      expect(screen.getByText('High')).toBeInTheDocument();

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({title: 'User title', priority: 'high'})
        );
      });
    });

    it('resets static select values when fields change and choices become empty', async () => {
      const firstFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'version',
          type: 'select',
          label: 'Version',
          choices: [['v1', 'Version 1']],
          default: 'v1',
        },
      ];
      const secondFields: JsonFormAdapterFieldConfig[] = [
        {name: 'version', type: 'select', label: 'Version', choices: []},
      ];

      const {rerender} = render(
        <BackendJsonSubmitForm
          fields={firstFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      rerender(
        <BackendJsonSubmitForm
          fields={secondFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({version: null}));
      });
    });

    it('keeps valid multi-select values when fields change and some selections are no longer valid', async () => {
      const firstFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'labels',
          type: 'select',
          label: 'Labels',
          multiple: true,
          choices: [
            ['bug', 'Bug'],
            ['feature', 'Feature'],
            ['docs', 'Docs'],
          ],
        },
      ];
      const secondFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'labels',
          type: 'select',
          label: 'Labels',
          multiple: true,
          choices: [
            ['bug', 'Bug'],
            ['docs', 'Docs'],
          ],
        },
      ];

      const {rerender} = render(
        <BackendJsonSubmitForm
          fields={firstFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await selectEvent.select(screen.getByRole('combobox', {name: 'Labels'}), 'Bug');
      await selectEvent.select(screen.getByRole('combobox', {name: 'Labels'}), 'Feature');

      rerender(
        <BackendJsonSubmitForm
          fields={secondFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({labels: ['bug']}));
      });
    });

    it('keeps async select values that are absent from static choices when fields change', async () => {
      const firstFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'repo',
          type: 'select' as const,
          label: 'Repository',
          url: '/search',
          choices: [
            ['initial', 'Initial Repo'],
            ['async-repo', 'Async Repo'],
          ],
          default: 'initial',
        },
      ];
      const secondFields: JsonFormAdapterFieldConfig[] = [
        {
          name: 'repo',
          type: 'select',
          label: 'Repository',
          url: '/search',
          choices: [['other', 'Other Repo']] as Array<[string, string]>,
          default: 'other',
        },
      ];

      const {rerender} = render(
        <BackendJsonSubmitForm
          fields={firstFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />,
        {organization: org}
      );

      await selectEvent.select(
        screen.getByRole('combobox', {name: 'Repository'}),
        'Async Repo'
      );

      rerender(
        <BackendJsonSubmitForm
          fields={secondFields}
          onSubmit={onSubmit}
          submitLabel="Create"
        />
      );

      await userEvent.click(screen.getByRole('button', {name: 'Create'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({repo: 'async-repo'})
        );
      });
    });
  });

  describe('table adapter', () => {
    const tableField = {
      name: 'service_table',
      type: 'table' as const,
      label: 'Services',
      columnKeys: ['service', 'key'],
      columnLabels: {service: 'Service', key: 'Integration Key'},
      addButtonText: 'Add Service',
      confirmDeleteMessage: 'Delete this service?',
    };

    it('renders table with add button', () => {
      render(
        <BackendJsonSubmitForm
          fields={[tableField]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(screen.getByRole('button', {name: /Add Service/})).toBeInTheDocument();
    });

    it('can add a row, fill cells, and submit', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[tableField]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: /Add Service/}));

      const inputs = screen.getAllByRole('textbox');
      await userEvent.type(inputs[0]!, 'PagerDuty');
      await userEvent.type(inputs[1]!, 'abc123');

      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({
            service_table: expect.arrayContaining([
              expect.objectContaining({service: 'PagerDuty', key: 'abc123'}),
            ]),
          })
        );
      });
    });

    it('can delete a row with confirmation and submit', async () => {
      renderGlobalModal();

      render(
        <BackendJsonSubmitForm
          fields={[
            {...tableField, default: [{id: '1', service: 'Existing', key: 'xyz'}]},
          ]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      await userEvent.click(screen.getByRole('button', {name: 'Delete'}));
      await userEvent.click(await screen.findByRole('button', {name: 'Confirm'}));

      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({service_table: []})
        );
      });
    });
  });

  describe('choice_mapper adapter', () => {
    const choiceMapperField = {
      name: 'status_mapping',
      type: 'choice_mapper' as const,
      label: 'Status Mapping',
      addButtonText: 'Add Repo',
      addDropdown: {
        items: [
          {value: 'repo1', label: 'my-org/repo1'},
          {value: 'repo2', label: 'my-org/repo2'},
        ],
      },
      columnLabels: {on_resolve: 'When Resolved'},
      mappedColumnLabel: 'Repository',
      mappedSelectors: {
        on_resolve: {
          choices: [
            ['closed', 'Closed'],
            ['open', 'Open'],
          ] as Array<[string, string]>,
        },
      },
    };

    it('renders with add button', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[choiceMapperField]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      expect(await screen.findByText('Add Repo')).toBeInTheDocument();
    });

    it('can add a row, fill column, and submit', async () => {
      render(
        <BackendJsonSubmitForm
          fields={[choiceMapperField]}
          onSubmit={onSubmit}
          submitLabel="Save"
        />,
        {organization: org}
      );

      // Add a repo
      await userEvent.click(screen.getByText('Add Repo'));
      await userEvent.click(await screen.findByRole('option', {name: 'my-org/repo1'}));

      // Fill the column selector
      await userEvent.click(screen.getByText('Select...'));
      await userEvent.click(await screen.findByText('Closed'));

      await userEvent.click(screen.getByRole('button', {name: 'Save'}));

      await waitFor(() => {
        expect(onSubmit).toHaveBeenCalledWith(
          expect.objectContaining({status_mapping: {repo1: {on_resolve: 'closed'}}})
        );
      });
    });
  });
});
