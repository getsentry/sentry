import {DashboardFixture} from 'sentry-fixture/dashboard';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  render,
  renderGlobalModal,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {DatasetSource} from 'sentry/utils/discover/types';
import {useCustomMeasurements} from 'sentry/utils/useCustomMeasurements';
import {DisplayType, WidgetType} from 'sentry/views/dashboards/types';
import {WidgetBuilderProvider} from 'sentry/views/dashboards/widgetBuilder/contexts/widgetBuilderContext';
import {
  useSpanItemAttributes,
  useTraceItemDatasetAttributes,
  useTraceMetricItemAttributes,
} from 'sentry/views/explore/hooks/useTraceItemAttributes';

import {WidgetBuilderSlideout} from './widgetBuilderSlideout';

jest.mock('sentry/utils/useCustomMeasurements');
jest.mock('sentry/views/explore/hooks/useTraceItemAttributes');
describe('WidgetBuilderSlideout', () => {
  let organization!: ReturnType<typeof OrganizationFixture>;
  beforeEach(() => {
    jest.spyOn(toast, 'error').mockClear();
    organization = OrganizationFixture();

    jest.mocked(useCustomMeasurements).mockReturnValue({customMeasurements: {}});

    jest
      .mocked(useTraceItemDatasetAttributes)
      .mockReturnValue({attributes: {}, secondaryAliases: {}, isLoading: false});
    jest
      .mocked(useSpanItemAttributes)
      .mockReturnValue({attributes: {}, secondaryAliases: {}, isLoading: false});
    jest
      .mocked(useTraceMetricItemAttributes)
      .mockReturnValue({attributes: {}, secondaryAliases: {}, isLoading: false});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      body: [],
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/widgets/',
      method: 'POST',
      statusCode: 200,
    });

    MockApiClient.addMockResponse({url: '/organizations/org-slug/tags/', body: []});

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/events/',
      body: {data: [], meta: {fields: {}, units: {}}},
    });

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/trace-items/attributes/',
      body: [],
    });
  });

  afterEach(() => {
    jest.clearAllMocks();
  });

  it('should show the sort by step if the widget is a chart and there are fields selected', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              field: ['project'],
              yAxis: ['count()'],
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    expect(await screen.findByText('Sort by')).toBeInTheDocument();
    expect(await screen.findByText('Limit to 5 results')).toBeInTheDocument();
    expect(await screen.findByText('High to low')).toBeInTheDocument();
    expect(await screen.findByText('(Required)')).toBeInTheDocument();
  });

  it('should show the sort by step if the widget is a table', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              field: [],
              yAxis: [],
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.TABLE,
            },
          },
        },
      }
    );

    expect(await screen.findByText('Sort by')).toBeInTheDocument();
  });

  it('should not show the sort by step if the widget is a chart without fields', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              field: [],
              yAxis: ['count()'],
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    expect(await screen.findByText('count')).toBeInTheDocument();
    expect(screen.queryByText('Sort by')).not.toBeInTheDocument();
  });

  it('should show the confirm modal if the widget is unsaved', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );
    renderGlobalModal();

    await userEvent.type(await screen.findByPlaceholderText('Name'), 'some name');
    await userEvent.click(await screen.findByText('Close'));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(
      screen.getByText('You have unsaved changes. Are you sure you want to leave?')
    ).toBeInTheDocument();
  });

  it('should not show the confirm modal if the widget is unsaved', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    renderGlobalModal();

    await userEvent.click(await screen.findByText('Close'));

    await waitFor(() => {
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    });
    expect(
      screen.queryByText('You have unsaved changes. Are you sure you want to leave?')
    ).not.toBeInTheDocument();
  });

  it('shows an error on the name field and does not save without a title', async () => {
    const onSave = jest.fn();
    const validateRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/widgets/',
      method: 'POST',
      statusCode: 200,
    });

    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));

    expect(await screen.findByRole('textbox', {name: 'Name'})).toBeInvalid();
    expect(validateRequest).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();

    await userEvent.type(screen.getByRole('textbox', {name: 'Name'}), 'My widget');
    expect(screen.getByRole('textbox', {name: 'Name'})).toBeValid();
  });

  it('should not save and close the widget builder if the widget is invalid', async () => {
    const onSave = jest.fn();
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/widgets/',
      method: 'POST',
      body: {title: 'Title is required during creation'},
      statusCode: 400,
    });

    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              title: 'My widget',
              field: [],
              yAxis: ['count()'],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));

    await waitFor(() => {
      expect(toast.error).toHaveBeenCalledWith('Title is required during creation');
    });
    expect(screen.getByRole('textbox', {name: 'Name'})).toBeInvalid();
    expect(onSave).not.toHaveBeenCalled();
    expect(screen.getByText('Custom Widget Builder')).toBeInTheDocument();
  });

  describe('inline save errors', () => {
    // The toast repeats the message, so silence it to assert on the inline error.
    beforeEach(() => {
      jest.spyOn(toast, 'error').mockImplementation(() => '');
    });
    afterEach(() => {
      jest.mocked(toast.error).mockRestore();
    });

    function renderRejectedWidget(
      responseJSON: Record<string, unknown>,
      query: Record<string, string | string[]>
    ) {
      MockApiClient.addMockResponse({
        url: '/organizations/org-slug/dashboards/widgets/',
        method: 'POST',
        statusCode: 400,
        body: responseJSON,
      });
      const onSave = jest.fn();
      render(
        <WidgetBuilderProvider>
          <WidgetBuilderSlideout
            dashboard={DashboardFixture([])}
            dashboardFilters={{release: undefined}}
            onClose={jest.fn()}
            onQueryConditionChange={jest.fn()}
            onSave={onSave}
            setIsPreviewDraggable={jest.fn()}
            openWidgetTemplates={false}
            setOpenWidgetTemplates={jest.fn()}
          />
        </WidgetBuilderProvider>,
        {
          organization,
          initialRouterConfig: {
            location: {
              pathname: '/dashboards/',
              query: {title: 'My widget', dataset: WidgetType.ERRORS, ...query},
            },
          },
        }
      );
      return onSave;
    }

    it('shows a threshold error until the thresholds change', async () => {
      const message = 'Maximum value must be greater than minimum.';
      const onSave = renderRejectedWidget(
        {thresholds: {max2: message}},
        {
          displayType: DisplayType.BIG_NUMBER,
          field: ['count()'],
          thresholds: '{"max_values":{"max1":200,"max2":100},"unit":null}',
        }
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
      expect(await screen.findByRole('alert')).toHaveTextContent(message);
      expect(screen.getByLabelText('First Maximum')).toBeValid();
      expect(screen.getByLabelText('Second Maximum')).toBeInvalid();
      expect(onSave).not.toHaveBeenCalled();

      await userEvent.type(screen.getByLabelText('Second Maximum'), '0');
      await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
      expect(screen.getByLabelText('Second Maximum')).toBeValid();
    });

    it('shows a query field error until the fields change', async () => {
      const message = 'Invalid fields: count() is not valid';
      const onSave = renderRejectedWidget(
        {queries: [{}, {fields: message}]},
        {displayType: DisplayType.LINE, yAxis: ['count()', 'count_unique(user)']}
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
      expect(await screen.findByRole('alert')).toHaveTextContent(message);
      expect(onSave).not.toHaveBeenCalled();

      await userEvent.click(screen.getAllByRole('button', {name: 'Remove field'})[0]!);
      await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    });

    it('shows a display type error until the type changes', async () => {
      const message = "Display type 'line' is not supported for this dataset.";
      const onSave = renderRejectedWidget(
        {displayType: [message]},
        {displayType: DisplayType.LINE, yAxis: ['count()']}
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));
      expect(await screen.findByRole('alert')).toHaveTextContent(message);
      expect(onSave).not.toHaveBeenCalled();

      await userEvent.click(screen.getByRole('button', {name: 'Line'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Area'}));
      await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
    });
  });

  it('saves the widget when pressing Enter in the name field', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Name'}),
      'My widget{Enter}'
    );

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({index: undefined, widget: expect.any(Object)})
    );
  });

  it('saves the widget when pressing Enter in a threshold field', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              title: 'My widget',
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.BIG_NUMBER,
              field: ['count()'],
            },
          },
        },
      }
    );

    await userEvent.type(await screen.findByLabelText('First Maximum'), '100{Enter}');

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        index: undefined,
        widget: expect.objectContaining({
          thresholds: expect.objectContaining({max_values: {max1: 100}}),
        }),
      })
    );
  });

  it('does not save when removing a token from an equation', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: OrganizationFixture({features: ['visibility-explore-view']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              title: 'My widget',
              yAxis: ['count(span.duration)', 'equation|count(span.duration) * 2'],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Remove literal 2'}));

    expect(
      screen.queryByRole('button', {name: 'Remove literal 2'})
    ).not.toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('does not save when removing a paren from the query filter', async () => {
    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
      body: {},
    });
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              title: 'My widget',
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
              field: ['count()'],
              query: ['(browser.name:Chrome)'],
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('gridcell', {name: 'Delete ('}));

    expect(screen.queryByRole('gridcell', {name: 'Delete ('})).not.toBeInTheDocument();
    expect(onSave).not.toHaveBeenCalled();
  });

  it('edits the name and description', async () => {
    const {router} = render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    await userEvent.type(await screen.findByRole('textbox', {name: 'Name'}), 'some name');
    // trigger blur
    await userEvent.tab();
    expect(router.location.query).toEqual(expect.objectContaining({title: 'some name'}));

    await userEvent.click(screen.getByRole('button', {name: 'Add Description'}));
    await userEvent.type(
      await screen.findByRole('textbox', {name: 'Description'}),
      'some description'
    );
    // trigger blur
    await userEvent.tab();
    expect(router.location.query).toEqual(
      expect.objectContaining({description: 'some description'})
    );
  });

  it('clears the alias when dataset changes', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: OrganizationFixture({features: ['visibility-explore-view']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              field: ['count(span.duration)'],
              yAxis: [],
              dataset: WidgetType.SPANS,
              displayType: DisplayType.TABLE,
            },
          },
        },
      }
    );

    await userEvent.type(await screen.findByPlaceholderText('Add Alias'), 'test alias');
    expect(screen.getByPlaceholderText('Add Alias')).toHaveValue('test alias');

    await userEvent.click(await screen.findByRole('button', {name: 'Spans'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Errors'}));

    await waitFor(() => {
      expect(screen.getByPlaceholderText('Add Alias')).toHaveValue('');
    });
  }, 10_000);

  it('clears the alias when display type changes', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              field: ['count()'],
              yAxis: [],
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.TABLE,
            },
          },
        },
      }
    );

    await userEvent.type(
      await screen.findByPlaceholderText('Add Alias'),
      'test alias again'
    );
    expect(screen.getByPlaceholderText('Add Alias')).toHaveValue('test alias again');

    await userEvent.click(await screen.findByRole('button', {name: 'Table'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Area'}));
    await userEvent.click(await screen.findByRole('button', {name: 'Area'}));
    await userEvent.click(await screen.findByRole('option', {name: 'Table'}));

    await waitFor(() => {
      expect(screen.getByPlaceholderText('Add Alias')).toHaveValue('');
    });
  }, 10_000);

  it('only renders thresholds for big number widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {dataset: WidgetType.ERRORS, displayType: DisplayType.BIG_NUMBER},
          },
        },
      }
    );

    expect(await screen.findByText('Thresholds')).toBeInTheDocument();
  });

  it('calls the save method with the index if it is defined', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {pathname: '/dashboards/1/', query: {title: 'My widget'}},
        },
      }
    );

    await userEvent.click(await screen.findByText('Update Widget'));

    expect(onSave).toHaveBeenCalledWith({index: 1, widget: expect.any(Object)});
  });

  it('saves the selected threshold interval', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {
            pathname: '/dashboards/1/',
            query: {
              title: 'My widget',
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
              yAxis: ['count()'],
              thresholds: '{"max_values":{"max1":100,"max2":200},"unit":null}',
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('combobox', {name: 'Interval'}));
    await userEvent.click(screen.getByText('1 hour'));
    await userEvent.click(screen.getByRole('button', {name: 'Update Widget'}));

    await waitFor(() => {
      expect(onSave).toHaveBeenCalledWith({
        index: 1,
        widget: expect.objectContaining({
          thresholds: expect.objectContaining({timeWindow: '1h'}),
        }),
      });
    });
  });

  it('omits the threshold time window when Fixed is selected', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {
            pathname: '/dashboards/1/',
            query: {
              title: 'My widget',
              dataset: WidgetType.ERRORS,
              displayType: DisplayType.LINE,
              yAxis: ['count()'],
              thresholds:
                '{"max_values":{"max1":100,"max2":200},"unit":null,"timeWindow":"10m"}',
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('combobox', {name: 'Interval'}));
    await userEvent.click(screen.getByText('Fixed'));
    await userEvent.click(screen.getByRole('button', {name: 'Update Widget'}));

    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0]?.[0].widget.thresholds).not.toHaveProperty('timeWindow');
  });

  it('passes undefined as the index for onSave if the index is not defined', async () => {
    const onSave = jest.fn();

    // This is the case where we're adding a new widget
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    await userEvent.type(await screen.findByRole('textbox', {name: 'Name'}), 'My widget');
    await userEvent.click(screen.getByRole('button', {name: 'Add Widget'}));

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({index: undefined, widget: expect.any(Object)})
    );
  });

  it('saves spans widgets with a user dataset source', async () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: OrganizationFixture({features: ['visibility-explore-view']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              title: 'My widget',
              dataset: WidgetType.SPANS,
              displayType: DisplayType.LINE,
              yAxis: ['count(span.duration)'],
            },
          },
        },
      }
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Add Widget'}));

    await waitFor(() =>
      expect(onSave).toHaveBeenCalledWith({
        index: undefined,
        widget: expect.objectContaining({
          widgetType: WidgetType.SPANS,
          datasetSource: DatasetSource.USER,
        }),
      })
    );
  });

  it('should render the widget template title if templates selected', () => {
    const onSave = jest.fn();
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    expect(screen.getByText('Widget Library')).toBeInTheDocument();
  });

  it('should render a back button to the library if a library widget is customized', async () => {
    const onSave = jest.fn();
    const {rerender} = render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    screen.getByText('Widget Library');

    await userEvent.click(screen.getByText('Duration Distribution'));
    await userEvent.click(screen.getByText('Customize'));

    rerender(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={onSave}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>
    );

    expect(
      await screen.findByRole('button', {name: 'Back to Widget Library'})
    ).toBeInTheDocument();
    expect(
      await screen.findByRole('heading', {name: 'Custom Widget Builder'})
    ).toBeInTheDocument();
  });

  it('should return to the widget library when the back button is clicked', async () => {
    const setOpenWidgetTemplates = jest.fn();
    const {rerender} = render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates
          setOpenWidgetTemplates={setOpenWidgetTemplates}
        />
      </WidgetBuilderProvider>,
      {organization}
    );

    await userEvent.click(screen.getByText('Duration Distribution'));
    await userEvent.click(screen.getByText('Customize'));

    rerender(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={setOpenWidgetTemplates}
        />
      </WidgetBuilderProvider>
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Back to Widget Library'})
    );

    expect(setOpenWidgetTemplates).toHaveBeenCalledWith(true);
    // customizeFromLibrary resets, so the back button unmounts
    expect(
      screen.queryByRole('button', {name: 'Back to Widget Library'})
    ).not.toBeInTheDocument();
  });

  it('should show deprecation alert for transaction widgets', async () => {
    const organizationWithFeature = OrganizationFixture({
      features: ['performance-transaction-deprecation-banner'],
    });
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: organizationWithFeature,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {
            pathname: '/dashboards/1/',
            query: {dataset: WidgetType.TRANSACTIONS, displayType: DisplayType.LINE},
          },
        },
      }
    );
    renderGlobalModal();

    expect(
      await screen.findByText(
        /Editing of transaction-based widgets is disabled, as we migrate to the span dataset/i
      )
    ).toBeInTheDocument();

    expect(screen.getAllByTestId('transaction-widget-disabled-wrapper')).toHaveLength(2);
  });

  it('links to the spans dataset keeping only the page filters when editing a transaction widget', async () => {
    const organizationWithFeature = OrganizationFixture({
      features: ['performance-transaction-deprecation-banner'],
    });
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: organizationWithFeature,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {
            pathname: '/dashboards/1/',
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
              project: ['1', '2'],
              environment: 'prod',
              statsPeriod: '7d',
              utc: 'true',
            },
          },
        },
      }
    );

    expect(await screen.findByRole('link', {name: 'spans'})).toHaveAttribute(
      'href',
      '/dashboards/1/?environment=prod&project=1&project=2&statsPeriod=7d&utc=true'
    );
  });

  it('should not show deprecation alert for non-transaction widgets', async () => {
    const organizationWithFeature = OrganizationFixture({
      features: ['performance-transaction-deprecation-banner'],
    });
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization: organizationWithFeature,
        initialRouterConfig: {
          route: '/dashboards/:widgetIndex/',
          location: {
            pathname: '/dashboards/1/',
            query: {dataset: WidgetType.ERRORS, displayType: DisplayType.LINE},
          },
        },
      }
    );
    renderGlobalModal();

    expect(await screen.findByText('Visualize')).toBeInTheDocument();
    expect(
      screen.queryByText(
        /Editing of transaction-based widgets is disabled, as we migrate to the span dataset/i
      )
    ).not.toBeInTheDocument();
    expect(
      screen.queryByTestId('transaction-widget-disabled-wrapper')
    ).not.toBeInTheDocument();
  });

  it('should not show the query filter builder if the widget is an issue and a chart display type', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {dataset: WidgetType.ISSUE, displayType: DisplayType.LINE},
          },
        },
      }
    );

    expect(screen.queryByLabelText('Add a search term')).not.toBeInTheDocument();

    // Wait for any pending overlay updates to complete
    await waitFor(() => {
      expect(screen.getByRole('button', {name: 'Issues'})).toBeInTheDocument();
    });
  });

  it('should show the markdown content field for text widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/dashboards/', query: {displayType: DisplayType.TEXT}},
        },
      }
    );

    expect(
      await screen.findByPlaceholderText('Write your markdown here...')
    ).toBeInTheDocument();
    expect(
      screen.queryByRole('button', {name: 'Add Description'})
    ).not.toBeInTheDocument();
  });

  it('should not show the dataset selector for text widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/dashboards/', query: {displayType: DisplayType.TEXT}},
        },
      }
    );

    expect(
      await screen.findByPlaceholderText('Write your markdown here...')
    ).toBeInTheDocument();
    expect(screen.queryByRole('button', {name: 'Errors'})).not.toBeInTheDocument();
  });

  it('should not show the sort by step for text widgets', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {pathname: '/dashboards/', query: {displayType: DisplayType.TEXT}},
        },
      }
    );

    expect(
      await screen.findByPlaceholderText('Write your markdown here...')
    ).toBeInTheDocument();
    expect(screen.queryByText('Sort by')).not.toBeInTheDocument();
  });

  it('changes the dataset', async () => {
    const onSave = jest.fn();
    MockApiClient.addMockResponse({url: '/organizations/org-slug/members/', body: []});
    const {router} = render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={onSave}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {organization, additionalWrapper: WidgetBuilderProvider}
    );

    await userEvent.click(await screen.findByRole('button', {name: 'Errors'}));
    expect(screen.queryByRole('option', {name: 'Transactions'})).not.toBeInTheDocument();
    await userEvent.click(await screen.findByRole('option', {name: 'Issues'}));

    await waitFor(() => {
      expect(router.location.query).toEqual(expect.objectContaining({dataset: 'issue'}));
    });
  });

  it('does not restore a Trace Metrics table when the feature is disabled', async () => {
    const onSave = jest.fn();
    const {router} = render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={onSave}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
        additionalWrapper: WidgetBuilderProvider,
        initialRouterConfig: {
          location: {
            pathname: '/organizations/org-slug/dashboard/1/',
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.TABLE,
              field: ['sum(value,alpha_metric,counter,none)'],
            },
          },
        },
      }
    );

    await userEvent.click(
      await screen.findByRole('button', {name: 'Application Metrics'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'Errors'}));

    await userEvent.click(await screen.findByRole('button', {name: 'Errors'}));
    await userEvent.click(
      await screen.findByRole('option', {name: 'Application Metrics'})
    );

    await waitFor(() => {
      expect(router.location.query).toEqual(
        expect.objectContaining({displayType: DisplayType.LINE})
      );
    });
  });

  it('shows an error on the dataset and does not save a transaction widget', async () => {
    const onSave = jest.fn();
    const validateRequest = MockApiClient.addMockResponse({
      url: '/organizations/org-slug/dashboards/widgets/',
      method: 'POST',
      statusCode: 200,
    });

    render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={onSave}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization,
        additionalWrapper: WidgetBuilderProvider,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              dataset: WidgetType.TRANSACTIONS,
              displayType: DisplayType.LINE,
              title: 'Transactions widget',
            },
          },
        },
      }
    );

    const addWidget = await screen.findByRole('button', {name: 'Add Widget'});
    expect(addWidget).toBeEnabled();
    await userEvent.click(addWidget);

    const datasetPicker = await screen.findByRole('button', {name: 'Transactions'});
    expect(datasetPicker).toBeInvalid();
    expect(validateRequest).not.toHaveBeenCalled();
    expect(onSave).not.toHaveBeenCalled();

    await userEvent.click(datasetPicker);
    const transactionsOption = await screen.findByRole('option', {name: 'Transactions'});
    expect(transactionsOption).toHaveAttribute('aria-disabled', 'true');
    await userEvent.hover(within(transactionsOption).getByText('Transactions'));
    expect(
      await screen.findByText(
        'The transactions dataset is deprecated. Use the Spans dataset instead.'
      )
    ).toBeInTheDocument();
  });

  it('stays in series mode after a dataset round-trip', async () => {
    render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={jest.fn()}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
              yAxis: ['sum(value,alpha_metric,counter,none)'],
            },
          },
        },
        additionalWrapper: WidgetBuilderProvider,
      }
    );

    expect(await screen.findByRole('radio', {name: 'Series'})).toBeChecked();

    await userEvent.click(screen.getByRole('button', {name: 'Application Metrics'}));
    await userEvent.click(screen.getByRole('option', {name: 'Errors'}));

    expect(screen.queryByRole('radio', {name: 'Series'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Errors'}));
    await userEvent.click(screen.getByRole('option', {name: 'Application Metrics'}));

    await waitFor(() => {
      expect(screen.getByRole('radio', {name: 'Series'})).toBeChecked();
    });
  });

  it('restores equation mode after a dataset round-trip', async () => {
    render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={jest.fn()}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.LINE,
              yAxis: [
                'equation|sum(value,alpha_metric,counter,none) + avg(value,beta_metric,counter,none)',
              ],
            },
          },
        },
        additionalWrapper: WidgetBuilderProvider,
      }
    );

    expect(await screen.findByRole('radio', {name: 'Equation'})).toBeChecked();

    await userEvent.click(screen.getByRole('button', {name: 'Application Metrics'}));
    await userEvent.click(screen.getByRole('option', {name: 'Errors'}));

    expect(screen.queryByRole('radio', {name: 'Equation'})).not.toBeInTheDocument();

    await userEvent.click(screen.getByRole('button', {name: 'Errors'}));
    await userEvent.click(screen.getByRole('option', {name: 'Application Metrics'}));

    await waitFor(() => {
      expect(screen.getByRole('radio', {name: 'Equation'})).toBeChecked();
    });
  });

  it('shows the optional group by selector for Trace Metrics equations', async () => {
    render(
      <WidgetBuilderSlideout
        dashboard={DashboardFixture([])}
        dashboardFilters={{release: undefined}}
        onClose={jest.fn()}
        onQueryConditionChange={jest.fn()}
        onSave={jest.fn()}
        setIsPreviewDraggable={jest.fn()}
        openWidgetTemplates={false}
        setOpenWidgetTemplates={jest.fn()}
      />,
      {
        organization: OrganizationFixture({features: ['tracemetrics-enabled']}),
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {
              dataset: WidgetType.TRACEMETRICS,
              displayType: DisplayType.TABLE,
              field: [
                'equation|sum(value,alpha_metric,counter,none) + avg(value,beta_metric,counter,none)',
              ],
            },
          },
        },
        additionalWrapper: WidgetBuilderProvider,
      }
    );

    expect(await screen.findByText('Group by')).toBeInTheDocument();
    expect(screen.getByRole('button', {name: 'Add Group'})).toBeInTheDocument();
  });

  it('should not show the group by selector if the widget is an issue and a chart display type', async () => {
    render(
      <WidgetBuilderProvider>
        <WidgetBuilderSlideout
          dashboard={DashboardFixture([])}
          dashboardFilters={{release: undefined}}
          onClose={jest.fn()}
          onQueryConditionChange={jest.fn()}
          onSave={jest.fn()}
          setIsPreviewDraggable={jest.fn()}
          openWidgetTemplates={false}
          setOpenWidgetTemplates={jest.fn()}
        />
      </WidgetBuilderProvider>,
      {
        organization,
        initialRouterConfig: {
          location: {
            pathname: '/dashboards/',
            query: {dataset: WidgetType.ISSUE, displayType: DisplayType.LINE},
          },
        },
      }
    );

    expect(screen.queryByText('Group by')).not.toBeInTheDocument();

    // Wait for any pending overlay updates to complete
    await waitFor(() => {
      expect(screen.getByRole('button', {name: 'Issues'})).toBeInTheDocument();
    });
  });
});
