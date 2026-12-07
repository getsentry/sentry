import {Fragment, useLayoutEffect, useState, type ComponentProps} from 'react';
import {destroyAnnouncer} from '@react-aria/live-announcer';
import {mutationOptions} from '@tanstack/react-query';
import {OrganizationFixture} from 'sentry-fixture/organization';

import {
  act,
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {GlobalModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {CommandPaletteHotkeys} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import {
  SearchQueryBuilder,
  type SearchQueryBuilderProps,
} from 'sentry/components/searchQueryBuilder';
import {
  InvalidReason,
  TermOperator,
  WildcardOperators,
} from 'sentry/components/searchSyntax/parser';
import {SavedSearchType, type TagCollection} from 'sentry/types/group';
import * as analytics from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {
  FieldKey,
  FieldKind,
  FieldValueType,
  getFieldDefinition,
} from 'sentry/utils/fields';
import {fetchMutation} from 'sentry/utils/queryClient';
import {getHasTag} from 'sentry/utils/tag';

import {AskSeerComboBox} from './askSeerCombobox/askSeerComboBox';
import type {SeerRawResponse} from './askSeerCombobox/types';
import {
  buildSeerMutationResult,
  mapSeerResponseItem,
  useInitialSeerQuery,
} from './askSeerCombobox/useSeerComboBoxSetup';
import {
  SearchQueryBuilderProvider,
  useSearchQueryBuilderAI,
  useSearchQueryBuilderState,
} from './context';
import {
  QueryInterfaceType,
  type FieldDefinitionGetter,
  type FilterKeySection,
} from './types';

jest.mock('@tanstack/react-pacer', () => ({
  ...jest.requireActual('@tanstack/react-pacer'),
  useDebouncedValue: <T,>(value: T) => [value] as const,
}));

const FILTER_KEYS: TagCollection = {
  [FieldKey.AGE]: {key: FieldKey.AGE, name: 'Age', kind: FieldKind.FIELD},
  [FieldKey.ASSIGNED]: {
    key: FieldKey.ASSIGNED,
    name: 'Assigned To',
    kind: FieldKind.FIELD,
    predefined: true,
    values: [
      {
        title: 'Suggested',
        type: 'header',
        icon: null,
        children: [{value: 'me'}, {value: 'unassigned'}],
      },
      {
        title: 'All',
        type: 'header',
        icon: null,
        children: [{value: 'person1@sentry.io'}, {value: 'person2@sentry.io'}],
      },
    ],
  },
  [FieldKey.BROWSER_NAME]: {
    key: FieldKey.BROWSER_NAME,
    name: 'Browser Name',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['Chrome', 'Firefox', 'Safari', 'Edge'],
  },
  [FieldKey.IS]: {
    key: FieldKey.IS,
    name: 'is',
    predefined: true,
    values: ['resolved', 'unresolved', 'ignored'],
  },
  [FieldKey.TIMES_SEEN]: {
    key: FieldKey.TIMES_SEEN,
    name: 'timesSeen',
    kind: FieldKind.FIELD,
  },
  [FieldKey.DEVICE]: {
    key: 'device',
    name: 'Device',
    kind: FieldKind.FIELD,
    predefined: false,
  },
  message: {
    key: 'message',
    name: 'Message',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['[Filtered]'],
  },
  custom_tag_name: {key: 'custom_tag_name', name: 'Custom_Tag_Name'},
  uncategorized_tag: {key: 'uncategorized_tag', name: 'uncategorized_tag'},
  'tags[foo,string]': {key: 'tags[foo,string]', name: 'foo', kind: FieldKind.TAG},
  'tags[bar,number]': {key: 'tags[bar,number]', name: 'bar', kind: FieldKind.MEASUREMENT},
  [FieldKey.RELEASE_VERSION]: {
    key: FieldKey.RELEASE_VERSION,
    name: 'Release Version',
    kind: FieldKind.FIELD,
    predefined: true,
    values: ['1.0.0', '2.0.0'],
  },
};

const FILTER_KEY_SECTIONS: FilterKeySection[] = [
  {
    value: FieldKind.FIELD,
    label: 'Category 1',
    children: [
      FieldKey.AGE,
      FieldKey.ASSIGNED,
      FieldKey.BROWSER_NAME,
      FieldKey.IS,
      FieldKey.TIMES_SEEN,
    ],
  },
  {value: FieldKind.TAG, label: 'Category 2', children: ['custom_tag_name']},
];

const numberOperatorConversionOrganization = OrganizationFixture({
  features: ['search-query-builder-number-operator-conversion'],
});

function getLastInput() {
  const input = screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1);

  expect(input).toBeInTheDocument();

  return input!;
}

function makeDeferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(next => {
    resolve = next;
  });

  return {promise, resolve};
}

describe('SearchQueryBuilder', () => {
  beforeEach(() => {
    // `useDimensions` is used to hide things when the component is too small, so we need to mock a large width
    Object.defineProperty(Element.prototype, 'clientWidth', {value: 1000});

    // Combobox announcements will pollute the test output if we don't clear them
    destroyAnnouncer();

    MockApiClient.clearMockResponses();

    MockApiClient.addMockResponse({
      url: '/organizations/org-slug/recent-searches/',
      method: 'POST',
    });
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  const defaultProps: ComponentProps<typeof SearchQueryBuilder> = {
    getTagValues: jest.fn(() => Promise.resolve([])),
    initialQuery: '',
    filterKeySections: FILTER_KEY_SECTIONS,
    filterKeys: {...FILTER_KEYS, has: getHasTag(FILTER_KEYS)},
    label: 'Query Builder',
    searchSource: '',
  };

  it.each([
    ['Ctrl+K', '{Control>}k{/Control}'],
    ['Ctrl+Shift+P', '{Control>}{Shift>}p{/Shift}{/Control}'],
  ])(
    'opens the command palette from an open suggestions menu with %s',
    async (_label, keys) => {
      render(
        <Fragment>
          <CommandPaletteHotkeys />
          <GlobalModal />
          <SearchQueryBuilder {...defaultProps} />
        </Fragment>
      );

      await userEvent.click(getLastInput());
      await screen.findByRole('listbox');

      await userEvent.keyboard(keys);

      expect(
        await screen.findByRole('searchbox', {name: 'Search commands'})
      ).toHaveFocus();
    }
  );

  it('displays a placeholder when empty', async () => {
    render(<SearchQueryBuilder {...defaultProps} placeholder="foo" />);
    expect(await screen.findByPlaceholderText('foo')).toBeInTheDocument();
  });

  it('hides the leading search icon when showSearchIcon is false', async () => {
    const {rerender} = render(
      <SearchQueryBuilder {...defaultProps} showSearchIcon={false} />
    );

    await screen.findByTestId('search-query-builder');
    expect(screen.queryByTestId('search-query-builder-icon')).not.toBeInTheDocument();

    rerender(<SearchQueryBuilder {...defaultProps} />);
    expect(screen.getByTestId('search-query-builder-icon')).toBeInTheDocument();
  });

  describe('portalTarget', () => {
    function expectMenusPortaled() {
      const builder = screen.getByTestId('search-query-builder');
      for (const menu of screen.getAllByRole('listbox')) {
        expect(builder).not.toContainElement(menu);
      }
    }

    it('anchors the full width filter key menu inside the search bar', async () => {
      render(<SearchQueryBuilder {...defaultProps} portalTarget={document.body} />);

      await userEvent.click(getLastInput());

      // The full width menu sizes itself against the search bar, so it opts out of
      // `portalTarget` and stays inside the wrapper.
      const builder = screen.getByTestId('search-query-builder');
      expect(builder).toContainElement(await screen.findByRole('listbox'));
    });

    it('portals the filter key menu when the full width menu is disabled', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          portalTarget={document.body}
          disableFullWidthFilterKeyMenu
        />
      );

      await userEvent.click(getLastInput());

      expect(
        await screen.findByRole('option', {name: 'browser.name'})
      ).toBeInTheDocument();
      expectMenusPortaled();
    });

    it('portals the filter value menu', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          portalTarget={document.body}
          disableFullWidthFilterKeyMenu
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.click(await screen.findByRole('option', {name: 'browser.name'}));

      expect(await screen.findByRole('option', {name: 'Chrome'})).toBeInTheDocument();
      expectMenusPortaled();
    });

    it('applies a filter key and value clicked in a portaled menu', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          portalTarget={document.body}
          disableFullWidthFilterKeyMenu
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.click(await screen.findByRole('option', {name: 'browser.name'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));

      expect(
        await screen.findByRole('row', {name: 'browser.name:Chrome'})
      ).toBeInTheDocument();
    });
  });

  it('keeps key and value suggestions in the same panel as the input', async () => {
    render(
      <SearchQueryBuilder
        {...defaultProps}
        menuPresentation="panel"
        portalTarget={document.body}
      />
    );

    const panel = screen.getByTestId('search-query-builder-panel');
    await userEvent.click(getLastInput());
    expect(panel).toContainElement(await screen.findByRole('listbox'));
    expect(panel).toContainElement(getLastInput());

    await userEvent.type(getLastInput(), 'browser');
    expect(panel).toContainElement(
      await screen.findByRole('option', {name: 'browser.name'})
    );

    await userEvent.click(screen.getByRole('option', {name: 'browser.name'}));
    expect(panel).toContainElement(await screen.findByRole('option', {name: 'Chrome'}));
    expect(within(panel).getByRole('listbox')).toHaveStyle({maxWidth: '100%'});
    await userEvent.click(screen.getByRole('option', {name: 'Chrome'}));

    expect(within(panel).getByRole('listbox')).toBeInTheDocument();

    await userEvent.click(getLastInput());
    expect(within(panel).getByRole('listbox')).toBeInTheDocument();

    await userEvent.click(document.body);
    expect(within(panel).queryByRole('listbox')).not.toBeInTheDocument();
    expect(screen.getByRole('row', {name: 'browser.name:Chrome'})).toBeInTheDocument();
  });

  it.each(['padding', 'gap'])(
    'preserves value editing when clicking panel %s',
    async target => {
      const onChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          menuPresentation="panel"
          initialQuery="browser.name:Chrome"
          onChange={onChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
      await userEvent.clear(input);
      await userEvent.type(input, 'Fire');
      const option = await screen.findByRole('option', {name: 'Firefox'});
      onChange.mockClear();

      const panel = screen.getByTestId('search-query-builder-panel');
      const chrome =
        target === 'gap' ? panel.querySelector('[data-query-builder-menu]')! : panel;
      await userEvent.click(chrome);

      expect(input).toHaveFocus();
      expect(input).toHaveValue('Fire');
      expect(option).toBeInTheDocument();
      expect(onChange).not.toHaveBeenCalled();

      await userEvent.click(option);
      await userEvent.click(document.body);
      expect(screen.queryByRole('listbox')).not.toBeInTheDocument();
      expect(
        screen.getByRole('row', {name: 'browser.name:[Chrome,Firefox]'})
      ).toBeInTheDocument();
    }
  );

  it('closes the previous value editor when focusing another filter in panel mode', async () => {
    render(
      <SearchQueryBuilder
        {...defaultProps}
        menuPresentation="panel"
        initialQuery="browser.name:Chrome assigned:me"
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
    );
    expect(
      await screen.findByRole('combobox', {name: 'Edit filter value'})
    ).toBeInTheDocument();

    // Other tokens are aria-hidden while the value combobox is open.
    await userEvent.click(
      screen.getByRole('button', {name: 'Edit value for filter: assigned', hidden: true})
    );

    expect(screen.getAllByRole('combobox', {name: 'Edit filter value'})).toHaveLength(1);
    expect(
      screen.getByRole('button', {
        name: 'Edit value for filter: browser.name',
        hidden: true,
      })
    ).toBeInTheDocument();
  });

  it('keeps the date picker below the input in panel mode', async () => {
    const onChange = jest.fn();
    render(
      <SearchQueryBuilder
        {...defaultProps}
        menuPresentation="panel"
        initialQuery="age:-24h"
        onChange={onChange}
      />
    );

    await userEvent.click(
      screen.getByRole('button', {name: 'Edit value for filter: age'})
    );
    await userEvent.click(await screen.findByRole('option', {name: 'Absolute date'}));

    const datePicker = await screen.findByTestId('specific-date-picker');
    expect(screen.getByTestId('search-query-builder-panel')).toContainElement(datePicker);
    expect(screen.getByTestId('search-query-builder')).not.toContainElement(datePicker);

    await userEvent.type(await screen.findByTestId('date-picker'), '2017-10-17');
    const panel = screen.getByTestId('search-query-builder-panel');
    await userEvent.click(panel);
    expect(datePicker).toBeInTheDocument();
    await userEvent.click(panel.querySelector('[data-query-builder-menu]')!);
    expect(datePicker).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', {name: 'Save'}));
    await waitFor(() => {
      expect(onChange).toHaveBeenCalledWith('age:>2017-10-17', expect.anything());
    });
  });

  it('syncs external initial query changes while disabled', async () => {
    function ExternalProviderSearchQueryBuilder({
      disabled,
      initialQuery,
    }: {
      disabled: boolean;
      initialQuery: string;
    }) {
      return (
        <SearchQueryBuilderProvider
          {...defaultProps}
          disabled={disabled}
          initialQuery={initialQuery}
        >
          <SearchQueryBuilder
            {...defaultProps}
            disabled={disabled}
            initialQuery={initialQuery}
          />
        </SearchQueryBuilderProvider>
      );
    }

    const {rerender} = render(
      <ExternalProviderSearchQueryBuilder disabled initialQuery="" />
    );

    rerender(
      <ExternalProviderSearchQueryBuilder disabled initialQuery="browser.name:Firefox" />
    );
    rerender(
      <ExternalProviderSearchQueryBuilder
        disabled={false}
        initialQuery="browser.name:Firefox"
      />
    );

    expect(
      await screen.findByRole('row', {name: 'browser.name:Firefox'})
    ).toBeInTheDocument();
  });

  describe('severity value indicators', () => {
    const severityFilterKeys: TagCollection = {
      ...FILTER_KEYS,
      severity: {
        key: 'severity',
        name: 'Severity',
        kind: FieldKind.FIELD,
        predefined: true,
        values: ['error', 'warn', 'info'],
      },
    };

    it('renders a severity indicator next to each severity value option', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={severityFilterKeys}
          initialQuery="severity:error"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: severity'})
      );

      const errorOption = await screen.findByRole('option', {name: 'error'});
      expect(within(errorOption).getByTestId('severity-indicator')).toBeInTheDocument();
      expect(
        within(screen.getByRole('option', {name: 'warn'})).getByTestId(
          'severity-indicator'
        )
      ).toBeInTheDocument();
    });

    it('renders a severity indicator next to each level value option', async () => {
      const levelFilterKeys: TagCollection = {
        ...FILTER_KEYS,
        level: {
          key: 'level',
          name: 'Level',
          kind: FieldKind.FIELD,
          predefined: true,
          values: ['fatal', 'error', 'warning', 'info', 'sample'],
        },
      };

      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={levelFilterKeys}
          initialQuery="level:error"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: level'})
      );

      const errorOption = await screen.findByRole('option', {name: 'error'});
      expect(within(errorOption).getByTestId('severity-indicator')).toBeInTheDocument();
      expect(
        within(screen.getByRole('option', {name: 'warning'})).getByTestId(
          'severity-indicator'
        )
      ).toBeInTheDocument();
    });

    it('does not render a severity indicator for non-severity value options', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      const option = await screen.findByRole('option', {name: 'Firefox'});
      expect(within(option).queryByTestId('severity-indicator')).not.toBeInTheDocument();
    });
  });

  describe('rendering search query builder', () => {
    it('does not show the size-limit prompt after the user searches filter keys', async () => {
      const manyMatchingFilterKeys = Object.fromEntries(
        Array.from({length: 20}, (_, index) => [
          `matching_key_${index}`,
          {
            key: `matching_key_${index}`,
            name: `matching_key_${index}`,
            kind: FieldKind.TAG,
          },
        ])
      ) as TagCollection;

      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={manyMatchingFilterKeys}
          filterKeySections={[]}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('matching');

      expect(
        await screen.findByRole('option', {name: 'matching_key_0'})
      ).toBeInTheDocument();
      expect(
        screen.queryByText('Use search to find more options…')
      ).not.toBeInTheDocument();
    });

    describe('footer', () => {
      it('displays wildcard footer when canUseWildcard is true', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(
          await screen.findByText('Wildcard (*) matching allowed')
        ).toBeInTheDocument();
      });

      it('does not display footer when disallowWildcard is true', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            disallowWildcard
            initialQuery="browser.name:Firefox"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(await screen.findByRole('option', {name: 'Firefox'})).toBeInTheDocument();

        expect(
          screen.queryByText('Wildcard (*) matching allowed')
        ).not.toBeInTheDocument();
      });

      it('does not display footer when canUseWildcard is false', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="assigned:me" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: assigned'})
        );

        expect(await screen.findByRole('option', {name: 'me'})).toBeInTheDocument();

        expect(
          screen.queryByText('Wildcard (*) matching allowed')
        ).not.toBeInTheDocument();
      });

      it('displays wildcard footer for fields with null valueType', async () => {
        const getNullableStringFieldDefinition: FieldDefinitionGetter = key => {
          if (key !== 'nullable_string') {
            return getFieldDefinition(key);
          }

          return {kind: FieldKind.FIELD, valueType: null};
        };

        render(
          <SearchQueryBuilder
            {...defaultProps}
            fieldDefinitionGetter={getNullableStringFieldDefinition}
            filterKeys={{
              ...defaultProps.filterKeys,
              nullable_string: {
                key: 'nullable_string',
                name: 'Nullable String',
                kind: FieldKind.FIELD,
              },
            }}
            initialQuery="nullable_string:hello"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: nullable_string'})
        );

        expect(
          await screen.findByText('Wildcard (*) matching allowed')
        ).toBeInTheDocument();
      });

      it('renders swap to is for * when using a wildcard operator', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(
          await screen.findByText('Wildcard (*) matching allowed')
        ).toBeInTheDocument();
        await userEvent.keyboard('{escape}');

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        );

        await userEvent.click(screen.getByRole('option', {name: 'contains'}));

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        expect(
          screen.getByText('Switch to "is" operator to use wildcard (*) matching')
        ).toBeInTheDocument();
      });
    });
  });

  describe('callbacks', () => {
    it('calls onChange, onBlur, and onSearch with the query string', async () => {
      const mockOnChange = jest.fn();
      const mockOnBlur = jest.fn();
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="a"
          onChange={mockOnChange}
          onBlur={mockOnBlur}
          onSearch={mockOnSearch}
        />
      );

      await userEvent.click(getLastInput());

      expect(mockOnChange).not.toHaveBeenCalled();
      expect(mockOnSearch).not.toHaveBeenCalled();

      await userEvent.keyboard('b{enter}');

      const expectedQueryState = expect.objectContaining({
        parsedQuery: expect.arrayContaining([expect.any(Object)]),
        queryIsValid: true,
      });

      // Should call onChange and onSearch after enter
      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledTimes(1);
      });
      expect(mockOnChange).toHaveBeenCalledWith('ab', expectedQueryState);
      expect(mockOnSearch).toHaveBeenCalledTimes(1);
      expect(mockOnSearch).toHaveBeenCalledWith('ab', expectedQueryState);

      await userEvent.click(document.body);

      // Clicking outside activates onBlur
      await waitFor(() => {
        expect(mockOnBlur).toHaveBeenCalledTimes(1);
      });
      expect(mockOnBlur).toHaveBeenCalledWith('ab', expectedQueryState);
    });

    it('does not call onChange or onSearch when initialQuery changes', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="a"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );

      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await screen.findByRole('row', {name: 'browser.name:firefox'});
      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await waitFor(() => {
        expect(
          screen.queryByRole('row', {name: 'browser.name:firefox'})
        ).not.toBeInTheDocument();
      });

      expect(mockOnChange).not.toHaveBeenCalled();
      expect(mockOnSearch).not.toHaveBeenCalled();
    });

    it('calls onChange and onSearch once when the user commits after initialQuery changes', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="a"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await screen.findByRole('row', {name: 'a'});

      await userEvent.click(getLastInput());
      await userEvent.keyboard('b{enter}');

      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
      });
      expect(mockOnSearch).toHaveBeenCalledWith('ab', expect.anything());
      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnChange).toHaveBeenCalledWith('ab', expect.anything());
    });

    it('does not call onChange or onSearch when initialQuery changes to the displayed uncommitted query', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}');
      await screen.findByRole('row', {name: 'foo'});

      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox foo"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await userEvent.click(document.body);

      expect(mockOnChange).not.toHaveBeenCalled();
      expect(mockOnSearch).not.toHaveBeenCalled();
    });

    it('calls onSearch when it remounts inside a provider holding a different query', async () => {
      const mockOnSearch = jest.fn();
      const {rerender} = render(
        <SearchQueryBuilderProvider {...defaultProps} onSearch={mockOnSearch}>
          <SearchQueryBuilder {...defaultProps} onSearch={mockOnSearch} />
        </SearchQueryBuilderProvider>
      );
      rerender(
        <SearchQueryBuilderProvider {...defaultProps} onSearch={mockOnSearch}>
          {null}
        </SearchQueryBuilderProvider>
      );
      rerender(
        <SearchQueryBuilderProvider {...defaultProps} onSearch={mockOnSearch}>
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onSearch={mockOnSearch}
          />
        </SearchQueryBuilderProvider>
      );

      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
      });
      expect(mockOnSearch).toHaveBeenCalledWith(
        'browser.name:firefox',
        expect.anything()
      );
    });

    it('calls onChange when the user types back to the initialQuery', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="a"
          onChange={mockOnChange}
          queryInterface={QueryInterfaceType.TEXT}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), '{backspace}a');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledTimes(2);
      });
      expect(mockOnChange).toHaveBeenNthCalledWith(1, '', expect.anything());
      expect(mockOnChange).toHaveBeenNthCalledWith(2, 'a', expect.anything());
    });

    describe('with a parent that feeds onSearch back into initialQuery', () => {
      function ParentControlledSearchQueryBuilder({
        onChange,
        onSearch,
      }: Pick<SearchQueryBuilderProps, 'onChange' | 'onSearch'>) {
        const [query, setQuery] = useState('browser.name:firefox');

        return (
          <Fragment>
            <button type="button" onClick={() => setQuery('a')}>
              Change query externally
            </button>
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery={query}
              onChange={onChange}
              onSearch={(newQuery, state) => {
                onSearch?.(newQuery, state);
                setQuery(newQuery);
              }}
            />
          </Fragment>
        );
      }

      it('calls onChange once when the user clears the query', async () => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <ParentControlledSearchQueryBuilder
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(screen.getByRole('button', {name: 'Clear search query'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
        expect(mockOnChange).toHaveBeenCalledWith('', expect.anything());
        expect(mockOnSearch).toHaveBeenLastCalledWith('', expect.anything());
      });

      it('calls onChange when the user presses enter on uncommitted free text', async () => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <ParentControlledSearchQueryBuilder
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );
        const getInputs = () =>
          screen.getAllByRole<HTMLInputElement>('combobox', {name: 'Add a search term'});

        await userEvent.click(getInputs().at(-1)!);
        await userEvent.keyboard('foo{ArrowLeft}{ArrowLeft}{ArrowLeft}{ArrowLeft}');
        await screen.findByRole('row', {name: 'foo'});
        await userEvent.click(getInputs().find(input => input.value === 'foo')!);
        await userEvent.keyboard('{enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:firefox foo',
          expect.anything()
        );
        expect(mockOnSearch).toHaveBeenLastCalledWith(
          'browser.name:firefox foo',
          expect.anything()
        );
      });

      it('calls onChange and onSearch once when the user commits after an external change', async () => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <ParentControlledSearchQueryBuilder
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Change query externally'})
        );
        await screen.findByRole('row', {name: 'a'});
        await userEvent.click(getLastInput());
        await userEvent.keyboard('b{enter}');

        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalledTimes(1);
        });
        expect(mockOnSearch).toHaveBeenCalledWith('ab', expect.anything());
        expect(mockOnChange).toHaveBeenCalledTimes(1);
        expect(mockOnChange).toHaveBeenCalledWith('ab', expect.anything());
      });
    });

    describe('with a parent that replaces a cleared query', () => {
      function ParentReplacingSearchQueryBuilder({
        onChange,
        onSearch,
      }: Pick<SearchQueryBuilderProps, 'onChange' | 'onSearch'>) {
        const [query, setQuery] = useState('browser.name:firefox');

        return (
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery={query}
            onChange={onChange}
            onSearch={(newQuery, state) => {
              onSearch?.(newQuery, state);
              setQuery(newQuery || 'browser.name:chrome');
            }}
          />
        );
      }

      it('does not call onChange or onSearch for the replacement when the user clears the query', async () => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <ParentReplacingSearchQueryBuilder
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(screen.getByRole('button', {name: 'Clear search query'}));
        await screen.findByRole('row', {name: 'browser.name:chrome'});

        expect(mockOnChange.mock.calls.map(([query]) => query)).toEqual(['']);
        expect(mockOnSearch).not.toHaveBeenCalledWith(
          'browser.name:chrome',
          expect.anything()
        );
      });
    });

    describe('with a parent that remaps initialQuery in a layout effect', () => {
      function QueryRemapper({
        query,
        onRemap,
      }: {
        onRemap: (query: string) => void;
        query: string;
      }) {
        useLayoutEffect(() => {
          if (query === 'browser.name:safari') {
            onRemap('browser.name:chrome');
          }
        }, [onRemap, query]);

        return null;
      }

      function ParentRemappingSearchQueryBuilder({
        onChange,
        onSearch,
      }: Pick<SearchQueryBuilderProps, 'onChange' | 'onSearch'>) {
        const [query, setQuery] = useState('browser.name:firefox');

        return (
          <Fragment>
            <QueryRemapper query={query} onRemap={setQuery} />
            <button type="button" onClick={() => setQuery('browser.name:safari')}>
              Change query externally
            </button>
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery={query}
              onChange={onChange}
              onSearch={onSearch}
            />
          </Fragment>
        );
      }

      it('does not call onChange or onSearch when initialQuery changes in consecutive commits', async () => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <ParentRemappingSearchQueryBuilder
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Change query externally'})
        );
        await screen.findByRole('row', {name: 'browser.name:chrome'});

        expect(mockOnChange).not.toHaveBeenCalled();
        expect(mockOnSearch).not.toHaveBeenCalled();
      });
    });
  });

  describe('actions', () => {
    it('can clear the query', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await userEvent.click(screen.getByRole('button', {name: 'Clear search query'}));

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith('', expect.anything());
      });
      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnSearch).toHaveBeenCalledTimes(1);
      expect(mockOnSearch).toHaveBeenCalledWith('', expect.anything());

      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();

      expect(screen.getByRole('combobox')).toHaveFocus();
    });

    it('keeps a cleared query when the initial query changes in the same render', async () => {
      const mockOnSearch = jest.fn();
      function UrlBackedSearch() {
        const [query, setQuery] = useState('browser.name:firefox');
        return (
          <Fragment>
            <button onClick={() => setQuery('browser.name:chrome')}>Navigate</button>
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery={query}
              onSearch={newQuery => {
                mockOnSearch(newQuery);
                setQuery(newQuery);
              }}
            />
          </Fragment>
        );
      }
      render(<UrlBackedSearch />);
      const clearButton = await screen.findByRole('button', {name: 'Clear search query'});

      act(() => {
        fireEvent.click(screen.getByRole('button', {name: 'Navigate'}));
        fireEvent.click(clearButton);
      });

      expect(mockOnSearch.mock.calls).toEqual([['']]);
      expect(screen.queryByRole('row', {name: /browser\.name/})).not.toBeInTheDocument();
    });

    it('searches once when clearing a filter that was never committed', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'browser.name:'
      );
      expect(await screen.findByRole('option', {name: 'Firefox'})).toBeInTheDocument();
      await userEvent.keyboard('{Control>}{Backspace}{/Control}');

      await waitFor(() => {
        expect(
          screen.queryByRole('row', {name: /browser\.name/})
        ).not.toBeInTheDocument();
      });
      expect(mockOnSearch).toHaveBeenCalledTimes(1);
      expect(mockOnSearch).toHaveBeenCalledWith('', expect.anything());
      expect(mockOnChange).not.toHaveBeenCalled();
    });

    it.each([
      ['Backspace', '{Control>}{Backspace}{/Control}'],
      ['Delete', '{Control>}{Delete}{/Control}'],
    ])(
      'clears the query and reopens suggestions with Cmd+%s from an open token dropdown',
      async (_key, keyboardInput) => {
        const mockOnChange = jest.fn();
        const mockOnSearch = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:Firefox"
            onChange={mockOnChange}
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        expect(await screen.findByRole('option', {name: 'Firefox'})).toBeInTheDocument();

        await userEvent.keyboard(keyboardInput);

        await waitFor(() => {
          expect(
            screen.queryByRole('row', {name: 'browser.name:Firefox'})
          ).not.toBeInTheDocument();
        });

        const input = screen.getByRole('combobox', {name: 'Add a search term'});
        expect(input).toHaveFocus();
        expect(await screen.findByRole('option', {name: 'age'})).toBeInTheDocument();

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith('', expect.anything());
        });
        expect(mockOnChange).toHaveBeenCalledTimes(1);
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
        expect(mockOnSearch).toHaveBeenCalledWith('', expect.anything());
      }
    );

    it('deletes everything before the cursor with Ctrl+Backspace, keeping what is after', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.type(getLastInput(), 'abcdef');
      await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{ArrowLeft}');
      await userEvent.keyboard('{Control>}{Backspace}{/Control}');

      await waitFor(() => {
        expect(getLastInput()).toHaveValue('def');
      });
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
    });

    it('deletes everything after the cursor with Ctrl+Delete, keeping what is before', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.type(getLastInput(), 'abcdef');
      await userEvent.keyboard('{ArrowLeft}{ArrowLeft}{ArrowLeft}');
      await userEvent.keyboard('{Control>}{Delete}{/Control}');

      await waitFor(() => {
        expect(getLastInput()).toHaveValue('abc');
      });
      expect(screen.getByRole('row', {name: 'browser.name:firefox'})).toBeInTheDocument();
    });

    it('clears the query with Ctrl+Backspace from an empty trailing input', async () => {
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onSearch={mockOnSearch}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}{Backspace}{/Control}');

      await waitFor(() => {
        expect(
          screen.queryByRole('row', {name: 'browser.name:firefox'})
        ).not.toBeInTheDocument();
      });
      expect(mockOnSearch).toHaveBeenCalledWith('', expect.anything());
    });

    it('is hidden at small sizes', async () => {
      Object.defineProperty(Element.prototype, 'clientWidth', {value: 100});
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );
      // Must await something to prevent act warnings
      await act(tick);

      expect(
        screen.queryByRole('button', {name: 'Clear search query'})
      ).not.toBeInTheDocument();
    });

    it('is hidden if the prop is specified and text is empty', async () => {
      const mockOnChange = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onChange={mockOnChange} />);
      await screen.findByRole('combobox', {name: 'Add a search term'});

      expect(
        screen.queryByRole('button', {name: 'Clear search query'})
      ).not.toBeInTheDocument();
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'foo a:{enter}b{enter}'
      );

      await waitFor(() => expect(mockOnChange).toHaveBeenCalled());

      expect(
        screen.getByRole('button', {name: 'Clear search query'})
      ).toBeInTheDocument();
    });
  });

  describe('disabled', () => {
    it('disables all interactable elements', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          disabled
        />
      );
      // Must await something to prevent act warnings
      await act(tick);

      expect(getLastInput()).toBeDisabled();
      expect(
        screen.queryByRole('button', {name: 'Clear search query'})
      ).not.toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Remove filter: browser.name'})
      ).toBeDisabled();
      expect(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      ).toBeDisabled();
      expect(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      ).toBeDisabled();
    });
  });

  describe('plain text interface', () => {
    it('can change the query by typing', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          queryInterface={QueryInterfaceType.TEXT}
        />
      );

      expect(screen.getByRole('textbox')).toHaveValue('browser.name:firefox');
      await userEvent.type(screen.getByRole('textbox'), ' assigned:me');

      expect(screen.getByRole('textbox')).toHaveValue('browser.name:firefox assigned:me');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenLastCalledWith(
          'browser.name:firefox assigned:me',
          expect.anything()
        );
      });
    });
  });

  describe('filter key menu', () => {
    it('breaks keys into sections', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));

      // Should show tab button for each section
      expect(await screen.findByRole('button', {name: 'All'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Category 1'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Category 2'})).toBeInTheDocument();
      expect(screen.getByRole('button', {name: 'Logic'})).toBeInTheDocument();

      const menu = screen.getByRole('listbox');
      const groups = within(menu).getAllByRole('group');
      expect(groups).toHaveLength(3);

      // First group (Field) should have age, assigned, browser.name
      const group1 = groups[0]!;
      expect(within(group1).getByRole('option', {name: 'age'})).toBeInTheDocument();
      expect(within(group1).getByRole('option', {name: 'assigned'})).toBeInTheDocument();
      expect(
        within(group1).getByRole('option', {name: 'browser.name'})
      ).toBeInTheDocument();

      // Second group (Tag) should have custom_tag_name
      const group2 = groups[1]!;
      expect(
        within(group2).getByRole('option', {name: 'custom_tag_name'})
      ).toBeInTheDocument();

      // There should be a third group for uncategorized keys
      const group3 = groups[2]!;
      expect(
        within(group3).getByRole('option', {name: 'uncategorized_tag'})
      ).toBeInTheDocument();

      // Clicking "Category 2" should filter the options to only category 2
      await userEvent.click(screen.getByRole('button', {name: 'Category 2'}));
      await waitFor(() => {
        expect(screen.queryByRole('option', {name: 'age'})).not.toBeInTheDocument();
      });
      expect(screen.getByRole('option', {name: 'custom_tag_name'})).toBeInTheDocument();
    });

    it('can navigate between sections with arrow keys', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(getLastInput());
      expect(screen.getByRole('button', {name: 'All'})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      // Arrow right while an option is not focused does nothing
      await userEvent.keyboard('{ArrowRight}');
      expect(screen.getByRole('button', {name: 'All'})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      // Arrowing down to an option and arrowing to the right should select the first section
      await userEvent.keyboard('{ArrowDown}{ArrowDown}{ArrowRight}');
      expect(screen.getByRole('button', {name: 'Category 1'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
    });

    it('can add a new filter key by clicking an option in the menu', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(getLastInput());
      await userEvent.click(screen.getByRole('option', {name: 'age'}));

      expect(await screen.findByRole('row', {name: 'age:-24h'})).toBeInTheDocument();
    });

    it('does not close menu when clicking inside menu overlay', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      const input = getLastInput();
      await userEvent.click(input);

      // Menu should be open
      const listbox = await screen.findByRole('listbox');
      expect(listbox).toBeInTheDocument();
      expect(input).toHaveAttribute('aria-expanded', 'true');

      // Get the overlay element that wraps the menu
      // This simulates clicking on the overlay (like near a scrollbar)
      const overlay = listbox.parentElement;
      expect(overlay).toBeInTheDocument();

      // Create a mousedown event with cancelable: true so preventDefault works
      const mouseDownEvent = new MouseEvent('mousedown', {
        bubbles: true,
        cancelable: true,
      });

      // Dispatch the mousedown event
      // With our fix, preventDefault is called, preventing the blur
      // Without our fix, the input would blur and the menu would close
      overlay?.dispatchEvent(mouseDownEvent);

      // The key part: the mousedown should have had preventDefault called on it
      // This prevents the default behavior of shifting focus away from the input
      expect(mouseDownEvent.defaultPrevented).toBe(true);

      // Because preventDefault was called, the input should still be focused
      // and the menu should still be open
      expect(input).toHaveFocus();
      expect(screen.getByRole('listbox')).toBeInTheDocument();
      expect(input).toHaveAttribute('aria-expanded', 'true');
    });

    it('prevents blur when interacting with menu sections', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      const input = getLastInput();
      await userEvent.click(input);

      // Wait for menu to be open with sections
      const allButton = await screen.findByRole('button', {name: 'All'});
      expect(allButton).toBeInTheDocument();
      expect(input).toHaveAttribute('aria-expanded', 'true');

      // Get the section button's parent (which is part of the overlay)
      const sectionPane = allButton.parentElement;
      expect(sectionPane).toBeInTheDocument();

      // Simulate mousedown on the section pane
      const mouseDownEvent = new MouseEvent('mousedown', {
        bubbles: true,
        cancelable: true,
      });

      sectionPane?.dispatchEvent(mouseDownEvent);

      // The mousedown should have preventDefault called
      expect(mouseDownEvent.defaultPrevented).toBe(true);

      // Menu should still be open
      expect(screen.getByRole('listbox')).toBeInTheDocument();
      expect(input).toHaveAttribute('aria-expanded', 'true');
    });

    describe('recent filter keys', () => {
      beforeEach(() => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          body: [
            {query: 'assigned:me'},
            {query: 'assigned:me browser.name:firefox'},
            {query: 'assigned:me browser.name:firefox is:unresolved'},
          ],
        });
      });

      it('can select from recently-used filter keys', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} recentSearches={SavedSearchType.ISSUE} />
        );

        await userEvent.click(getLastInput());

        const recentFilterKeys = await screen.findAllByTestId('recent-filter-key');

        expect(recentFilterKeys).toHaveLength(3);
        expect(recentFilterKeys[0]).toHaveTextContent('assigned');
        expect(recentFilterKeys[1]).toHaveTextContent('browser');
        expect(recentFilterKeys[2]).toHaveTextContent('is');

        await userEvent.hover(recentFilterKeys[0]!);
        await userEvent.keyboard('{enter}{enter}');

        expect(await screen.findByRole('row', {name: 'assigned:""'})).toBeInTheDocument();
      });

      it('does not display filters present in the query', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery="assigned:me"
          />
        );

        await userEvent.click(getLastInput());

        // Should not show "assigned" in the recent filter keys
        const recentFilterKeys = await screen.findAllByTestId('recent-filter-key');
        expect(recentFilterKeys).toHaveLength(2);
        expect(recentFilterKeys[0]).toHaveTextContent('browser');
        expect(recentFilterKeys[1]).toHaveTextContent('is');
      });

      it('does not display recent filters that are not valid filter keys', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          body: [
            // Level is not a valid filter key
            {query: 'assigned:me level:error'},
            // Prototype keys should be treated as invalid filter keys
            {query: '__proto__:a'},
          ],
        });

        render(
          <SearchQueryBuilder {...defaultProps} recentSearches={SavedSearchType.ISSUE} />
        );

        await userEvent.click(getLastInput());

        // Should not show "level" in the recent filter keys
        const recentFilterKeys = await screen.findAllByTestId('recent-filter-key');
        expect(recentFilterKeys).toHaveLength(1);
        expect(recentFilterKeys[0]).toHaveTextContent('assigned');
      });

      it('can navigate up/down from recent filter gutter to other search keys', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery="is:unresolved"
          />
        );

        await userEvent.click(getLastInput());

        const recentFilterKeys = await screen.findAllByTestId('recent-filter-key');

        // Arrow down once should focus the first recent filter key
        await userEvent.keyboard('{ArrowDown}');
        await waitFor(() => {
          expect(getLastInput()).toHaveAttribute(
            'aria-activedescendant',
            recentFilterKeys[0]!.id
          );
        });

        // Arrow right should go to the next recent filter
        await userEvent.keyboard('{ArrowRight}');
        await waitFor(() => {
          expect(getLastInput()).toHaveAttribute(
            'aria-activedescendant',
            recentFilterKeys[1]!.id
          );
        });

        // Arrow down again skip to the next non-recent filter key
        await userEvent.keyboard('{ArrowDown}');
        await waitFor(() => {
          expect(getLastInput()).toHaveAttribute(
            'aria-activedescendant',
            screen.getByRole('option', {name: 'age'}).id
          );
        });

        // Arrow up should go back to the first recent filter key
        await userEvent.keyboard('{ArrowUp}');
        await waitFor(() => {
          expect(getLastInput()).toHaveAttribute(
            'aria-activedescendant',
            recentFilterKeys[0]!.id
          );
        });
      });
    });

    describe('recent searches', () => {
      beforeEach(() => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          body: [{query: 'assigned:me'}, {query: 'some recent query'}],
        });
      });

      afterEach(() => {
        jest.useRealTimers();
      });

      it('displays recent search queries when query is empty', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery=""
          />
        );

        await userEvent.click(getLastInput());

        // Should have a "Recent" category
        expect(await screen.findByRole('button', {name: 'Recent'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'assigned:me'})).toBeInTheDocument();
        expect(
          screen.getByRole('option', {name: 'some recent query'})
        ).toBeInTheDocument();
      });

      it('switches to keys menu when recent searches no longer exist', async () => {
        const {rerender} = render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery=""
          />
        );

        await userEvent.click(getLastInput());

        // Recent should be selected
        expect(screen.getByRole('button', {name: 'Recent'})).toHaveAttribute(
          'aria-selected',
          'true'
        );

        // Rerender without recent searches
        rerender(<SearchQueryBuilder {...defaultProps} />);

        // Recent should not exist anymore
        expect(screen.queryByRole('button', {name: 'Recent'})).not.toBeInTheDocument();
        // All should be selected
        expect(screen.getByRole('button', {name: 'All'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });

      it('when selecting a recent search, should reset query and call onSearch', async () => {
        const mockOnSearch = jest.fn();
        const mockCreateRecentSearch = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          method: 'POST',
        });

        render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery=""
            onSearch={mockOnSearch}
          />
        );

        await userEvent.click(getLastInput());

        const recentSearchOption = await screen.findByRole('option', {
          name: 'assigned:me',
        });
        jest.useFakeTimers();
        await userEvent.click(recentSearchOption, {delay: null});

        expect(mockCreateRecentSearch).not.toHaveBeenCalled();

        await act(() => jest.advanceTimersByTimeAsync(3000));
        jest.useRealTimers();
        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalledWith('assigned:me', expect.anything());
        });

        // Focus should be at the end of the query
        await waitFor(() => {
          expect(getLastInput()).toHaveFocus();
        });

        // Should call the endpoint to add this as a recent search
        expect(mockCreateRecentSearch).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: {query: 'assigned:me', type: SavedSearchType.ISSUE},
          })
        );
        expect(mockCreateRecentSearch).toHaveBeenCalledTimes(1);
      });

      it('saves a selected recent search when unmounted during the debounce', async () => {
        const mockCreateRecentSearch = MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          method: 'POST',
        });
        const {unmount} = render(
          <SearchQueryBuilder
            {...defaultProps}
            recentSearches={SavedSearchType.ISSUE}
            initialQuery=""
          />
        );

        await userEvent.click(getLastInput());
        const recentSearchOption = await screen.findByRole('option', {
          name: 'assigned:me',
        });
        jest.useFakeTimers();
        await userEvent.click(recentSearchOption, {delay: null});

        expect(mockCreateRecentSearch).not.toHaveBeenCalled();

        act(() => unmount());

        expect(mockCreateRecentSearch).toHaveBeenCalledWith(
          expect.anything(),
          expect.objectContaining({
            data: {query: 'assigned:me', type: SavedSearchType.ISSUE},
          })
        );
        expect(mockCreateRecentSearch).toHaveBeenCalledTimes(1);
      });
    });

    describe('logic category', () => {
      it('renders conditional and parenthetical filters', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
        await userEvent.click(getLastInput());

        // Should show conditionals button
        expect(await screen.findByRole('button', {name: 'Logic'})).toBeInTheDocument();
        await userEvent.click(screen.getByRole('button', {name: 'Logic'}));
        expect(await screen.findByRole('option', {name: '('})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: ')'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'AND'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'OR'})).toBeInTheDocument();
      });
    });
  });

  describe('mouse interactions', () => {
    it('shows attribute details when hovering over a filter key that Sentry defines', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="message:foo" />);

      await userEvent.hover(
        screen.getByRole('button', {name: 'Edit key for filter: message'})
      );

      expect(
        await screen.findByText('Error message or transaction name')
      ).toBeInTheDocument();
      expect(screen.getByText('Added by Sentry')).toBeInTheDocument();
    });

    it('shows attribute details when hovering over a filter key for a tag', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="tags[foo,string]:abc" />
      );

      await userEvent.hover(
        screen.getByRole('button', {name: 'Edit key for filter: tags[foo,string]'})
      );

      expect(
        await screen.findByText('A tag sent with one or more events')
      ).toBeInTheDocument();
      expect(screen.queryByText('Added by Sentry')).not.toBeInTheDocument();
    });

    it('shows the tag details when hovering over an explicit tag key that shares a field name', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={{
            ...defaultProps.filterKeys,
            'tags[message]': {key: 'tags[message]', name: 'message', kind: FieldKind.TAG},
          }}
          initialQuery="tags[message]:foo"
        />
      );

      await userEvent.hover(
        screen.getByRole('button', {name: 'Edit key for filter: message'})
      );

      expect(
        await screen.findByText('A tag sent with one or more events')
      ).toBeInTheDocument();
      expect(screen.queryByText('Added by Sentry')).not.toBeInTheDocument();
    });

    it('can remove a token by clicking the delete button', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:firefox custom_tag_name:123"
        />
      );

      expect(screen.getByRole('row', {name: 'browser.name:firefox'})).toBeInTheDocument();
      expect(screen.getByRole('row', {name: 'custom_tag_name:123'})).toBeInTheDocument();

      await userEvent.click(
        within(screen.getByRole('row', {name: 'browser.name:firefox'})).getByRole(
          'button',
          {name: 'Remove filter: browser.name'}
        )
      );

      // Browser name token should be removed
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();

      // Focus should be at the beginning of the query
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'})[0]
      ).toHaveFocus();

      // Custom tag token should still be present
      expect(screen.getByRole('row', {name: 'custom_tag_name:123'})).toBeInTheDocument();

      // onChange should have been called with the updated query
      expect(mockOnChange).toHaveBeenCalledWith('custom_tag_name:123', expect.anything());
    });

    it('can modify the operator by clicking into it', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Should display as "is" to start
      expect(
        within(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        ).getByText('is')
      ).toBeInTheDocument();

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'is not'}));

      // Token should be modified to be negated
      expect(
        screen.getByRole('row', {name: '!browser.name:firefox'})
      ).toBeInTheDocument();

      // Should now have "is not" label
      expect(
        within(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        ).getByText('is not')
      ).toBeInTheDocument();
    });

    it('escapes values with spaces and reserved characters', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));

      await userEvent.keyboard('assigned:some" value{enter}');

      // Value should be surrounded by quotes and escaped
      expect(
        screen.getByRole('row', {name: 'assigned:"some\\" value"'})
      ).toBeInTheDocument();
      // Display text should be display the original value
      expect(
        within(
          screen.getByRole('button', {name: 'Edit value for filter: assigned'})
        ).getByText('some" value')
      ).toBeInTheDocument();
    });

    it('can remove parens by clicking the delete button', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="(" />);

      expect(screen.getByRole('row', {name: '('})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('gridcell', {name: 'Delete ('}));

      expect(screen.queryByRole('row', {name: '('})).not.toBeInTheDocument();
    });

    it.each([
      ['browser.name:firefox (custom_tag_name:123)', 'browser.name:firefox'],
      ['browser.name:firefox ( ( custom_tag_name:123 ) )', 'browser.name:firefox'],
      ['(browser.name:firefox custom_tag_name:123)', '(browser.name:firefox )'],
    ])(
      'removes only parens left empty when removing a filter from %s',
      async (initialQuery, expectedQuery) => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery={initialQuery}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Remove filter: custom_tag_name'})
        );

        expect(mockOnChange).toHaveBeenCalledWith(expectedQuery, expect.anything());
      }
    );

    it('focuses where the parens were when removing the only filter inside them', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:firefox (custom_tag_name:123) browser.name:chrome"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Remove filter: custom_tag_name'})
      );

      expect(mockOnChange).toHaveBeenCalledWith(
        'browser.name:firefox browser.name:chrome',
        expect.anything()
      );
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'})[1]
      ).toHaveFocus();
    });

    describe('logic ops', () => {
      it('can remove logic selector by clicking the delete button', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="OR" />);

        expect(screen.getByRole('row', {name: 'OR'})).toBeInTheDocument();
        await userEvent.click(
          screen.getByRole('button', {name: 'Remove logic operator: OR'})
        );

        expect(screen.queryByRole('row', {name: 'OR'})).not.toBeInTheDocument();
      });

      it('can select a different logic operator', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="OR" />);

        expect(screen.getByRole('row', {name: 'OR'})).toBeInTheDocument();
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit logic operator: OR'})
        );
        await userEvent.click(screen.getByRole('option', {name: 'AND'}));

        expect(screen.getByRole('row', {name: 'AND'})).toBeInTheDocument();
      });
    });

    it('can click and drag to select tokens', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="is:unresolved" />);

      const grid = screen.getByRole('grid');
      const tokens = screen.getAllByRole('row');
      const freeText1 = tokens[0];
      const filter = tokens[1];
      const freeText2 = tokens[2];

      // jsdom does not support getBoundingClientRect, so we need to mock it for each item

      // First freeText area is 5px wide
      freeText1!.getBoundingClientRect = () => {
        return {top: 0, left: 10, bottom: 10, right: 15, width: 5, height: 10} as DOMRect;
      };
      // "is:unresolved" filter is 100px wide
      filter!.getBoundingClientRect = () => {
        return {
          top: 0,
          left: 15,
          bottom: 10,
          right: 115,
          width: 100,
          height: 10,
        } as DOMRect;
      };
      // Last freeText area is 200px wide
      freeText2!.getBoundingClientRect = () => {
        return {
          top: 0,
          left: 115,
          bottom: 10,
          right: 315,
          width: 200,
          height: 10,
        } as DOMRect;
      };

      // Note that jsdom does not do layout, so all coordinates are 0, 0
      await userEvent.pointer([
        // Start with 0, 5 so that we are on the first token
        {keys: '[MouseLeft>]', target: grid, coords: {x: 0, y: 5}},
        // Move to 50, 5 (within filter token)
        {target: grid, coords: {x: 50, y: 5}},
      ]);

      // all should be selected except the last free text
      await waitFor(() => {
        expect(freeText1).toHaveAttribute('aria-selected', 'true');
      });
      expect(filter).toHaveAttribute('aria-selected', 'true');
      expect(freeText2).toHaveAttribute('aria-selected', 'false');

      // Now move pointer to the end and below to select everything
      await userEvent.pointer([{target: grid, coords: {x: 400, y: 50}}]);

      // All tokens should be selected
      await waitFor(() => {
        expect(freeText2).toHaveAttribute('aria-selected', 'true');
      });
      expect(freeText1).toHaveAttribute('aria-selected', 'true');
      expect(filter).toHaveAttribute('aria-selected', 'true');

      // Now move pointer back to original position
      await userEvent.pointer([
        // Move to 100, 1 to select all tokens (which are at 0, 0)
        {target: grid, coords: {x: 0, y: 5}},
        // Release mouse button to finish selection
        {keys: '[/MouseLeft]', target: getLastInput()},
      ]);

      // All tokens should be deselected
      await waitFor(() => {
        expect(freeText1).toHaveAttribute('aria-selected', 'false');
      });
      expect(filter).toHaveAttribute('aria-selected', 'false');
      expect(freeText2).toHaveAttribute('aria-selected', 'false');
    });
  });

  describe('new search tokens', () => {
    it('can add an unsupported filter key and value', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder {...defaultProps} onChange={mockOnChange} initialQuery="" />
      );
      await userEvent.click(getLastInput());

      // Typing "foo", then " a:b" should add the "foo" text followed by a new token "a:b"
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'foo '
      );

      await userEvent.keyboard('a:b{enter}');

      expect(await screen.findByRole('row', {name: 'foo'})).toBeInTheDocument();
      expect(
        await screen.findByRole('row', {name: `a:${WildcardOperators.CONTAINS}b`})
      ).toBeInTheDocument();

      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnChange).toHaveBeenCalledWith(
        `foo a:${WildcardOperators.CONTAINS}b`,
        expect.anything()
      );
    });

    it('adds default value for filter when typing <filter>:', async () => {
      const mockOnChange = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onChange={mockOnChange} />);
      await userEvent.click(getLastInput());

      // Typing `is:` and escaping should result in `is:unresolved`
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'is:{escape}'
      );
      expect(await screen.findByRole('row', {name: 'is:unresolved'})).toBeInTheDocument();

      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnChange).toHaveBeenCalledWith('is:unresolved', expect.anything());
    });

    it.each([
      ['>', 'timesSeen:>100'],
      ['<', 'timesSeen:<100'],
      ['=', 'timesSeen:=100'],
    ])(
      'adds default value for numeric filter when typing <filter>%s',
      async (operator, expectedQuery) => {
        render(<SearchQueryBuilder {...defaultProps} />, {
          organization: numberOperatorConversionOrganization,
        });
        await userEvent.click(getLastInput());

        await userEvent.keyboard(`timesSeen${operator}{Escape}`);

        expect(await screen.findByRole('row', {name: expectedQuery})).toBeInTheDocument();
      }
    );

    it('does not add a default value for numeric filters without the feature flag', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.keyboard('timesSeen>');

      expect(getLastInput()).toHaveValue('timesSeen>');
    });

    it('adds default value for numeric tag filters from filter key metadata', async () => {
      render(<SearchQueryBuilder {...defaultProps} />, {
        organization: numberOperatorConversionOrganization,
      });
      await userEvent.click(getLastInput());

      await userEvent.paste('tags[bar,number]>');
      await userEvent.keyboard('{Escape}');

      expect(
        await screen.findByRole('row', {name: 'tags[bar,number]:>100'})
      ).toBeInTheDocument();
    });

    it('does not automatically create a filter for non-numeric keys with comparison operators', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.keyboard('browser.name>');

      expect(getLastInput()).toHaveValue('browser.name>');
      expect(
        screen.queryByRole('button', {name: 'Edit key for filter: browser.name'})
      ).not.toBeInTheDocument();
    });

    it('does not automatically create a filter if the user intends to wrap in quotes', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      // Starting with an opening quote and typing out Error: should stay as raw text
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        '"Error: foo"'
      );
      await waitFor(() => {
        expect(getLastInput()).toHaveValue('"Error: foo"');
      });
    });

    it('can search by key description', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.keyboard('assignee');

      // "assignee" is in the description of "assigned"
      expect(await screen.findByRole('option', {name: 'assigned'})).toBeInTheDocument();
    });

    it('can add a new token by clicking a key suggestion', async () => {
      const mockOnChange = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onChange={mockOnChange} />);

      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(screen.getByRole('option', {name: 'browser.name'}));

      // New token should be added with the correct key and default value
      expect(
        screen.getByRole('row', {name: `browser.name:${WildcardOperators.CONTAINS}""`})
      ).toBeInTheDocument();
      // onChange should not be called until exiting edit mode
      expect(mockOnChange).not.toHaveBeenCalled();

      await userEvent.click(await screen.findByRole('option', {name: 'Firefox'}));

      // New token should have a value, and selecting from dropdown switches operator to "is"
      expect(screen.getByRole('row', {name: 'browser.name:Firefox'})).toBeInTheDocument();

      // Now we call onChange
      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnChange).toHaveBeenCalledWith(
        'browser.name:Firefox',
        expect.anything()
      );
    });

    it('quotes colon-containing keys selected from key suggestions', async () => {
      const filterKey = 'imaginary.attribute:made_up_key';
      render(
        <SearchQueryBuilder
          {...defaultProps}
          fieldDefinitionGetter={(key, options) =>
            getFieldDefinition(key, 'span', options?.kind)
          }
          filterKeys={{
            ...defaultProps.filterKeys,
            [filterKey]: {
              key: filterKey,
              name: filterKey,
              kind: FieldKind.TAG,
              predefined: true,
              values: ['asdf'],
            },
          }}
        />
      );

      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.keyboard('imaginary');
      await userEvent.click(screen.getByRole('option', {name: filterKey}));

      expect(
        screen.getByRole('row', {name: `"${filterKey}":${WildcardOperators.CONTAINS}""`})
      ).toBeInTheDocument();
    });

    it('defaults to contains when adding a default-string filter', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.click(screen.getByRole('option', {name: 'custom_tag_name'}));

      expect(
        screen.getByRole('row', {name: `custom_tag_name:${WildcardOperators.CONTAINS}""`})
      ).toBeInTheDocument();
    });

    it('does not switch operator to "is" when filter already has a value', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery={`browser.name:${WildcardOperators.CONTAINS}firefox`}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));

      // Operator should remain "contains" since there was already a value
      expect(
        await screen.findByRole('row', {
          name: `browser.name:${WildcardOperators.CONTAINS}[firefox,Chrome]`,
        })
      ).toBeInTheDocument();
    });

    it('can add free text by typing', async () => {
      const mockOnSearch = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onSearch={mockOnSearch} />);

      await userEvent.click(getLastInput());
      await userEvent.type(screen.getByRole('combobox'), 'some free text{enter}');
      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledWith('some free text', expect.anything());
      });
      // Should still have text in the input
      expect(screen.getByRole('combobox')).toHaveValue('some free text');
      // Should have closed the menu
      expect(screen.getByRole('combobox')).toHaveAttribute('aria-expanded', 'false');
    });

    it('can add a filter after some free text', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(getLastInput());

      // XXX(malwilley): SearchQueryBuilderInput updates state in the render
      // function which causes an act warning despite using userEvent.click.
      // Cannot find a way to avoid this warning.
      jest.spyOn(console, 'error').mockImplementation(jest.fn());
      await userEvent.type(screen.getByRole('combobox'), 'some free text brow');
      await userEvent.click(screen.getByRole('option', {name: 'browser.name'}));
      jest.restoreAllMocks();

      // Filter value should have focus
      expect(await screen.findByLabelText('Edit filter value')).toHaveFocus();
      await userEvent.keyboard('foo{enter}');

      // Should have a free text token "some free text"
      expect(
        await screen.findByRole('row', {name: /some free text/})
      ).toBeInTheDocument();

      // Should have a filter token "browser.name:foo"
      expect(
        screen.getByRole('row', {name: `browser.name:${WildcardOperators.CONTAINS}foo`})
      ).toBeInTheDocument();
    });

    it('can add parens by typing', async () => {
      const mockOnChange = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onChange={mockOnChange} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('(');

      expect(await screen.findByRole('row', {name: '('})).toBeInTheDocument();

      expect(getLastInput()).toHaveFocus();

      // Should not commit changes until blur
      expect(mockOnChange).not.toHaveBeenCalled();

      await userEvent.click(document.body);

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith('(', expect.anything());
      });
      expect(mockOnChange).toHaveBeenCalledTimes(1);
    });

    it('can add parens after text', async () => {
      const mockOnChange = jest.fn();
      render(<SearchQueryBuilder {...defaultProps} onChange={mockOnChange} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo(');

      // Should separate into free text "foo" and left paren token
      expect(await screen.findByRole('row', {name: 'foo'})).toBeInTheDocument();
      expect(await screen.findByRole('row', {name: '('})).toBeInTheDocument();

      expect(getLastInput()).toHaveFocus();

      // Should not commit changes until blur
      expect(mockOnChange).not.toHaveBeenCalled();

      await userEvent.click(document.body);

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith('foo (', expect.anything());
      });
      expect(mockOnChange).toHaveBeenCalledTimes(1);
    });

    it('focuses the correct text input after typing boolean operators', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(getLastInput());

      // XXX(malwilley): SearchQueryBuilderInput updates state in the render
      // function which causes an act warning despite using userEvent.click.
      // Cannot find a way to avoid this warning.
      jest.spyOn(console, 'error').mockImplementation(jest.fn());
      await userEvent.keyboard('a or b{enter}');
      jest.restoreAllMocks();

      const lastInput = (await screen.findAllByTestId('query-builder-input')).at(-1);
      expect(lastInput).toHaveFocus();

      // Should have three tokens: a, or, b
      await screen.findByRole('row', {name: /a/});
      await screen.findByRole('row', {name: /or/});
      await screen.findByRole('row', {name: /b/});
    });

    it('converts text to filter when typing <filter>:', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'browser.name:'
      );

      const browserNameFilter = await screen.findByRole('row', {
        name: `browser.name:${WildcardOperators.CONTAINS}""`,
      });
      expect(browserNameFilter).toBeInTheDocument();
    });

    it('converts text to negated filter when typing !<filter>:', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        '!browser.name:'
      );

      const browserNameFilter = await screen.findByRole('row', {
        name: `!browser.name:${WildcardOperators.CONTAINS}""`,
      });
      expect(browserNameFilter).toBeInTheDocument();
    });

    it.each([
      ['!has:', '!has:""'],
      ['!timesSeen:', '!timesSeen:100'],
    ])('uses the filter key definition when typing %s', async (typed, filter) => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        typed
      );

      expect(await screen.findByRole('row', {name: filter})).toBeInTheDocument();
    });

    it('selects [Filtered] from dropdown', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);
      await userEvent.click(getLastInput());

      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'message:'
      );
      await userEvent.click(screen.getByRole('option', {name: '[Filtered]'}));

      // Selecting from dropdown switches operator from contains to "is"
      expect(
        await screen.findByRole('row', {name: 'message:"[Filtered]"'})
      ).toBeInTheDocument();
    });
  });

  describe('filter key suggestions', () => {
    it('highlights typed substrings in filter key suggestions', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(getLastInput());

      await userEvent.type(getLastInput(), 'bro');

      const browserNameOption = await screen.findByRole('option', {name: 'browser.name'});
      expect(
        within(browserNameOption).getByTestId('sqb-highlighted-match')
      ).toHaveTextContent('bro');
    });

    it('highlights filter key suggestion matches case-insensitively', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(getLastInput());

      await userEvent.type(getLastInput(), 'BRO');

      const browserNameOption = await screen.findByRole('option', {name: 'browser.name'});
      expect(
        within(browserNameOption).getByTestId('sqb-highlighted-match')
      ).toHaveTextContent('bro');
    });

    it('sorts prioritized filter keys above better scoring matches', async () => {
      // Options render the key followed by its value type, e.g. "agedate".
      const keyOrder = () =>
        screen
          .getAllByRole('option')
          .map(option => option.textContent ?? '')
          .filter(text => text.startsWith('age') || text.startsWith('message'));

      const {rerender} = render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(getLastInput());
      await userEvent.type(getLastInput(), 'age');

      // "age" scores better against the `age` key than against `message`
      await screen.findByRole('option', {name: 'age'});
      expect(keyOrder()[0]).toMatch(/^age/);

      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          prioritizedFilterKeys={['message']}
        />
      );

      await screen.findByRole('option', {name: 'message'});
      expect(keyOrder()[0]).toMatch(/^message/);
    });

    it('does not highlight non-contiguous fuzzy filter key matches', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(getLastInput());

      await userEvent.type(getLastInput(), 'browsr');

      const browserNameOption = await screen.findByRole('option', {name: 'browser.name'});
      expect(
        within(browserNameOption).queryByTestId('sqb-highlighted-match')
      ).not.toBeInTheDocument();
    });

    it('will suggest a filter key when typing its value', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
      await userEvent.click(getLastInput());

      // Typing "firefox" should show suggestions for the filter "browser.name"
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'firefox'
      );
      const suggestionItem = await screen.findByRole('option', {
        name: 'browser.name:Firefox',
      });

      // Clicking it should add the filter and put focus at the end
      await userEvent.click(suggestionItem);
      expect(
        await screen.findByRole('row', {name: 'browser.name:Firefox'})
      ).toBeInTheDocument();
      expect(getLastInput()).toHaveFocus();
    });

    it('will suggest a raw search when typing with a space', async () => {
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="" onSearch={mockOnSearch} />
      );
      await userEvent.click(getLastInput());

      // Typing "foo bar" should show a suggestion for the raw search "foo bar"
      await userEvent.type(
        screen.getByRole('combobox', {name: 'Add a search term'}),
        'foo bar'
      );
      const suggestionItem = await screen.findByRole('option', {name: '"foo bar"'});

      // Clicking it should add quotes and fire the search
      await userEvent.click(suggestionItem);
      expect(screen.getByRole('row', {name: '"foo bar"'})).toBeInTheDocument();
      expect(getLastInput()).toHaveFocus();
      expect(mockOnSearch).toHaveBeenCalledWith('"foo bar"', expect.anything());
    });

    describe('logic items', () => {
      it('will suggest logic items when typing its value', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);
        await userEvent.click(getLastInput());

        await userEvent.type(getLastInput(), 'and');
        const andSuggestionItem = await screen.findByRole('option', {name: 'AND'});
        expect(andSuggestionItem).toBeInTheDocument();

        await userEvent.clear(getLastInput());

        await userEvent.type(getLastInput(), 'or');
        const orSuggestionItem = await screen.findByRole('option', {name: 'OR'});
        expect(orSuggestionItem).toBeInTheDocument();
      });
    });
  });

  describe('keyboard interactions', () => {
    beforeEach(() => {
      // jsdom does not support clipboard API
      Object.assign(navigator, {clipboard: {writeText: jest.fn().mockResolvedValue('')}});
    });

    it('moves focus into key details on Arrow Right and back on Arrow Left', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          fieldDefinitionGetter={(key, options) =>
            getFieldDefinition(key, 'span', options?.kind)
          }
          filterKeys={{
            ...defaultProps.filterKeys,
            'db.system': {key: 'db.system', name: 'db.system', kind: FieldKind.TAG},
          }}
        />
      );

      await userEvent.click(screen.getByRole('combobox', {name: 'Add a search term'}));
      await userEvent.keyboard('db.system');
      await userEvent.keyboard('{ArrowDown}');
      const input = screen.getByRole('combobox', {name: 'Add a search term'});
      await screen.findByRole('link', {name: 'OpenTelemetry docs'});
      await userEvent.keyboard('{ArrowRight}');
      const focusedInDetails = document.activeElement;
      await userEvent.keyboard('{ArrowLeft}');

      expect(focusedInDetails).toBe(
        screen.getByRole('link', {name: 'OpenTelemetry docs'})
      );
      expect(input).toHaveFocus();
      expect(input).toHaveValue('db.system');
      expect(screen.getByRole('listbox')).toBeInTheDocument();
    });

    it('can remove a previous token by pressing backspace', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Focus into search (cursor be at end of the query)
      await userEvent.click(getLastInput());

      // Pressing backspace once should focus the previous token
      await userEvent.keyboard('{backspace}');
      expect(screen.queryByRole('row', {name: 'browser.name:firefox'})).toHaveFocus();

      // Pressing backspace again should remove the token
      await userEvent.keyboard('{backspace}');
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
    });

    it('can remove a subsequent token by pressing delete', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Put focus into the first input (before the token)
      await userEvent.click(
        screen.getAllByRole('combobox', {name: 'Add a search term'})[0]!
      );

      // Pressing delete once should focus the previous token
      await userEvent.keyboard('{delete}');
      expect(screen.queryByRole('row', {name: 'browser.name:firefox'})).toHaveFocus();

      // Pressing delete again should remove the token
      await userEvent.keyboard('{delete}');
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
    });

    it('can navigate between tokens with arrow keys', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox abc assigned:me"
        />
      );

      await userEvent.click(getLastInput());

      // Focus should be in the last text input
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
      ).toHaveFocus();

      // Left once focuses the assigned remove button
      await userEvent.keyboard('{arrowleft}');
      expect(screen.getByRole('button', {name: 'Remove filter: assigned'})).toHaveFocus();

      // Left again focuses the assigned filter value
      await userEvent.keyboard('{arrowleft}');
      expect(
        screen.getByRole('button', {name: 'Edit value for filter: assigned'})
      ).toHaveFocus();

      // Left again focuses the assigned operator
      await userEvent.keyboard('{arrowleft}');
      expect(
        screen.getByRole('button', {name: 'Edit operator for filter: assigned'})
      ).toHaveFocus();

      // Left again focuses the assigned key
      await userEvent.keyboard('{arrowleft}');
      expect(
        screen.getByRole('button', {name: 'Edit key for filter: assigned'})
      ).toHaveFocus();

      // Left again goes to the next text input between tokens
      await userEvent.keyboard('{arrowleft}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-2)
      ).toHaveFocus();

      // 4 more lefts go through the input text "abc" and to the next token
      await userEvent.keyboard('{arrowleft}{arrowleft}{arrowleft}{arrowleft}');
      expect(
        screen.getByRole('button', {name: 'Remove filter: browser.name'})
      ).toHaveFocus();

      // 1 right goes back to the text input
      await userEvent.keyboard('{arrowright}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-2)
      ).toHaveFocus();
    });

    it('skips over tokens when navigating with ctrl+arrow keys', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox assigned:me"
        />
      );

      await userEvent.click(getLastInput());

      expect(getLastInput()).toHaveFocus();

      // Ctrl+ArrowLeft should skip to the input to the left of assigned:me
      await userEvent.keyboard('{Control>}{ArrowLeft}{/Control}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-2)
      ).toHaveFocus();

      // Ctrl+ArrowRight should go back to the last input
      await userEvent.keyboard('{Control>}{ArrowRight}{/Control}');
      expect(getLastInput()).toHaveFocus();
    });

    it('extends selection with shift+arrow keys', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox assigned:me"
        />
      );

      await userEvent.click(getLastInput());

      // Shift+ArrowLeft should select assigned:me
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'assigned:me'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });

      // Shift+ArrowLeft again should select browser.name
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'browser.name:firefox'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
      // assigned:me should still be selected
      expect(screen.getByRole('row', {name: 'assigned:me'})).toHaveAttribute(
        'aria-selected',
        'true'
      );

      // Shift+ArrowRight should unselect browser.name:firefox
      await userEvent.keyboard('{Shift>}{ArrowRight}{/Shift}');
      await waitFor(() => {
        expect(
          screen.getByRole('row', {name: 'browser.name:firefox'})
        ).not.toHaveAttribute('aria-selected', 'true');
      });
      // assigned:me should still be selected
      expect(screen.getByRole('row', {name: 'assigned:me'})).toHaveAttribute(
        'aria-selected',
        'true'
      );
    });

    it('when focus is in a filter segment, backspace first focuses the filter then deletes it', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Focus the filter operator dropdown
      const opButton = await screen.findByRole('button', {
        name: 'Edit operator for filter: browser.name',
      });
      act(() => opButton.focus());

      // Pressing backspace once should focus the token
      await userEvent.keyboard('{backspace}');
      expect(screen.queryByRole('row', {name: 'browser.name:firefox'})).toHaveFocus();

      // Pressing backspace again should remove the token
      await userEvent.keyboard('{backspace}');
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
    });

    it('has a single tab stop', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      expect(document.body).toHaveFocus();

      // Tabbing in should focus the last input
      await userEvent.keyboard('{Tab}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
      ).toHaveFocus();

      // One more tab should go to the clear button
      await userEvent.keyboard('{Tab}');
      expect(screen.getByRole('button', {name: 'Clear search query'})).toHaveFocus();

      // Another should exit component
      await userEvent.keyboard('{Tab}');
      expect(document.body).toHaveFocus();
    });

    it('converts pasted text into tokens', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="" />);

      await userEvent.click(getLastInput());
      await userEvent.paste('browser.name:firefox');

      // Should have tokenized the pasted text
      expect(screen.getByRole('row', {name: 'browser.name:firefox'})).toBeInTheDocument();
      // Focus should be at the end of the pasted text
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
      ).toHaveFocus();
    });

    it('can remove parens with the keyboard', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="(" />);

      expect(screen.getByRole('row', {name: '('})).toBeInTheDocument();

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{backspace}{backspace}');

      expect(screen.queryByRole('row', {name: '('})).not.toBeInTheDocument();
    });

    it('removes enclosing parens when the only selected filter inside them is deleted', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:firefox (custom_tag_name:123)"
        />
      );

      await userEvent.click(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-2)!
      );
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'custom_tag_name:123'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
      await userEvent.keyboard('{backspace}');

      expect(mockOnChange).toHaveBeenCalledWith(
        'browser.name:firefox',
        expect.anything()
      );
    });

    it('can remove logic ops with the keyboard', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="and" />);

      expect(screen.getByRole('row', {name: 'and'})).toBeInTheDocument();

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{backspace}{backspace}');

      expect(screen.queryByRole('row', {name: 'and'})).not.toBeInTheDocument();
    });

    it('exits filter value when pressing escape', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      // Pressing escape will exit the filter value, so edit button will come back
      await userEvent.keyboard('{Escape}');
      expect(
        await screen.findByRole('button', {name: 'Edit value for filter: browser.name'})
      ).toBeInTheDocument();

      // Focus should now be to the right of the filter
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
      ).toHaveFocus();
    });

    it('backspace focuses filter when input is empty', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="age:-24h"
        />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: age'})
      );

      await userEvent.keyboard('{Backspace}');

      // Filter should now have focus, and no changes should have been made
      expect(screen.getByRole('row', {name: 'age:-24h'})).toHaveFocus();
      expect(mockOnChange).not.toHaveBeenCalled();
    });

    it('can select all and delete with ctrl+a', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:firefox foo"
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');

      // Should have selected the entire query
      for (const token of screen.getAllByRole('row')) {
        expect(token).toHaveAttribute('aria-selected', 'true');
      }

      // Focus should be on the selection key handler input
      expect(screen.getByTestId('selection-key-handler')).toHaveFocus();

      // Pressing delete should remove all selected tokens
      await userEvent.keyboard('{Backspace}');
      expect(mockOnChange).toHaveBeenCalledWith('', expect.anything());
    });

    it('focus goes to first input after ctrl+a and arrow left', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');

      // Pressing arrow left should put focus in first text input
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(0)
      ).toHaveFocus();
    });

    it('focus goes to last input after ctrl+a and arrow right', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');

      // Pressing arrow right should put focus in last text input
      await userEvent.keyboard('{ArrowRight}');
      expect(
        screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
      ).toHaveFocus();
    });

    it('replaces selection when a key is pressed', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('foo');
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
      expect(getLastInput()).toHaveFocus();
      expect(getLastInput()).toHaveValue('foo');
    });

    it('replaces selection with pasted content with ctrl+v', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.paste('foo');
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();
      expect(getLastInput()).toHaveFocus();
      expect(getLastInput()).toHaveValue('foo');
    });

    it('can copy selection with ctrl-c', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox foo" />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('{Control>}c{/Control}');

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        'browser.name:firefox foo'
      );
    });

    it('can cut selection with ctrl-x', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('{Control>}x{/Control}');

      expect(navigator.clipboard.writeText).toHaveBeenCalledWith('browser.name:firefox');
      expect(mockOnChange).toHaveBeenCalledWith('', expect.anything());
    });

    it('wraps selected tokens in parentheses with ( key', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved browser.name:chrome"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('(');

      expect(mockOnChange).toHaveBeenCalledWith(
        '( is:unresolved browser.name:chrome )',
        expect.anything()
      );
    });

    it('wraps selected tokens in parentheses with ) key', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved browser.name:chrome"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard(')');

      expect(mockOnChange).toHaveBeenCalledWith(
        '( is:unresolved browser.name:chrome )',
        expect.anything()
      );
    });

    it('wraps single selected token in parentheses', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'is:unresolved'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
      await userEvent.keyboard('(');

      expect(mockOnChange).toHaveBeenCalledWith('( is:unresolved )', expect.anything());
    });

    it('does not wrap when nothing is selected', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="is:unresolved" />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('(');

      expect(await screen.findByRole('row', {name: '('})).toBeInTheDocument();
    });

    it('wraps selected tokens correctly when existing parentheses are present', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="( is:unresolved ) browser.name:chrome"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      // Select only the browser.name token (shift+left)
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'browser.name:chrome'})).toHaveAttribute(
          'aria-selected',
          'true'
        );
      });
      await userEvent.keyboard('(');

      // Should wrap only the selected token, preserving existing parens
      expect(mockOnChange).toHaveBeenCalledWith(
        '( is:unresolved ) ( browser.name:chrome )',
        expect.anything()
      );
    });

    it('wraps selected tokens correctly when duplicate content appears earlier', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:firefox browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      // Select only the last browser.name token (shift+left)
      await userEvent.keyboard('{Shift>}{ArrowLeft}{/Shift}');
      await waitFor(() => {
        // Both have the same name, so just check something is selected
        const rows = screen.getAllByRole('row', {name: 'browser.name:firefox'});
        expect(rows[1]).toHaveAttribute('aria-selected', 'true');
      });
      await userEvent.keyboard('(');

      // Should wrap the second occurrence correctly
      expect(mockOnChange).toHaveBeenCalledWith(
        'browser.name:firefox ( browser.name:firefox )',
        expect.anything()
      );
    });

    it('places focus after the closing paren when wrapping', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved browser.name:chrome"
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('(');

      // After wrapping, focus should be at the end (last input)
      await waitFor(() => {
        expect(getLastInput()).toHaveFocus();
      });
    });

    it('can undo wrapping with ctrl-z', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved browser.name:chrome"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}');
      await userEvent.keyboard('(');

      expect(mockOnChange).toHaveBeenCalledWith(
        '( is:unresolved browser.name:chrome )',
        expect.anything()
      );

      await userEvent.keyboard('{Control>}z{/Control}');

      expect(await screen.findByRole('row', {name: 'is:unresolved'})).toBeInTheDocument();
      expect(
        await screen.findByRole('row', {name: 'browser.name:chrome'})
      ).toBeInTheDocument();
      expect(screen.queryByText('(')).not.toBeInTheDocument();
    });

    it('can undo last action with ctrl-z', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Clear search query removes the token
      await userEvent.click(screen.getByRole('button', {name: 'Clear search query'}));
      expect(
        screen.queryByRole('row', {name: 'browser.name:firefox'})
      ).not.toBeInTheDocument();

      // Ctrl+Z adds it back
      await userEvent.keyboard('{Control>}z{/Control}');
      expect(
        await screen.findByRole('row', {name: 'browser.name:firefox'})
      ).toBeInTheDocument();
    });

    it('works with excess undo actions', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      // Remove the token
      await userEvent.click(
        screen.getByRole('button', {name: 'Remove filter: browser.name'})
      );
      await waitFor(() => {
        expect(
          screen.queryByRole('row', {name: 'browser.name:firefox'})
        ).not.toBeInTheDocument();
      });

      // Ctrl+Z adds it back
      await userEvent.keyboard('{Control>}z{/Control}');
      expect(
        await screen.findByRole('row', {name: 'browser.name:firefox'})
      ).toBeInTheDocument();
      // Extra Ctrl-Z should not do anything
      await userEvent.keyboard('{Control>}z{/Control}');

      // Remove token again
      await userEvent.click(
        screen.getByRole('button', {name: 'Remove filter: browser.name'})
      );
      await waitFor(() => {
        expect(
          screen.queryByRole('row', {name: 'browser.name:firefox'})
        ).not.toBeInTheDocument();
      });

      // Ctrl+Z adds it back again
      await userEvent.keyboard('{Control>}z{/Control}');
      expect(
        await screen.findByRole('row', {name: 'browser.name:firefox'})
      ).toBeInTheDocument();
    });

    it('selects the value when pressing enter after typing it in', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      await userEvent.type(screen.getByRole('combobox'), 'randomValue');

      const listBox = screen.getByRole('checkbox', {name: 'Toggle randomValue'});
      expect(listBox).not.toBeChecked();

      await userEvent.keyboard('{arrowdown}{enter}');

      // Re-open filter value
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      const updatedListBox = screen.getByRole('checkbox', {name: 'Toggle randomValue'});
      expect(updatedListBox).toBeChecked();
    });

    describe('filter key combobox', () => {
      it.each([
        {
          description: 'goes to first item when pressing arrow down',
          arrow: '{ArrowDown}',
          expected: 'option-age',
        },
        {
          description: 'goes to last item when pressing arrow up',
          arrow: '{ArrowUp}',
          expected: 'option-custom_tag_name',
        },
        {
          description: 'goes to first item when pressing arrow down on the last item',
          arrow: '{ArrowDown}{ArrowUp}',
          expected: 'option-custom_tag_name',
        },
        {
          description: 'goes to last item when pressing arrow up on the first item',
          arrow: '{ArrowUp}{ArrowDown}',
          expected: 'option-age',
        },
        {
          description: 'goes to the last item after going from second up to first',
          arrow: '{ArrowDown}{ArrowDown}{ArrowUp}{ArrowUp}',
          expected: 'option-custom_tag_name',
        },
        {
          description:
            'goes to the first item after going from second last item up to first',
          arrow: '{ArrowUp}{ArrowUp}{ArrowDown}{ArrowDown}',
          expected: 'option-age',
        },
      ])('$description', async ({arrow, expected}) => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
        );

        await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter key'}));

        await userEvent.keyboard(arrow);
        const input = await screen.findByRole('combobox', {name: 'Edit filter key'});
        expect(input).toHaveAttribute(
          'aria-activedescendant',
          expect.stringContaining(expected)
        );
      });
    });
  });

  describe('token values', () => {
    it('supports grouped token value suggestions', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="assigned:me" />);
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: assigned'})
      );

      const groups = within(screen.getByRole('listbox')).getAllByRole('group');

      // First group is selected option, second is "Suggested", third is "All"
      expect(groups).toHaveLength(3);
      expect(
        within(screen.getByRole('listbox')).getByText('Suggested')
      ).toBeInTheDocument();
      expect(within(screen.getByRole('listbox')).getByText('All')).toBeInTheDocument();

      // First group is the selected "me"
      expect(within(groups[0]!).getByRole('option', {name: 'me'})).toBeInTheDocument();
      // Second group is the remaining option in the "Suggested" section
      expect(
        within(groups[1]!).getByRole('option', {name: 'unassigned'})
      ).toBeInTheDocument();
      // Third group are the options under the "All" section
      expect(
        within(groups[2]!).getByRole('option', {name: 'person1@sentry.io'})
      ).toBeInTheDocument();
      expect(
        within(groups[2]!).getByRole('option', {name: 'person2@sentry.io'})
      ).toBeInTheDocument();
    });

    it('fetches tag values', async () => {
      const mockGetTagValues = jest.fn().mockResolvedValue(['tag_value_one']);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="custom_tag_name:"
          getTagValues={mockGetTagValues}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: custom_tag_name'})
      );
      await screen.findByRole('option', {name: 'tag_value_one'});
      await userEvent.click(screen.getByRole('option', {name: 'tag_value_one'}));

      expect(
        await screen.findByRole('row', {name: 'custom_tag_name:tag_value_one'})
      ).toBeInTheDocument();
    });

    it('does not crash when opening values for Object prototype filter keys', async () => {
      const mockGetTagValues = jest.fn().mockResolvedValue(['tag_value_one']);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          getTagValues={mockGetTagValues}
          initialQuery="constructor:something"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: constructor'})
      );

      expect(
        await screen.findByRole('option', {name: 'tag_value_one'})
      ).toBeInTheDocument();
    });

    it('shows value counts in the dropdown when the response includes them', async () => {
      const mockGetTagValues = jest
        .fn()
        .mockResolvedValue([{value: 'tag_value_one', count: 1234}]);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="custom_tag_name:"
          getTagValues={mockGetTagValues}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: custom_tag_name'})
      );

      const option = await screen.findByRole('option', {name: /tag_value_one/});

      expect(within(option).getByText('1.2K')).toBeInTheDocument();
    });

    it('unescapes asterisks before fetching tag value suggestions', async () => {
      const mockGetTagValues = jest.fn().mockResolvedValue([]);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="custom_tag_name:"
          getTagValues={mockGetTagValues}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: custom_tag_name'})
      );
      await userEvent.type(screen.getByRole('combobox'), '\\*\\*\\*\\*');

      await waitFor(() => {
        expect(mockGetTagValues).toHaveBeenCalledWith(
          expect.objectContaining({
            tag: expect.objectContaining({key: 'custom_tag_name'}),
            searchQuery: '****',
          })
        );
      });
    });

    it('sets the value as not selected when no comma is present', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      await userEvent.type(screen.getByRole('combobox'), 'randomValue');

      const listBox = screen.getByRole('checkbox', {name: 'Toggle randomValue'});
      expect(listBox).not.toBeChecked();
    });

    it('sets the value as selected when a trailing comma is present', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      await userEvent.type(screen.getByRole('combobox'), 'randomValue,');

      const listBox = screen.getByRole('checkbox', {name: 'Toggle randomValue'});
      expect(listBox).toBeChecked();
    });

    it('splits a pasted comma-separated value into separate values', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:Firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      // Pasting bypasses the per-keystroke comma delimiter, so the whole string
      // reaches the commit path and must still split into separate values rather
      // than collapse into one quoted value.
      await userEvent.paste('foo,bar');
      await userEvent.keyboard('{enter}');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:[Firefox,foo,bar]',
          expect.anything()
        );
      });
    });

    it('splits a pasted comma-separated value into chips before committing', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      await userEvent.paste('foo,bar');

      // "foo" becomes its own chip immediately rather than sitting in the input
      // as raw comma-separated text; the trailing "bar" stays in the input.
      expect(
        await screen.findByRole('button', {name: 'Edit value: foo'})
      ).toBeInTheDocument();
      expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
        'bar'
      );
    });

    it('drops empty segments from consecutive commas when pasting', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:Firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      // Consecutive commas must not produce blank or literal-comma chips
      await userEvent.paste('foo,,,');
      await userEvent.keyboard('{enter}');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:[Firefox,foo]',
          expect.anything()
        );
      });
    });

    it('commits nothing when pasting only commas', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      await userEvent.paste(',,,');

      // No stray chip is created; only the original Firefox chip remains
      expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue('');
      expect(screen.getAllByRole('button', {name: /^Edit value:/})).toHaveLength(1);
      expect(
        screen.getByRole('button', {name: 'Edit value: Firefox'})
      ).toBeInTheDocument();
    });

    it('strips multiple wildcards into a single wildcard', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:Firefox"
        />
      );

      // Click into filter value (button to edit will no longer exist)
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      expect(
        screen.queryByRole('button', {name: 'Edit value for filter: browser.name'})
      ).not.toBeInTheDocument();

      await userEvent.type(
        screen.getByRole('combobox'),
        '****random****Value*****{enter}'
      );
      expect(mockOnChange).toHaveBeenCalledWith(
        'browser.name:[Firefox,*random*Value*]',
        expect.anything()
      );
    });

    it('escapes literal asterisks when adding a dropdown value', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={{
            ...defaultProps.filterKeys,
            [FieldKey.BROWSER_NAME]: {
              ...FILTER_KEYS[FieldKey.BROWSER_NAME]!,
              values: [
                ...((FILTER_KEYS[FieldKey.BROWSER_NAME]?.values as
                  | string[]
                  | undefined) ?? []),
                'test*',
              ],
            },
          }}
          onChange={mockOnChange}
          initialQuery="browser.name:Firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      await userEvent.type(screen.getByRole('combobox'), 'test');
      await userEvent.click(screen.getByRole('option', {name: 'test*'}));

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:[Firefox,test\\*]',
          expect.anything()
        );
      });
    });

    it('escapes literal asterisks when selecting a single-value dropdown option', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={{
            ...defaultProps.filterKeys,
            [FieldKey.IS]: {
              ...FILTER_KEYS[FieldKey.IS]!,
              values: [
                ...((FILTER_KEYS[FieldKey.IS]?.values as string[] | undefined) ?? []),
                'test*',
              ],
            },
          }}
          onChange={mockOnChange}
          initialQuery="is:unresolved"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: is'})
      );
      await userEvent.type(screen.getByRole('combobox'), 'test');
      await userEvent.click(screen.getByRole('option', {name: 'test*'}));

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith('is:test\\*', expect.anything());
      });
    });

    it('preserves quoted syntax when selecting a value for a user attribute', async () => {
      const mockOnChange = jest.fn();
      const filterKey = 'imaginary.attribute:made_up_key';
      render(
        <SearchQueryBuilder
          {...defaultProps}
          fieldDefinitionGetter={(key, options) =>
            getFieldDefinition(key, 'span', options?.kind)
          }
          filterKeys={{
            ...defaultProps.filterKeys,
            [filterKey]: {
              key: filterKey,
              name: filterKey,
              kind: FieldKind.TAG,
              predefined: true,
              values: ['asdf'],
            },
          }}
          onChange={mockOnChange}
          initialQuery={`"${filterKey}":${WildcardOperators.CONTAINS}""`}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: `Edit value for filter: ${filterKey}`})
      );
      await userEvent.click(screen.getByRole('option', {name: 'asdf'}));

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          `"${filterKey}":asdf`,
          expect.anything()
        );
      });
    });

    describe('asterisk escape policy', () => {
      it('preserves a manually-typed wildcard', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo*{enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:foo*',
            expect.anything()
          );
        });
      });

      it('preserves a manually-typed escaped asterisk', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo\\*{enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:foo\\*',
            expect.anything()
          );
        });
      });

      it('preserves a typed wildcard when clicking the typed option', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo*');
        await userEvent.click(await screen.findByRole('option', {name: 'foo*'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:foo*',
            expect.anything()
          );
        });
      });

      it('preserves a typed escaped asterisk when clicking the typed option', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo\\*');
        await userEvent.click(await screen.findByRole('option', {name: 'foo*'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:foo\\*',
            expect.anything()
          );
        });
      });

      it('preserves each form in a mixed multi-value list', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo*,bar\\*{enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:[foo*,bar\\*]',
            expect.anything()
          );
        });
      });

      it('escapes a predefined dropdown value without touching an existing manual wildcard', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            filterKeys={{
              ...defaultProps.filterKeys,
              [FieldKey.BROWSER_NAME]: {
                ...FILTER_KEYS[FieldKey.BROWSER_NAME]!,
                values: [
                  ...((FILTER_KEYS[FieldKey.BROWSER_NAME]?.values as
                    | string[]
                    | undefined) ?? []),
                  'test*',
                ],
              },
            }}
            onChange={mockOnChange}
            initialQuery="browser.name:foo*"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.type(screen.getByRole('combobox'), 'test');
        await userEvent.click(screen.getByRole('option', {name: 'test*'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:[foo*,test\\*]',
            expect.anything()
          );
        });
      });

      it('preserves a manual wildcard when deselecting a neighbor via row click', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:[test*,Chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:test*',
            expect.anything()
          );
        });
      });

      it('preserves a manual wildcard when deselecting a neighbor via checkbox', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[test*,Chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );

        expect(
          await screen.findByRole('row', {name: 'browser.name:test*'})
        ).toBeInTheDocument();
      });

      it('preserves both wildcard and literal forms when deselecting a neighbor', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery={'browser.name:[foo*,bar\\*,Chrome]'}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:[foo*,bar\\*]',
            expect.anything()
          );
        });
      });

      it('renders an escaped asterisk with the escape visible in the filter chip', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery={'browser.name:foo\\*'} />
        );

        expect(
          await within(
            screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
          ).findByText('foo\\*')
        ).toBeInTheDocument();
      });

      it('renders a wildcard asterisk without an escape in the filter chip', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:foo*" />);

        expect(
          await within(
            screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
          ).findByText('foo*')
        ).toBeInTheDocument();
      });
    });
  });

  describe('filter types', () => {
    describe('is', () => {
      it('shows attribute details when hovering over the key in the operator label', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="is:unresolved" />);

        await userEvent.hover(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: is'})
          ).getByText('is')
        );

        expect(
          await screen.findByText(
            'The properties of an issue (i.e. Resolved, unresolved)'
          )
        ).toBeInTheDocument();
        expect(screen.getByText('Added by Sentry')).toBeInTheDocument();
      });

      it('can modify the value by clicking into it', async () => {
        // `is` only accepts single values
        render(<SearchQueryBuilder {...defaultProps} initialQuery="is:unresolved" />);

        // Should display as "unresolved" to start
        expect(
          within(
            screen.getByRole('button', {name: 'Edit value for filter: is'})
          ).getByText('unresolved')
        ).toBeInTheDocument();

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: is'})
        );
        // Should have placeholder text of previous value
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveAttribute(
          'placeholder',
          'unresolved'
        );

        // Clicking the "resolved" option should update the value
        await userEvent.click(await screen.findByRole('option', {name: 'resolved'}));
        expect(screen.getByRole('row', {name: 'is:resolved'})).toBeInTheDocument();
        expect(
          within(
            screen.getByRole('button', {name: 'Edit value for filter: is'})
          ).getByText('resolved')
        ).toBeInTheDocument();
      });

      it('defaults to unresolved when there is no value', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="is:" />);

        // Click into value and press enter with no value
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: is'})
        );
        await userEvent.keyboard('{enter}');

        // Should be is:unresolved
        expect(
          await screen.findByRole('row', {name: 'is:unresolved'})
        ).toBeInTheDocument();
      });

      it('shows tooltip with field description when hovering over operator label', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="assigned:me" />);

        await userEvent.hover(screen.getByText('assigned'));

        expect(
          await screen.findByText('Assignee of the issue as a user ID')
        ).toBeInTheDocument();
      });
    });

    describe('has', () => {
      it('shows attribute details when hovering over the key in the operator label', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="has:key" />);

        await userEvent.hover(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: has'})
          ).getByText('has')
        );

        expect(
          await screen.findByText('Determines if a tag or field exists in an event')
        ).toBeInTheDocument();
        expect(screen.getByText('Added by Sentry')).toBeInTheDocument();
      });

      it('display has and does not have as options', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="has:key"
          />
        );

        expect(
          within(
            screen.getByRole('button', {name: 'Edit value for filter: has'})
          ).getByText('key')
        ).toBeInTheDocument();

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: has'})
        );
        await userEvent.click(await screen.findByRole('option', {name: 'does not have'}));
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith('!has:key', expect.anything());
        });
        expect(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: has'})
          ).getByText('does not have')
        ).toBeInTheDocument();
      });

      it('seeds the attribute into the input when the value is clicked', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="has:browser.name" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: has'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});

        expect(input).toHaveFocus();
        expect(input).toHaveValue('browser.name');
      });

      it('keeps the surrounding attribute when a typo is fixed in place', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="has:browser.naem"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: has'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.click(input);
        await userEvent.keyboard('{Backspace}{Backspace}me{Enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'has:browser.name',
            expect.anything()
          );
        });
      });

      it('replaces the whole attribute when the seeded text is cleared', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="has:browser.name"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: has'})
        );
        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        await userEvent.keyboard('custom_tag_name{Enter}');

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'has:custom_tag_name',
            expect.anything()
          );
        });
      });

      it('leaves the attribute unchanged when the value is clicked and dismissed', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="has:browser.name"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: has'})
        );
        await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.keyboard('{Escape}');

        expect(
          await screen.findByRole('row', {name: 'has:browser.name'})
        ).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });
    });

    describe('string', () => {
      it('resets to an empty string when the last value is removed', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Removing the only value chip resets the value to empty quotes `""`
        await userEvent.click(
          await screen.findByRole('button', {name: 'Remove value: firefox'})
        );
        expect(
          await screen.findByRole('row', {name: 'browser.name:""'})
        ).toBeInTheDocument();
      });

      it('can modify operator for filter with multiple values', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome]"
            onChange={mockOnChange}
          />
        );

        // Should display as "is" to start
        expect(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
          ).getByText('is')
        ).toBeInTheDocument();

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        );
        await userEvent.click(screen.getByRole('option', {name: 'is not'}));

        // Token should be modified to be negated
        expect(
          screen.getByRole('row', {name: '!browser.name:[firefox,chrome]'})
        ).toBeInTheDocument();

        // Should now have "is not" label
        expect(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
          ).getByText('is not')
        ).toBeInTheDocument();

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            '!browser.name:[firefox,chrome]',
            expect.anything()
          );
        });

        expect(mockOnChange).toHaveBeenCalledTimes(1);
      });

      it('can modify the value by clicking into it (multi-select)', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
        );

        // Should display as "firefox" to start
        expect(
          within(
            screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
          ).getByText('firefox')
        ).toBeInTheDocument();

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        // Previous values render as chips and the input starts empty
        expect(
          screen.getByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue('');

        // Clicking the "Chrome option should add it to the list and commit changes
        await userEvent.click(screen.getByRole('option', {name: 'Chrome'}));
        expect(
          screen.getByRole('row', {name: 'browser.name:[firefox,Chrome]'})
        ).toBeInTheDocument();
        const valueButton = screen.getByRole('button', {
          name: 'Edit value for filter: browser.name',
        });
        expect(within(valueButton).getByText('firefox')).toBeInTheDocument();
        expect(within(valueButton).getByText('or')).toBeInTheDocument();
        expect(within(valueButton).getByText('Chrome')).toBeInTheDocument();
      });

      it('can modify the key by clicking into it', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onChange={mockOnChange}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
        );

        // Should start with an input with the previous value
        const combobox = screen.getByRole('combobox', {name: 'Edit filter key'});
        await waitFor(() => expect(combobox).toHaveValue('browser.name'));

        await userEvent.clear(combobox);
        await userEvent.click(screen.getByRole('option', {name: 'custom_tag_name'}));

        await waitFor(() => {
          expect(
            screen.getByRole('row', {name: 'custom_tag_name:firefox'})
          ).toBeInTheDocument();
        });
        expect(getLastInput()).toHaveFocus();

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'custom_tag_name:firefox',
            expect.anything()
          );
        });

        expect(mockOnChange).toHaveBeenCalledTimes(1);
      });

      it('resets the filter value when changing filter key to a different type', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onChange={mockOnChange}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
        );
        // Should start with an input with the previous value
        const combobox = screen.getByRole('combobox', {name: 'Edit filter key'});
        await waitFor(() => expect(combobox).toHaveValue('browser.name'));

        await userEvent.clear(combobox);
        await userEvent.click(screen.getByRole('option', {name: 'age'}));

        await waitFor(() => {
          expect(screen.getByRole('row', {name: 'age:-24h'})).toBeInTheDocument();
        });
        // Filter value should have focus
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();

        // Because we are changing the filter value, we don't want to call onChange
        expect(mockOnChange).not.toHaveBeenCalled();
      });

      it('keeps focus inside value when multi-selecting with checkboxes', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onChange={mockOnChange}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        // Previous value renders as a chip and the input starts empty
        expect(
          await screen.findByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue('');

        // Toggling off the "firefox" option should:
        // - Commit an empty string as the filter value
        // - Remove the firefox chip
        // - Keep focus inside the input
        // - Not call onChange
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle firefox'})
        );
        expect(
          await screen.findByRole('row', {name: 'browser.name:""'})
        ).toBeInTheDocument();
        await waitFor(() => {
          expect(
            screen.queryByRole('button', {name: 'Edit value: firefox'})
          ).not.toBeInTheDocument();
        });
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();
        expect(mockOnChange).not.toHaveBeenCalled();

        // Toggling on the "Chrome" option should:
        // - Commit the value "Chrome" to the filter
        // - Render a "Chrome" chip
        // - Keep focus inside the input
        // - Still not call onChange
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );
        expect(
          await screen.findByRole('row', {name: 'browser.name:Chrome'})
        ).toBeInTheDocument();
        expect(
          await screen.findByRole('button', {name: 'Edit value: Chrome'})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();
        expect(mockOnChange).not.toHaveBeenCalled();

        // Clicking outside of the input should call onChange
        await userEvent.click(document.body);
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:Chrome',
            expect.anything()
          );
        });
      });

      it('keeps focus inside value when multi-selecting with ctrl+enter', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onChange={mockOnChange}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Arrow down two places to "Chrome" option
        await userEvent.keyboard('{ArrowDown}{ArrowDown}');
        // Pressing ctrl+enter should toggle the option and keep focus inside the input
        await userEvent.keyboard('{Control>}{Enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,Chrome]'})
        ).toBeInTheDocument();
        expect(
          await screen.findByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();
        expect(
          screen.getByRole('button', {name: 'Edit value: Chrome'})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();

        // onChange should not be called until exiting edit mode
        expect(mockOnChange).not.toHaveBeenCalled();

        await userEvent.keyboard('{Escape}');
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:[firefox,Chrome]',
            expect.anything()
          );
        });
      });

      it('keeps focus inside value when multi-selecting with ctrl+click', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox"
            onChange={mockOnChange}
          />
        );

        const user = userEvent.setup();

        await user.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Clicking option while holding Ctrl should toggle the option and keep focus inside the input
        await user.keyboard('{Control>}');
        await user.click(screen.getByRole('option', {name: 'Chrome'}));
        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,Chrome]'})
        ).toBeInTheDocument();
        expect(
          await screen.findByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();
        expect(
          screen.getByRole('button', {name: 'Edit value: Chrome'})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();

        // onChange should not be called until exiting edit mode
        expect(mockOnChange).not.toHaveBeenCalled();

        await userEvent.keyboard('{Escape}');
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'browser.name:[firefox,Chrome]',
            expect.anything()
          );
        });
      });

      it('does not re-add a value that is toggled off while being edited', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome]"
            onChange={mockOnChange}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift the firefox chip into the input for editing
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: firefox'})
        );
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
          'firefox'
        );

        // Toggling firefox off should cancel the edit instead of leaving it staged
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle firefox'})
        );
        await waitFor(() => {
          expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
            ''
          );
        });

        // Blurring should not re-add the toggled-off value
        await userEvent.click(document.body);
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenLastCalledWith(
            'browser.name:chrome',
            expect.anything()
          );
        });
      });

      it('re-anchors a chip edit when an earlier value is toggled off', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome,safari]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Edit the last chip, then clear it
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: safari'})
        );
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);

        // Toggle an earlier value off from the dropdown — this shifts the token
        // indices without going through the chip's remove button
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle firefox'})
        );

        // The replacement must update the edited chip's (shifted) slot rather than
        // append after a now-stale index
        await userEvent.type(input, 'edge');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[chrome,edge]'})
        ).toBeInTheDocument();
      });

      it('re-anchors a mid-row partial when an earlier value is toggled off', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome,safari]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Edit the middle chip, then commit a value with a trailing comma so the
        // input becomes a bare insertion point sitting mid-row (behind edge)
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: chrome'})
        );
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        await userEvent.type(input, 'edge,');
        expect(
          await screen.findByRole('button', {name: 'Edit value: edge'})
        ).toBeInTheDocument();

        // Toggling an earlier value off shifts indices under the bare insertion
        // point, which must follow rather than commit the partial to the end
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle firefox'})
        );
        await userEvent.type(input, 'x');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[edge,x,safari]'})
        ).toBeInTheDocument();
      });

      it('keeps a pasted value adjacent when it duplicates an existing chip', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome,safari]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Edit the middle chip, then paste values where one duplicates an existing
        // chip (firefox). The duplicate collapses on save, so it must not count
        // toward where the trailing partial lands
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: chrome'})
        );
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        await userEvent.paste('firefox,edge,x');
        await userEvent.keyboard('{enter}');

        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,edge,x,safari]'})
        ).toBeInTheDocument();
      });

      it('commits pending input when a different chip is clicked to edit', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Type a value but don't commit it, then click another chip to edit it.
        // The uncommitted text must be saved rather than silently dropped.
        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.type(input, 'safari');
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: firefox'})
        );

        // The clicked chip is now lifted for editing; committing it back unchanged
        // leaves the previously typed value in place
        expect(input).toHaveValue('firefox');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,chrome,safari]'})
        ).toBeInTheDocument();
      });

      it('keeps a pasted value adjacent when it duplicates a quoted existing chip', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery='browser.name:["foo bar",chrome,safari]'
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Edit the middle chip, then paste a value that duplicates the existing
        // quoted chip. Matching the stored (unescaped) form must recognize it as a
        // duplicate so it doesn't count toward where the trailing partial lands
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: chrome'})
        );
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        await userEvent.paste('"foo bar",edge,x');
        await userEvent.keyboard('{enter}');

        expect(
          await screen.findByRole('row', {name: 'browser.name:["foo bar",edge,x,safari]'})
        ).toBeInTheDocument();
      });

      it('preserves duplicate values when editing one of them', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,firefox]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Both duplicate chips render
        const chips = await screen.findAllByRole('button', {name: 'Edit value: firefox'});
        expect(chips).toHaveLength(2);

        // Editing the second one only hides that chip; the other remains
        await userEvent.click(chips[1]!);
        expect(
          screen.getByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();

        // Committing a new value keeps the untouched duplicate
        await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));
        await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));
        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,Chrome]'})
        ).toBeInTheDocument();
      });

      it('removes only the targeted duplicate when deleting a chip', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,firefox]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const removeButtons = await screen.findAllByRole('button', {
          name: 'Remove value: firefox',
        });
        expect(removeButtons).toHaveLength(2);

        // Removing one chip leaves the other intact
        await userEvent.click(removeButtons[0]!);
        expect(
          await screen.findByRole('row', {name: 'browser.name:firefox'})
        ).toBeInTheDocument();
      });

      it('re-quotes an edited value that contains spaces', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery='browser.name:["foo bar",chrome]'
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // The chip lifts into the input in its unescaped form
        await userEvent.click(
          await screen.findByRole('button', {name: 'Edit value: foo bar'})
        );
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
          'foo bar'
        );

        // Committing it unchanged must round-trip the quotes, not corrupt the query
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:["foo bar",chrome]'})
        ).toBeInTheDocument();
      });

      it('collapses many selected options', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[one,two,three,four]"
          />
        );

        const valueButton = await screen.findByRole('button', {
          name: 'Edit value for filter: browser.name',
        });
        expect(within(valueButton).getByText('one')).toBeInTheDocument();
        expect(within(valueButton).getByText('two')).toBeInTheDocument();
        expect(within(valueButton).getByText('three')).toBeInTheDocument();
        expect(within(valueButton).getByText('+1')).toBeInTheDocument();
        expect(within(valueButton).queryByText('four')).not.toBeInTheDocument();
        expect(within(valueButton).getAllByText('or')).toHaveLength(2);
      });

      it('renders and between negated multi-value filters', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="!browser.name:[one,two,three]"
          />
        );

        const valueButton = await screen.findByRole('button', {
          name: 'Edit value for filter: browser.name',
        });
        expect(within(valueButton).getByText('one')).toBeInTheDocument();
        expect(within(valueButton).getByText('two')).toBeInTheDocument();
        expect(within(valueButton).getByText('three')).toBeInTheDocument();
        expect(within(valueButton).getAllByText('and')).toHaveLength(2);
        expect(within(valueButton).queryByText('or')).not.toBeInTheDocument();
      });

      it('moves selected values to the top when opening a predefined multi-select', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[Firefox,Chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(
          within(await screen.findByRole('listbox'))
            .getAllByRole('option')
            .map(option => option.textContent)
        ).toEqual(['Firefox', 'Chrome', 'Safari', 'Edge']);
      });

      it('does not reorder items when toggling a selection', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const listbox = await screen.findByRole('listbox');
        const initialOptions = within(listbox)
          .getAllByRole('option')
          .map(option => option.textContent);

        // Toggle Chrome on via checkbox
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );

        // Wait for the value to be committed
        expect(
          await screen.findByRole('row', {name: 'browser.name:[firefox,Chrome]'})
        ).toBeInTheDocument();

        // Options should remain in the same order
        const optionsAfterToggle = within(screen.getByRole('listbox'))
          .getAllByRole('option')
          .map(option => option.textContent);
        expect(optionsAfterToggle).toEqual(initialOptions);
      });

      it('does not reset frozen order when predefined sections rebuild', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="assigned:[person1@sentry.io,me]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: assigned'})
        );

        const listbox = await screen.findByRole('listbox');
        const initialOptions = within(listbox)
          .getAllByRole('option')
          .map(option => option.textContent);

        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle person1@sentry.io'})
        );

        expect(await screen.findByRole('row', {name: 'assigned:me'})).toBeInTheDocument();

        const optionsAfterToggle = within(screen.getByRole('listbox'))
          .getAllByRole('option')
          .map(option => option.textContent);
        expect(optionsAfterToggle).toEqual(initialOptions);
      });

      it('tracks an analytics event when selecting a value via its checkbox', async () => {
        const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
        render(
          <SearchQueryBuilder
            {...defaultProps}
            searchSource="ourlogs"
            initialQuery="browser.name:firefox"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );

        expect(trackAnalyticsSpy).toHaveBeenCalledWith(
          'search.multi_value_selected',
          expect.objectContaining({
            search_source: 'ourlogs',
            filter_key: 'browser.name',
            selected: true,
            selected_count: 2,
          })
        );
      });

      it('tracks an analytics event when deselecting a value via its checkbox', async () => {
        const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
        render(
          <SearchQueryBuilder
            {...defaultProps}
            searchSource="ourlogs"
            initialQuery="browser.name:[firefox,Chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );

        expect(trackAnalyticsSpy).toHaveBeenCalledWith(
          'search.multi_value_selected',
          expect.objectContaining({
            search_source: 'ourlogs',
            filter_key: 'browser.name',
            selected: false,
            selected_count: 1,
          })
        );
      });

      it('tracks a manual value submission as valid when it is accepted', async () => {
        const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
        render(
          <SearchQueryBuilder
            {...defaultProps}
            searchSource="ourlogs"
            initialQuery="timesSeen:>100"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: timesSeen'})
        );
        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('7{Enter}');

        const calls = trackAnalyticsSpy.mock.calls.filter(
          ([event]) => event === 'search.value_manual_submitted'
        );

        expect(calls).toEqual([
          [
            'search.value_manual_submitted',
            expect.objectContaining({filter_value: '7', invalid: false}),
          ],
        ]);
      });

      it('tracks a manual value submission as invalid when it is rejected', async () => {
        const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
        render(
          <SearchQueryBuilder
            {...defaultProps}
            searchSource="ourlogs"
            initialQuery="timesSeen:>100"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: timesSeen'})
        );
        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        const calls = trackAnalyticsSpy.mock.calls.filter(
          ([event]) => event === 'search.value_manual_submitted'
        );

        expect(calls).toEqual([
          [
            'search.value_manual_submitted',
            expect.objectContaining({filter_value: 'a', invalid: true}),
          ],
        ]);
      });

      it('sorts value suggestions by fuzzy match relevance', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        // "e" matches Chrome, Firefox, and Edge, but Edge should rank
        // highest as a prefix match
        await userEvent.keyboard('e');

        const options = within(screen.getByRole('listbox'))
          .getAllByRole('option')
          .map(option => option.textContent);
        expect(options.indexOf('Edge')).toBeLessThan(options.indexOf('Chrome'));
        expect(options.indexOf('Edge')).toBeLessThan(options.indexOf('Firefox'));
      });

      it('highlights typed substrings in value suggestions', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(input);
        await userEvent.keyboard('fir');

        const firefoxOption = await screen.findByRole('option', {name: 'Firefox'});
        expect(
          within(firefoxOption).getByTestId('sqb-highlighted-match')
        ).toHaveTextContent('Fir');
      });

      it('highlights multi-select value suggestions using the value at the cursor', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[Firefox,Chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.type(input, 'sa');

        const safariOption = await screen.findByRole('option', {name: 'Safari'});
        expect(
          within(safariOption).getByTestId('sqb-highlighted-match')
        ).toHaveTextContent('Sa');
      });

      it('recomputes the initial ordering when reopened with new suggestion values', async () => {
        const {rerender} = render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:Firefox" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(
          within(await screen.findByRole('listbox'))
            .getAllByRole('option')
            .map(option => option.textContent)
        ).toEqual(['Firefox', 'Chrome', 'Safari', 'Edge']);

        await userEvent.click(document.body);

        const updatedFilterKeys: ComponentProps<typeof SearchQueryBuilder>['filterKeys'] =
          {
            ...defaultProps.filterKeys,
            [FieldKey.BROWSER_NAME]: {
              ...defaultProps.filterKeys[FieldKey.BROWSER_NAME]!,
              values: ['Safari', 'Opera', 'Firefox', 'Chrome'],
            },
          };

        rerender(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:Firefox"
            filterKeys={updatedFilterKeys}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        expect(
          within(await screen.findByRole('listbox'))
            .getAllByRole('option')
            .map(option => option.textContent)
        ).toEqual(['Firefox', 'Safari', 'Opera', 'Chrome']);
      });

      it('does not reorder items when deselecting a value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[Chrome,Firefox]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const listbox = await screen.findByRole('listbox');
        const initialOptions = within(listbox)
          .getAllByRole('option')
          .map(option => option.textContent);

        // Deselect Chrome via checkbox
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Toggle Chrome'})
        );

        // Wait for the value to be committed
        expect(
          await screen.findByRole('row', {name: 'browser.name:Firefox'})
        ).toBeInTheDocument();

        // Options should remain in the same order
        const optionsAfterToggle = within(screen.getByRole('listbox'))
          .getAllByRole('option')
          .map(option => option.textContent);
        expect(optionsAfterToggle).toEqual(initialOptions);
      });

      it.each([
        ['spaces', 'a b', '"a b"'],
        ['quotes', 'a"b', '"a\\"b"'],
        ['parens', 'foo()', '"foo()"'],
        ['commas', '"a,b"', '"a,b"'],
      ])('typed tag values escape %s', async (_, value, expected) => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="browser.name:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard(`${value}{enter}`);

        // Value should be surrounded by quotes and escaped
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            `browser.name:${expected}`,
            expect.anything()
          );
        });
      });

      it.each([
        ['spaces', 'a b', '"a b"'],
        ['quotes', 'a"b', '"a\\"b"'],
        ['parens', 'foo()', '"foo()"'],
        ['commas', 'a,b', '"a,b"'],
      ])('selected tag value suggestions escape %s', async (_, value, expected) => {
        const mockOnChange = jest.fn();
        const mockGetTagValues = jest.fn().mockResolvedValue([value]);
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="custom_tag_name:"
            getTagValues={mockGetTagValues}
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: custom_tag_name'})
        );
        await userEvent.click(await screen.findByRole('option', {name: value}));

        // Value should be surrounded by quotes and escaped
        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            `custom_tag_name:${expected}`,
            expect.anything()
          );
        });

        // Open menu again and check to see if value is correct
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: custom_tag_name'})
        );

        // The value renders as a chip and the input is empty
        expect(
          screen.getByRole('button', {name: `Edit value: ${value}`})
        ).toBeInTheDocument();
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue('');

        // The original value should be selected in the dropdown
        expect(
          within(await screen.findByRole('option', {name: value})).getByRole('checkbox')
        ).toBeChecked();
      });

      it('can edit a value by clicking its chip', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Clicking the "c" chip removes it and lifts its value into the input
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        await waitFor(() => {
          expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
            'c'
          );
        });

        // Selecting the "Chrome" option adds it back in the edited value's place
        await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,Chrome,3]'})
        ).toBeInTheDocument();
      });

      it('splits a value at the cursor when a comma is typed mid-value', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:abcd" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift the chip into the input and move the cursor to the middle
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: abcd'}));
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await waitFor(() => {
          expect(input).toHaveValue('abcd');
        });

        // Typing a comma after "ab" splits it off as a chip, leaving "cd" in the
        // input rather than re-committing the whole value unchanged
        await userEvent.type(input, '{ArrowLeft}{ArrowLeft},');
        expect(
          await screen.findByRole('button', {name: 'Edit value: ab'})
        ).toBeInTheDocument();
        expect(input).toHaveValue('cd');
      });

      it('leaves the caret at the split boundary after a mid-value comma', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.type(input, 'abc{ArrowLeft}{ArrowLeft},');

        // "a" splits off; the caret sits at the start of the remaining "bc"
        expect(input).toHaveValue('bc');
        if (!(input instanceof HTMLInputElement)) {
          throw new Error('expected an input element');
        }
        await waitFor(() => {
          expect(input.selectionStart).toBe(0);
        });
      });

      it('does not reset the caret on later input after pasting only commas', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        // Pasting only commas commits nothing and leaves the input empty, so the
        // caret adjustment must not carry over to the next keystroke.
        await userEvent.paste(',,,');
        await userEvent.type(input, 'x');

        expect(input).toHaveValue('x');
        if (!(input instanceof HTMLInputElement)) {
          throw new Error('expected an input element');
        }
        expect(input.selectionStart).toBe(1);
      });

      it('keeps a split value adjacent when editing a middle chip', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Edit the middle chip and split a new value off it
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await waitFor(() => {
          expect(input).toHaveValue('c');
        });

        // Typing ",z" keeps "z" next to "c" instead of shoving it to the end
        await userEvent.type(input, ',z');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,c,z,3]'})
        ).toBeInTheDocument();
      });

      it('keeps pasted values adjacent when editing a middle chip', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await waitFor(() => {
          expect(input).toHaveValue('c');
        });

        // Replace the lifted "c" with a pasted multi-value string; the completed
        // values land in place and the trailing partial stays adjacent
        await userEvent.clear(input);
        await userEvent.paste('p,q,r');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,p,q,r,3]'})
        ).toBeInTheDocument();
      });

      it('keeps the trailing partial adjacent when a middle-chip paste repeats a value', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        const input = screen.getByRole('combobox', {name: 'Edit filter value'});
        await waitFor(() => {
          expect(input).toHaveValue('c');
        });

        // "p" repeated in the paste collapses to one chip; "q" must still land
        // right after it rather than at the end of the row
        await userEvent.clear(input);
        await userEvent.paste('p,p,q');
        await userEvent.keyboard('{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,p,q,3]'})
        ).toBeInTheDocument();
      });

      it('keeps a typed chip edit in its original position', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift the "c" chip, replace it with a typed value, and commit
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        await waitFor(() => {
          expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
            'c'
          );
        });
        await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));
        await userEvent.keyboard('z{Enter}');

        // The typed value stays where "c" was rather than moving to the end
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,z,3]'})
        ).toBeInTheDocument();
      });

      it('merges into the matching chip when a chip edit selects another value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[Firefox,Safari]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift "Safari" into the input, then clear it to surface all options
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: Safari'}));
        await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));

        // Selecting "Firefox" (already a chip) merges the edit into it rather than
        // toggling it off — both values must not disappear
        await userEvent.click(await screen.findByRole('option', {name: 'Firefox'}));
        expect(
          await screen.findByRole('row', {name: 'browser.name:Firefox'})
        ).toBeInTheDocument();
      });

      it('restores a lifted value when canceling a chip edit with Escape', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift "c" into the input, then cancel with Escape
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        await waitFor(() => {
          expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
            'c'
          );
        });
        await userEvent.keyboard('{Escape}');

        // The value is preserved in place, not dropped or reordered
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,c,3]'})
        ).toBeInTheDocument();
      });

      it('preserves an escaped value when canceling its edit', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery='browser.name:"foo bar"' />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift the value containing a space, then cancel by clicking away
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: foo bar'}));
        await userEvent.click(document.body);

        // Value stays correctly quoted rather than being re-added unescaped
        expect(
          await screen.findByRole('row', {name: 'browser.name:"foo bar"'})
        ).toBeInTheDocument();
      });

      it('does not remove other chips when backspacing during an edit', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:[1,c,3]" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Lift "c", clear the input, then Backspace on the now-empty input
        await userEvent.click(screen.getByRole('button', {name: 'Edit value: c'}));
        await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));
        await userEvent.keyboard('{Backspace}');
        await userEvent.keyboard('{Escape}');

        // No unrelated chip is removed and the edited value is preserved
        expect(
          await screen.findByRole('row', {name: 'browser.name:[1,c,3]'})
        ).toBeInTheDocument();
      });

      it('can enter a custom value', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:" />);

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        await userEvent.keyboard('foo,bar{enter}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:[foo,bar]'})
        ).toBeInTheDocument();
      });

      it('removes the last value chip when pressing backspace in an empty input', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:[firefox,chrome]"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );

        // Input is empty, so backspace removes the last value chip
        await userEvent.keyboard('{Backspace}');
        expect(
          await screen.findByRole('row', {name: 'browser.name:firefox'})
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('button', {name: 'Edit value: chrome'})
        ).not.toBeInTheDocument();
        expect(
          screen.getByRole('button', {name: 'Edit value: firefox'})
        ).toBeInTheDocument();
      });

      it('displays comparison operator values with allowAllOperators: true', async () => {
        const filterKeys = {
          [FieldKey.RELEASE_VERSION]: {
            key: FieldKey.RELEASE_VERSION,
            name: '',
            allowAllOperators: true,
          },
        };
        render(
          <SearchQueryBuilder
            {...defaultProps}
            filterKeys={filterKeys}
            filterKeySections={[]}
            initialQuery="release.version:1.0"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: release.version'})
        );

        // Normally text filters only have 'is' and 'is not' as options
        expect(await screen.findByRole('option', {name: '>'})).toBeInTheDocument();
        await userEvent.click(screen.getByRole('option', {name: '>'}));

        expect(
          await screen.findByRole('row', {name: 'release.version:>1.0'})
        ).toBeInTheDocument();
      });

      it('string filters have the correct operator options', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        );

        const isOption = await screen.findByRole('option', {name: 'is'});
        expect(isOption).toBeInTheDocument();
        const isNotOption = screen.getByRole('option', {name: 'is not'});
        expect(isNotOption).toBeInTheDocument();

        const containsOption = screen.getByRole('option', {name: 'contains'});
        expect(containsOption).toBeInTheDocument();
        const doesNotContainOption = screen.getByRole('option', {
          name: 'does not contain',
        });
        expect(doesNotContainOption).toBeInTheDocument();

        const startsWithOption = screen.getByRole('option', {name: 'starts with'});
        expect(startsWithOption).toBeInTheDocument();
        const doesNotStartWithOption = screen.getByRole('option', {
          name: 'does not start with',
        });
        expect(doesNotStartWithOption).toBeInTheDocument();

        const endsWithOption = screen.getByRole('option', {name: 'ends with'});
        expect(endsWithOption).toBeInTheDocument();
        const doesNotEndWithOption = screen.getByRole('option', {
          name: 'does not end with',
        });
        expect(doesNotEndWithOption).toBeInTheDocument();
      });

      it('default-string filters have wildcard operator options', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="custom_tag_name:hello" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: custom_tag_name'})
        );

        expect(await screen.findByRole('option', {name: 'contains'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'starts with'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'ends with'})).toBeInTheDocument();
      });

      it('replaces the value for fields that do not allow multiple values', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="release.version:1.0.0" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: release.version'})
        );

        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue('');
        expect(
          screen.queryByRole('checkbox', {name: 'Toggle 1.0.0'})
        ).not.toBeInTheDocument();

        await userEvent.click(await screen.findByRole('option', {name: '2.0.0'}));

        expect(
          await screen.findByRole('row', {name: 'release.version:2.0.0'})
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('row', {name: 'release.version:[1.0.0,2.0.0]'})
        ).not.toBeInTheDocument();
      });

      it('keeps comma-separated input as one value for fields that do not allow multiple values', async () => {
        render(
          <SearchQueryBuilder {...defaultProps} initialQuery="release.version:1.0.0" />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: release.version'})
        );

        await userEvent.keyboard('1.0.0,2.0.0{enter}');

        expect(
          await screen.findByRole('row', {name: 'release.version:"1.0.0,2.0.0"'})
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('row', {name: 'release.version:[1.0.0,2.0.0]'})
        ).not.toBeInTheDocument();
      });
    });

    describe('numeric', () => {
      it('new numeric filters start with a value', async () => {
        render(<SearchQueryBuilder {...defaultProps} />);
        await userEvent.click(getLastInput());
        await userEvent.keyboard('time{ArrowDown}{Enter}');

        // Should start with the > operator and a value of 100
        expect(
          await screen.findByRole('row', {name: 'timesSeen:>100'})
        ).toBeInTheDocument();
      });

      it('pre-fills input with current value when editing', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="timesSeen:>42" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: timesSeen'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        expect(input).toHaveValue('42');
      });

      it('keeps previous value when confirming empty value', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="timesSeen:>5"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: timesSeen'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );
        await userEvent.keyboard('{enter}');

        // Should have the same value
        expect(
          await screen.findByRole('row', {name: 'timesSeen:>5'})
        ).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });

      it('does not allow invalid values', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="timesSeen:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: timesSeen'})
        );
        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a numeric value
        expect(screen.getByRole('row', {name: 'timesSeen:>100'})).toBeInTheDocument();

        await userEvent.clear(combobox);
        await userEvent.keyboard('7k{Enter}');

        // Should accept "7k" as a valid value
        expect(
          await screen.findByRole('row', {name: 'timesSeen:>7k'})
        ).toBeInTheDocument();
      });

      it('can change the operator', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="timesSeen:>100k" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: timesSeen'})
        );
        await userEvent.click(screen.getByRole('option', {name: '<='}));

        expect(
          await screen.findByRole('row', {name: 'timesSeen:<=100k'})
        ).toBeInTheDocument();
      });
    });

    describe('duration', () => {
      const durationFilterKeys: TagCollection = {
        duration: {key: 'duration', name: 'Duration'},
      };

      const fieldDefinitionGetter: FieldDefinitionGetter = () => ({
        valueType: FieldValueType.DURATION,
        kind: FieldKind.FIELD,
      });

      const durationProps: SearchQueryBuilderProps = {
        ...defaultProps,
        filterKeys: durationFilterKeys,
        filterKeySections: [],
        fieldDefinitionGetter,
      };

      it('new duration filters start with greater than operator and default value', async () => {
        render(<SearchQueryBuilder {...durationProps} />);
        await userEvent.click(getLastInput());
        await userEvent.click(screen.getByRole('option', {name: 'duration'}));

        // Should start with the > operator and a value of 10ms
        expect(
          await screen.findByRole('row', {name: 'duration:>10ms'})
        ).toBeInTheDocument();
      });

      it('pre-fills input with current value when editing', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>50ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: duration'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        expect(input).toHaveValue('50ms');
      });

      it('duration filters have the correct operator options', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>100ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: duration'})
        );

        expect(await screen.findByRole('option', {name: 'is'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'is not'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>='})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<='})).toBeInTheDocument();
      });

      it('duration filters have the correct value suggestions', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>100ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: duration'})
        );

        // When input is pre-filled with value, it shows as a suggestion
        expect(await screen.findByRole('option', {name: '100ms'})).toBeInTheDocument();

        // Entering a number will show unit suggestions for that value
        const combobox = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('7');
        expect(await screen.findByRole('option', {name: '7ms'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7s'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7m'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7h'})).toBeInTheDocument();
      });

      it('duration filters can change operator', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>100ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: duration'})
        );

        await userEvent.click(await screen.findByRole('option', {name: '<='}));

        expect(
          await screen.findByRole('row', {name: 'duration:<=100ms'})
        ).toBeInTheDocument();
      });

      it('duration filters do not allow invalid values', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>100ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: duration'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a numeric value
        expect(screen.getByRole('row', {name: 'duration:>100ms'})).toBeInTheDocument();

        await userEvent.clear(combobox);
        await userEvent.keyboard('7m{Enter}');

        // Should accept "7m" as a valid value
        expect(
          await screen.findByRole('row', {name: 'duration:>7m'})
        ).toBeInTheDocument();
      });

      it('duration filters will add a default unit to entered numbers', async () => {
        render(<SearchQueryBuilder {...durationProps} initialQuery="duration:>100ms" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: duration'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('7{Enter}');

        // Should accept "7" and add "ms" as the default unit
        expect(
          await screen.findByRole('row', {name: 'duration:>7ms'})
        ).toBeInTheDocument();
      });

      it('keeps previous value when confirming empty value', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...durationProps}
            onChange={mockOnChange}
            initialQuery="duration:>100ms"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: duration'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );
        await userEvent.keyboard('{enter}');

        // Should have the same value
        expect(
          await screen.findByRole('row', {name: 'duration:>100ms'})
        ).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });
    });

    describe('size', () => {
      const sizeFilterKeys: TagCollection = {size: {key: 'size', name: 'Size'}};

      const fieldDefinitionGetter: FieldDefinitionGetter = () => ({
        valueType: FieldValueType.SIZE,
        kind: FieldKind.FIELD,
      });

      const sizeProps: SearchQueryBuilderProps = {
        ...defaultProps,
        filterKeys: sizeFilterKeys,
        filterKeySections: [],
        fieldDefinitionGetter,
      };

      it('new size filters start with greater than operator and default value', async () => {
        render(<SearchQueryBuilder {...sizeProps} />);
        await userEvent.click(getLastInput());
        await userEvent.click(screen.getByRole('option', {name: 'size'}));

        // Should start with the > operator and a value of 10bytes
        expect(
          await screen.findByRole('row', {name: 'size:>10bytes'})
        ).toBeInTheDocument();
      });

      it('pre-fills input with current value when editing', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>50kib" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: size'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        expect(input).toHaveValue('50kib');
      });

      it('size filters have the correct operator options', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>100bytes" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: size'})
        );

        expect(await screen.findByRole('option', {name: 'is'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'is not'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>='})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<='})).toBeInTheDocument();
      });

      it('size filters have the correct value suggestions', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>100bytes" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: size'})
        );

        // Default suggestions - based on numeric portion of current value (100)
        expect(await screen.findByRole('option', {name: '100bytes'})).toBeInTheDocument();

        // Entering a number will show unit suggestions for that value
        const combobox = screen.getByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('7');
        expect(await screen.findByRole('option', {name: '7bytes'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7kib'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7mib'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7gib'})).toBeInTheDocument();
      });

      it('size filters can change operator', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>10bytes" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: size'})
        );

        await userEvent.click(await screen.findByRole('option', {name: '<='}));

        expect(
          await screen.findByRole('row', {name: 'size:<=10bytes'})
        ).toBeInTheDocument();
      });

      it('size filters do not allow invalid values', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>10bytes" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: size'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a numeric value
        expect(screen.getByRole('row', {name: 'size:>10bytes'})).toBeInTheDocument();

        await userEvent.clear(combobox);
        await userEvent.keyboard('7kib{Enter}');

        // Should accept "7kib" as a valid value
        expect(await screen.findByRole('row', {name: 'size:>7kib'})).toBeInTheDocument();
      });

      it('size filters will add a default unit to entered numbers', async () => {
        render(<SearchQueryBuilder {...sizeProps} initialQuery="size:>10bytes" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: size'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('7{Enter}');

        // Should accept "7" and add "bytes" as the default unit
        expect(
          await screen.findByRole('row', {name: 'size:>7bytes'})
        ).toBeInTheDocument();
      });

      it('keeps previous value when confirming empty value', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...sizeProps}
            onChange={mockOnChange}
            initialQuery="size:>10bytes"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: size'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );
        await userEvent.keyboard('{enter}');

        // Should have the same value
        expect(
          await screen.findByRole('row', {name: 'size:>10bytes'})
        ).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });
    });

    describe('percentage', () => {
      const percentageFilterKeys: TagCollection = {rate: {key: 'rate', name: 'rate'}};

      const fieldDefinitionGetter: FieldDefinitionGetter = () => ({
        valueType: FieldValueType.PERCENTAGE,
        kind: FieldKind.FIELD,
      });

      const percentageProps: SearchQueryBuilderProps = {
        ...defaultProps,
        filterKeys: percentageFilterKeys,
        filterKeySections: [],
        fieldDefinitionGetter,
      };

      it('new percentage filters start with greater than operator and default value', async () => {
        render(<SearchQueryBuilder {...percentageProps} />);
        await userEvent.click(getLastInput());
        await userEvent.click(screen.getByRole('option', {name: 'rate'}));

        // Should start with the > operator and a value of 50%
        expect(await screen.findByRole('row', {name: 'rate:>0.5'})).toBeInTheDocument();
      });

      it('pre-fills input with current value when editing', async () => {
        render(<SearchQueryBuilder {...percentageProps} initialQuery="rate:>0.25" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: rate'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        expect(input).toHaveValue('0.25');
      });

      it('percentage filters have the correct operator options', async () => {
        render(<SearchQueryBuilder {...percentageProps} initialQuery="rate:>0.5" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: rate'})
        );

        expect(await screen.findByRole('option', {name: 'is'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'is not'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>='})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<='})).toBeInTheDocument();
      });

      it('percentage filters can change operator', async () => {
        render(<SearchQueryBuilder {...percentageProps} initialQuery="rate:>0.5" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: rate'})
        );

        await userEvent.click(await screen.findByRole('option', {name: '<='}));

        expect(await screen.findByRole('row', {name: 'rate:<=0.5'})).toBeInTheDocument();
      });

      it('percentage filters do not allow invalid values', async () => {
        render(<SearchQueryBuilder {...percentageProps} initialQuery="rate:>0.5" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: rate'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a numeric value
        expect(screen.getByRole('row', {name: 'rate:>0.5'})).toBeInTheDocument();

        await userEvent.clear(combobox);
        await userEvent.keyboard('0.2{Enter}');

        // Should accept "0.2" as a valid value
        expect(await screen.findByRole('row', {name: 'rate:>0.2'})).toBeInTheDocument();
      });

      it('percentage filters will convert values with % to ratio', async () => {
        render(<SearchQueryBuilder {...percentageProps} initialQuery="rate:>0.5" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: rate'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('70%{Enter}');

        // 70% should be accepted and converted to 0.7
        expect(await screen.findByRole('row', {name: 'rate:>0.7'})).toBeInTheDocument();
      });

      it('keeps previous value when confirming empty value', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...percentageProps}
            onChange={mockOnChange}
            initialQuery="rate:>0.5"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: rate'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );
        await userEvent.keyboard('{enter}');

        // Should have the same value
        expect(await screen.findByRole('row', {name: 'rate:>0.5'})).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });
    });

    describe('currency', () => {
      const currencyFilterKeys: TagCollection = {cost: {key: 'cost', name: 'cost'}};

      const fieldDefinitionGetter: FieldDefinitionGetter = () => ({
        valueType: FieldValueType.CURRENCY,
        kind: FieldKind.FIELD,
      });

      const currencyProps: SearchQueryBuilderProps = {
        ...defaultProps,
        filterKeys: currencyFilterKeys,
        filterKeySections: [],
        fieldDefinitionGetter,
      };

      it('new currency filters start with greater than operator and default value', async () => {
        render(<SearchQueryBuilder {...currencyProps} />);
        await userEvent.click(getLastInput());
        await userEvent.click(screen.getByRole('option', {name: 'cost'}));

        // Should start with the > operator and a value of 10
        expect(await screen.findByRole('row', {name: 'cost:>10'})).toBeInTheDocument();
      });

      it('pre-fills input with current value when editing', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>42" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );

        const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
        expect(input).toHaveValue('42');
      });

      it('currency filters have the correct operator options', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: cost'})
        );

        expect(await screen.findByRole('option', {name: 'is'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: 'is not'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '>='})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '<='})).toBeInTheDocument();
      });

      it('currency filters can change operator', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: cost'})
        );

        await userEvent.click(await screen.findByRole('option', {name: '<='}));

        expect(await screen.findByRole('row', {name: 'cost:<=100'})).toBeInTheDocument();
      });

      it('currency filters do not allow invalid values', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );

        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a numeric value
        expect(screen.getByRole('row', {name: 'cost:>100'})).toBeInTheDocument();

        await userEvent.clear(combobox);
        await userEvent.keyboard('7k{Enter}');

        expect(await screen.findByRole('row', {name: 'cost:>7k'})).toBeInTheDocument();
      });

      it('currency filter values render with a $ prefix', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);

        expect(await screen.findByText('$100')).toBeInTheDocument();
      });

      it('currency value combobox uses $0.00 placeholder when empty', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );
        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);

        expect(combobox).toHaveAttribute('placeholder', '$0.00');
      });

      it('currency value suggestions use currency defaults and include k/m/b shorthand', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>100" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );
        const combobox = await screen.findByRole('combobox', {name: 'Edit filter value'});
        await userEvent.clear(combobox);

        await waitFor(() => {
          expect(screen.getByRole('option', {name: '$10'})).toBeInTheDocument();
        });
        expect(screen.getByRole('option', {name: '$50'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$100'})).toBeInTheDocument();

        await userEvent.keyboard('7');

        expect(await screen.findByRole('option', {name: '$7k'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$7m'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$7b'})).toBeInTheDocument();
      });

      it('currency value suggestions keep showing defaults for a default value', async () => {
        render(<SearchQueryBuilder {...currencyProps} initialQuery="cost:>10" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );

        expect(await screen.findByRole('option', {name: '$10'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$50'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$100'})).toBeInTheDocument();
        expect(screen.getAllByRole('option').map(option => option.textContent)).toEqual([
          '$10',
          '$50',
          '$100',
        ]);
        expect(screen.queryByRole('option', {name: '$10k'})).not.toBeInTheDocument();
      });

      it('currency value suggestions work when the key only has a field definition', async () => {
        render(
          <SearchQueryBuilder
            {...currencyProps}
            filterKeys={{}}
            initialQuery="cost:>100"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: cost'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );

        expect(await screen.findByRole('option', {name: '$10'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$50'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '$100'})).toBeInTheDocument();
      });
    });

    describe('date', () => {
      // Transpile the lazy-loaded datepicker up front so tests don't flake
      beforeAll(async () => {
        await import('sentry/components/calendar/datePicker');
      });

      it('new date filters start with a value', async () => {
        render(<SearchQueryBuilder {...defaultProps} />);
        await userEvent.click(getLastInput());
        await userEvent.keyboard('age{ArrowDown}{Enter}');

        // Should start with a relative date value
        expect(await screen.findByRole('row', {name: 'age:-24h'})).toBeInTheDocument();
      });

      it('does not allow invalid values', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.keyboard('a{Enter}');

        // Should have the same value because "a" is not a date value
        expect(screen.getByRole('row', {name: 'age:-24h'})).toBeInTheDocument();
      });

      it('keeps previous value when confirming empty value', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="age:-24h"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.clear(
          await screen.findByRole('combobox', {name: 'Edit filter value'})
        );
        await userEvent.keyboard('{enter}');

        // Should have the same value
        expect(await screen.findByRole('row', {name: 'age:-24h'})).toBeInTheDocument();
        expect(mockOnChange).not.toHaveBeenCalled();
      });

      it('shows default date suggestions', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.click(await screen.findByRole('option', {name: '1 hour ago'}));
        expect(screen.getByRole('row', {name: 'age:-1h'})).toBeInTheDocument();
      });

      it('shows date suggestions when typing', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );

        // Typing "7" should show suggestions for 7 minutes, hours, days, and weeks
        await userEvent.keyboard('7');
        await screen.findByRole('option', {name: '7 minutes ago'});
        expect(screen.getByRole('option', {name: '7 hours ago'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7 days ago'})).toBeInTheDocument();
        expect(screen.getByRole('option', {name: '7 weeks ago'})).toBeInTheDocument();

        await userEvent.click(screen.getByRole('option', {name: '7 weeks ago'}));
        expect(screen.getByRole('row', {name: 'age:-7w'})).toBeInTheDocument();
      });

      it('can search before a relative date', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: age'})
        );
        await userEvent.click(await screen.findByRole('option', {name: 'is before'}));

        // Should flip from "-" to "+"
        expect(await screen.findByRole('row', {name: 'age:+24h'})).toBeInTheDocument();
      });

      it('can type relative date shorthand (7d)', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );

        await userEvent.keyboard('7d{Enter}');

        expect(await screen.findByRole('row', {name: 'age:-7d'})).toBeInTheDocument();
      });

      it('switches to an absolute date when choosing operator with equality', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:-24h" />);
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit operator for filter: age'})
        );
        await userEvent.click(
          await screen.findByRole('option', {name: 'is on or after'})
        );

        // Changes operator and fills in the current date (ISO format)
        expect(
          await screen.findByRole('row', {name: 'age:>=2017-10-17T02:41:20.000Z'})
        ).toBeInTheDocument();
      });

      it('can switch from after an absolute date to a relative one', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="foo age:>=2017-10-17"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        // Go back to relative date suggestions
        await userEvent.click(await screen.findByRole('button', {name: 'Back'}));
        await userEvent.click(await screen.findByRole('option', {name: '1 hour ago'}));

        // Because relative dates only work with ":", should change the operator to "is after"
        expect(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: age'})
          ).getByText('is after')
        ).toBeInTheDocument();

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith('foo age:-1h', expect.anything());
        });
      });

      it('can switch from before an absolute date to a relative one', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="foo age:<=2017-10-17"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        // Go back to relative date suggestions
        await userEvent.click(await screen.findByRole('button', {name: 'Back'}));
        await userEvent.click(await screen.findByRole('option', {name: '1 hour ago'}));

        // Because relative dates only work with ":", should change the operator to "is before"
        expect(
          within(
            screen.getByRole('button', {name: 'Edit operator for filter: age'})
          ).getByText('is before')
        ).toBeInTheDocument();

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith('foo age:+1h', expect.anything());
        });
      });

      it('can set an absolute date', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="age:-24h"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.click(await screen.findByRole('option', {name: 'Absolute date'}));
        const dateInput = await screen.findByTestId('date-picker');
        await userEvent.type(dateInput, '2017-10-17');
        await userEvent.click(screen.getByRole('button', {name: 'Save'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith('age:>2017-10-17', expect.anything());
        });
      });

      it('can set an absolute date with time (UTC)', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="age:>2017-10-17"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Include time'})
        );

        await userEvent.click(await screen.findByRole('button', {name: 'Save'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'age:>2017-10-17T00:00:00Z',
            expect.anything()
          );
        });
      });

      it('can set an absolute date with time (local)', async () => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery="age:>2017-10-17"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: age'})
        );
        await userEvent.click(
          await screen.findByRole('checkbox', {name: 'Include time'})
        );
        await userEvent.click(await screen.findByRole('checkbox', {name: 'UTC'}));

        await userEvent.click(await screen.findByRole('button', {name: 'Save'}));

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(
            'age:>2017-10-17T00:00:00+00:00',
            expect.anything()
          );
        });
      });

      it('displays absolute date value correctly (just date)', async () => {
        render(<SearchQueryBuilder {...defaultProps} initialQuery="age:>=2017-10-17" />);

        expect(await screen.findByText('is on or after')).toBeInTheDocument();
        expect(screen.getByText('Oct 17')).toBeInTheDocument();
      });

      it('displays absolute date value correctly (with local time)', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="age:>=2017-10-17T14:00:00-00:00"
          />
        );

        expect(await screen.findByText('is on or after')).toBeInTheDocument();
        expect(screen.getByText('Oct 17, 2:00 PM')).toBeInTheDocument();
      });

      it('displays absolute date value correctly (with UTC time)', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="age:>=2017-10-17T14:00:00Z"
          />
        );

        expect(await screen.findByText('is on or after')).toBeInTheDocument();
        expect(screen.getByText('Oct 17, 2:00 PM UTC')).toBeInTheDocument();
      });
    });

    describe('device', () => {
      it('displays the readable name', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            getTagValues={() => Promise.resolve(['iPhone14,5', 'iPhone15,4'])}
            initialQuery="device:"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: device'})
        );
        await screen.findByRole('option', {name: 'iPhone14,5'});

        expect(await screen.findByText('iPhone 13')).toBeInTheDocument();
        await userEvent.click(screen.getByRole('option', {name: 'iPhone14,5'}));

        expect(
          screen.getByRole('row', {name: 'device:"iPhone14,5"'})
        ).toBeInTheDocument();
      });
    });

    describe('aggregate filters', () => {
      const aggregateFilterKeys: TagCollection = {
        count: {key: 'count', name: 'count', kind: FieldKind.FUNCTION},
        count_if: {key: 'count_if', name: 'count_if', kind: FieldKind.FUNCTION},
        p95: {key: 'p95', name: 'p95', kind: FieldKind.FUNCTION},
        'transaction.duration': {
          key: 'transaction.duration',
          name: 'transaction.duration',
          kind: FieldKind.FIELD,
        },
        timesSeen: {key: 'timesSeen', name: 'timesSeen', kind: FieldKind.FIELD},
        lastSeen: {key: 'lastSeen', name: 'lastSeen', kind: FieldKind.FIELD},
      };

      const aggregateGetFieldDefinition: FieldDefinitionGetter = key => {
        switch (key) {
          case 'count':
            return {
              desc: 'count() description',
              kind: FieldKind.FUNCTION,
              valueType: FieldValueType.INTEGER,
              parameters: [],
            };
          case 'count_if':
            return {
              desc: 'count_if() description',
              kind: FieldKind.FUNCTION,
              valueType: FieldValueType.INTEGER,
              parameters: [
                {
                  name: 'column',
                  kind: 'column' as const,
                  columnTypes: [
                    FieldValueType.STRING,
                    FieldValueType.NUMBER,
                    FieldValueType.DURATION,
                  ],
                  defaultValue: 'transaction.duration',
                  required: true,
                },
                {
                  name: 'operator',
                  kind: 'value' as const,
                  options: [{value: 'less'}, {value: 'greater'}],
                  dataType: FieldValueType.STRING,
                  defaultValue: 'greater',
                  required: true,
                },
                {
                  name: 'value',
                  kind: 'value' as const,
                  dataType: FieldValueType.STRING,
                  defaultValue: '300ms',
                  required: false,
                },
              ],
            };
          case 'p95':
            return {
              desc: 'Returns results with the 95th percentile of the selected column.',
              kind: FieldKind.FUNCTION,
              defaultValue: '300ms',
              valueType: null,
              parameterDependentValueType: parameters => {
                const column = parameters[0];
                const fieldDef = column ? getFieldDefinition(column) : null;
                return fieldDef?.valueType ?? FieldValueType.NUMBER;
              },
              parameters: [
                {
                  name: 'column',
                  kind: 'column' as const,
                  columnTypes: [
                    FieldValueType.DURATION,
                    FieldValueType.NUMBER,
                    FieldValueType.INTEGER,
                    FieldValueType.PERCENTAGE,
                  ],
                  defaultValue: 'transaction.duration',
                  required: true,
                },
              ],
            };
          default:
            return getFieldDefinition(key);
        }
      };

      const aggregateDefaultProps: SearchQueryBuilderProps = {
        ...defaultProps,
        filterKeys: aggregateFilterKeys,
        fieldDefinitionGetter: aggregateGetFieldDefinition,
        filterKeySections: [],
      };

      it('can add an aggregate filter with default values', async () => {
        render(<SearchQueryBuilder {...aggregateDefaultProps} />);
        await userEvent.click(getLastInput());
        await userEvent.click(screen.getByRole('option', {name: 'count_if(...)'}));

        expect(
          await screen.findByRole('row', {
            name: 'count_if(transaction.duration,greater,300ms):>100',
          })
        ).toBeInTheDocument();
      });

      it('can modify parameter with predefined options', async () => {
        render(
          <SearchQueryBuilder
            {...aggregateDefaultProps}
            initialQuery="count_if(transaction.duration,):>100"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
        );
        const input = await screen.findByRole('combobox', {
          name: 'Edit function parameters',
        });
        expect(input).toHaveFocus();
        expect(input).toHaveAttribute('placeholder', 'transaction.duration,');
        expect(input).toHaveValue('');

        await userEvent.click(
          await screen.findByRole('option', {name: 'transaction.duration'})
        );
        await waitFor(() => {
          expect(input).toHaveValue('transaction.duration');
        });

        await userEvent.keyboard(',');

        await userEvent.click(await screen.findByRole('option', {name: 'less'}));
        await waitFor(() => {
          expect(input).toHaveValue('transaction.duration,less');
        });
        // Cursor should be at end of `less`
        expect((input as HTMLInputElement).selectionStart).toBe(25);

        expect(
          await screen.findByRole('row', {
            name: 'count_if(transaction.duration,less):>100',
          })
        ).toBeInTheDocument();
      });

      it('can modify parameter with column options', async () => {
        render(
          <SearchQueryBuilder {...aggregateDefaultProps} initialQuery="count_if():>100" />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
        );
        const input = await screen.findByRole('combobox', {
          name: 'Edit function parameters',
        });
        expect(input).toHaveFocus();
        expect(input).toHaveValue('');

        await userEvent.click(await screen.findByRole('option', {name: 'timesSeen'}));
        await waitFor(() => {
          expect(input).toHaveValue('timesSeen');
        });
        // Cursor should be at end of `timesSeen`
        expect((input as HTMLInputElement).selectionStart).toBe(9);

        expect(
          await screen.findByRole('row', {name: 'count_if(timesSeen):>100'})
        ).toBeInTheDocument();
      });

      it('can modify parameters by typing a manual value', async () => {
        render(
          <SearchQueryBuilder
            {...aggregateDefaultProps}
            initialQuery="count_if(transaction.duration,greater,300ms):>100"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
        );
        await userEvent.keyboard('a,b,c{enter}');

        expect(
          await screen.findByRole('row', {name: 'count_if(a,b,c):>100'})
        ).toBeInTheDocument();
      });

      it('automatically changes the filter value if the type changes after editing parameters', async () => {
        render(
          <SearchQueryBuilder
            {...aggregateDefaultProps}
            initialQuery="p95(transaction.duration):>10ms"
          />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit parameters for filter: p95'})
        );
        const input = await screen.findByRole('combobox', {
          name: 'Edit function parameters',
        });

        await userEvent.clear(input);
        await userEvent.keyboard('timesSeen{enter}');

        // After selecting timesSeen, the value should change to a number
        expect(
          await screen.findByRole('row', {name: 'p95(timesSeen):>100'})
        ).toBeInTheDocument();
      });

      it('displays a description of the function and parameters while editing', async () => {
        render(
          <SearchQueryBuilder {...aggregateDefaultProps} initialQuery="count_if():>100" />
        );
        await userEvent.click(
          screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
        );

        const descriptionTooltip = await screen.findByRole('tooltip');
        expect(
          within(descriptionTooltip).getByText('count_if() description')
        ).toBeInTheDocument();
        expect(
          within(descriptionTooltip).getByText(
            textWithMarkupMatcher(
              'count_if(column: string, operator: string, value?: string)'
            )
          )
        ).toBeInTheDocument();
        expect(within(descriptionTooltip).getByTestId('focused-param')).toHaveTextContent(
          'column: string'
        );

        // After moving to next parameter, should now highlight 'operator'
        await userEvent.keyboard('a,');
        await waitFor(() => {
          expect(
            within(descriptionTooltip).getByTestId('focused-param')
          ).toHaveTextContent('operator: string');
        });
      });

      it('focuses on the filter value when user selects an aggregate filter with no arguments', async () => {
        render(<SearchQueryBuilder {...aggregateDefaultProps} />);

        await userEvent.click(getLastInput());
        await userEvent.keyboard('count');
        await userEvent.click(screen.getByRole('option', {name: 'count()'}));
        expect(screen.getByLabelText('count():>100')).toBeInTheDocument();

        expect(await screen.findByLabelText('Edit filter value')).toHaveFocus();
      });

      it('focuses on the filter value when user input looks like an aggregate filter with no arguments', async () => {
        render(<SearchQueryBuilder {...aggregateDefaultProps} />);

        await userEvent.click(getLastInput());
        await userEvent.keyboard('count(');
        expect(screen.getByLabelText('count():>100')).toBeInTheDocument();

        expect(await screen.findByLabelText('Edit filter value')).toHaveFocus();
      });

      it('focuses on the filter value after only argument is specified', async () => {
        render(<SearchQueryBuilder {...aggregateDefaultProps} />);

        await userEvent.click(getLastInput());
        await userEvent.keyboard('p95(');
        expect(
          screen.getByLabelText('p95(transaction.duration):>300ms')
        ).toBeInTheDocument();
        expect(screen.getByLabelText('Edit function parameters')).toHaveFocus();

        // XXX(malwilley): SearchQueryBuilderInput updates state in the render
        // function which causes an act warning despite using userEvent.click.
        // Cannot find a way to avoid this warning.
        jest.spyOn(console, 'error').mockImplementation(jest.fn());

        await userEvent.keyboard('transaction');
        await userEvent.click(screen.getByRole('option', {name: 'transaction.duration'}));

        jest.spyOn(console, 'error').mockRestore();
        expect(screen.getByLabelText('Edit filter value')).toHaveFocus();
      });

      it('focuses on the filter value after all arguments is specified', async () => {
        render(<SearchQueryBuilder {...aggregateDefaultProps} />);

        await userEvent.click(getLastInput());
        await userEvent.keyboard('count_if(');
        expect(
          screen.getByLabelText('count_if(transaction.duration,greater,300ms):>100')
        ).toBeInTheDocument();
        expect(screen.getByLabelText('Edit function parameters')).toHaveFocus();
        await userEvent.keyboard('transaction');

        // React Aria dispatches virtual focus from a passive effect during selection.
        const errorSpy = jest.spyOn(console, 'error').mockImplementation(jest.fn());
        await userEvent.click(screen.getByRole('option', {name: 'transaction.duration'}));
        errorSpy.mockRestore();

        expect(screen.getByLabelText('Edit function parameters')).toHaveFocus();
        await userEvent.keyboard(',');
        await userEvent.click(screen.getByRole('option', {name: 'greater'}));
        await userEvent.keyboard(',100{Enter}');
        expect(screen.getByLabelText('Edit filter value')).toHaveFocus();
      });
    });
  });

  describe('disallowLogicalOperators', () => {
    it('should mark AND invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowLogicalOperators
          initialQuery="and"
        />
      );

      expect(screen.getByRole('row', {name: 'and'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(screen.getByRole('row', {name: 'and'}));
      expect(
        await screen.findByText('The AND operator is not allowed in this search')
      ).toBeInTheDocument();
    });

    it('should mark OR invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowLogicalOperators
          initialQuery="or"
        />
      );

      expect(screen.getByRole('row', {name: 'or'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(screen.getByRole('row', {name: 'or'}));
      expect(
        await screen.findByText('The OR operator is not allowed in this search')
      ).toBeInTheDocument();
    });

    it('should mark parens invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowLogicalOperators
          initialQuery="()"
        />
      );

      expect(screen.getByRole('row', {name: '('})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      expect(screen.getByRole('row', {name: ')'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(screen.getByRole('row', {name: '('}));
      expect(
        await screen.findByText('Parentheses are not supported in this search')
      ).toBeInTheDocument();
    });

    it('should not add the conditionals section to filter key menu', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="span.op:test"
          disallowLogicalOperators
        />,
        {}
      );

      await userEvent.click(getLastInput());
      expect(await screen.findByRole('button', {name: 'All'})).toBeInTheDocument();

      await waitFor(() =>
        expect(screen.queryByRole('button', {name: 'Logic'})).not.toBeInTheDocument()
      );
    });
  });

  describe('disallowWildcard', () => {
    it('should mark tokens with wildcards invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowWildcard
          initialQuery="browser.name:Firefox*"
        />
      );

      expect(screen.getByRole('row', {name: 'browser.name:Firefox*'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      // Put focus into token, should show error message
      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');

      expect(
        await screen.findByText('Wildcards not supported in search')
      ).toBeInTheDocument();
    });

    it('should mark free text with wildcards invalid', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} disallowWildcard initialQuery="foo*" />
      );

      expect(screen.getByRole('row', {name: 'foo*'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Escape}'); // Dismiss suggestion menu
      expect(
        await screen.findByText('Wildcards not supported in search')
      ).toBeInTheDocument();
    });
  });

  describe('disallowFreeText', () => {
    it('should mark free text invalid', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} disallowFreeText initialQuery="foobar" />
      );

      expect(screen.getByRole('row', {name: 'foobar'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      expect(
        await screen.findByText('Free text is not supported in this search')
      ).toBeInTheDocument();
    });
  });

  describe('disallowNegation', () => {
    it('removes negation operators from string filter options', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowNegation
          initialQuery="browser.name:firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );

      // Positive operators remain available
      expect(await screen.findByRole('option', {name: 'is'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'contains'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'starts with'})).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'ends with'})).toBeInTheDocument();

      // Negation operators are hidden
      expect(screen.queryByRole('option', {name: 'is not'})).not.toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'does not contain'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'does not start with'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'does not end with'})
      ).not.toBeInTheDocument();
    });

    it('removes "does not have" from has filter options', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} disallowNegation initialQuery="has:key" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: has'})
      );

      expect(await screen.findByRole('option', {name: 'has'})).toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'does not have'})
      ).not.toBeInTheDocument();
    });

    it('marks a negated filter invalid (e.g. when pasted)', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowNegation
          initialQuery="!browser.name:firefox"
        />
      );

      expect(screen.getByRole('row', {name: '!browser.name:firefox'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        await screen.findByText('Negation is not allowed in this search.')
      ).toBeInTheDocument();
    });

    it('marks operator-based negation invalid (e.g. pasted "!=")', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowNegation
          initialQuery="timesSeen:!=5"
        />
      );

      expect(screen.getByRole('row', {name: 'timesSeen:!=5'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        await screen.findByText('Negation is not allowed in this search.')
      ).toBeInTheDocument();
    });
  });

  describe('showAllFilterValues', () => {
    it('lists every selected value instead of a count', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          showAllFilterValues
          initialQuery="browser.name:[one,two,three,four,five]"
        />
      );

      const valueButton = await screen.findByRole('button', {
        name: 'Edit value for filter: browser.name',
      });
      for (const value of ['one', 'two', 'three', 'four', 'five']) {
        expect(within(valueButton).getByText(value)).toBeInTheDocument();
      }
      expect(within(valueButton).queryByText(/^\+\d+$/)).not.toBeInTheDocument();
      expect(within(valueButton).getAllByText('or')).toHaveLength(4);
    });
  });

  describe('highlightUnsupportedFilters', () => {
    it('should mark unsupported filters as invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowUnsupportedFilters
          initialQuery="foo:bar"
        />
      );

      expect(screen.getByRole('row', {name: 'foo:bar'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        await screen.findByText('Invalid key. "foo" is not a supported search key.')
      ).toBeInTheDocument();
    });

    it('should support configured filters named like Object prototype keys', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          disallowUnsupportedFilters
          filterKeys={{
            ...defaultProps.filterKeys,
            constructor: {key: 'constructor', name: 'Constructor', kind: FieldKind.TAG},
          }}
          initialQuery="constructor:value"
        />
      );

      await waitFor(() => {
        expect(screen.getByRole('row', {name: 'constructor:value'})).not.toHaveAttribute(
          'aria-invalid',
          'true'
        );
      });
    });

    describe('secondary aliases provided', () => {
      it('should not mark secondary aliases as invalid', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            disallowUnsupportedFilters
            initialQuery="foo:bar"
            filterKeyAliases={{foo: {key: 'foo', name: 'foo'}}}
            invalidFilterKeys={['foo']}
          />
        );

        expect(screen.getByRole('row', {name: 'foo:bar'})).toHaveAttribute(
          'aria-invalid',
          'false'
        );

        await userEvent.click(getLastInput());
        await userEvent.keyboard('{ArrowLeft}');
        expect(
          screen.queryByText('Invalid key. "foo" is not a supported search key.')
        ).not.toBeInTheDocument();
      });
    });
  });

  describe('invalidFilterKeys', () => {
    it('marks listed simple keys as invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          invalidFilterKeys={['browser']}
          initialQuery="browser:Chrome"
        />
      );

      expect(screen.getByRole('row', {name: 'browser:Chrome'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        await screen.findByText('Invalid key. "browser" is not a supported search key.')
      ).toBeInTheDocument();
    });

    it('marks aggregate filters invalid when the bare aggregate name is listed', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          invalidFilterKeys={['p95']}
          invalidMessages={{
            [InvalidReason.INVALID_KEY]:
              'Aggregates cannot be used in conditional filters',
          }}
          filterKeys={{
            ...defaultProps.filterKeys,
            p95: {key: 'p95', name: 'p95', kind: FieldKind.FUNCTION},
            'transaction.duration': {
              key: 'transaction.duration',
              name: 'transaction.duration',
              kind: FieldKind.FIELD,
            },
          }}
          fieldDefinitionGetter={key => {
            if (key === 'p95') {
              return {
                kind: FieldKind.FUNCTION,
                valueType: FieldValueType.DURATION,
                parameters: [
                  {
                    name: 'column',
                    kind: 'column' as const,
                    columnTypes: [FieldValueType.DURATION],
                    defaultValue: 'transaction.duration',
                    required: true,
                  },
                ],
              };
            }
            return defaultProps.fieldDefinitionGetter?.(key) ?? null;
          }}
          initialQuery="p95(transaction.duration):>100"
        />
      );

      expect(
        screen.getByRole('row', {name: 'p95(transaction.duration):>100'})
      ).toHaveAttribute('aria-invalid', 'true');

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(
        await screen.findByText('Aggregates cannot be used in conditional filters')
      ).toBeInTheDocument();
    });
  });

  describe('invalidMessages', () => {
    it('should customize invalid messages', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="foo:"
          invalidMessages={{[InvalidReason.FILTER_MUST_HAVE_VALUE]: 'foo bar baz'}}
        />
      );

      expect(screen.getByRole('row', {name: 'foo:'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');
      expect(await screen.findByText('foo bar baz')).toBeInTheDocument();
    });
  });

  describe('autofocus', () => {
    it('should autofocus with empty initial query', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          autoFocus
          initialQuery=""
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await waitFor(() => {
        expect(getLastInput()).toHaveFocus();
      });
    });

    it('should autofocus with non-empty initial query', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          autoFocus
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
        />
      );
      await waitFor(() => {
        expect(getLastInput()).toHaveFocus();
      });
    });
  });

  describe('explicitly typed tags', () => {
    const builderProps = {
      ...defaultProps,
      fieldDefinitionGetter: (key: string) =>
        getFieldDefinition(key, 'span', defaultProps.filterKeys[key]?.kind),
    };

    it('renders explicit string tag filter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="tags[foo,string]:foo" />
      );

      const editKeyButton = screen.getByRole('button', {
        name: 'Edit key for filter: tags[foo,string]',
      });
      expect(editKeyButton).toHaveTextContent('foo');
      await userEvent.click(editKeyButton);

      const input = screen.getByPlaceholderText('foo');
      expect(input).toBeInTheDocument();
      expect(input).toHaveFocus();
      await userEvent.clear(input);
      await userEvent.keyboard('foo');

      expect(screen.getByRole('option', {name: 'foo'})).toBeInTheDocument();
    });

    it('uses the explicit string tag key when selecting a pretty tag option', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo');
      await userEvent.click(screen.getByRole('option', {name: 'foo'}));

      expect(
        await screen.findByRole('row', {
          name: `tags[foo,string]:${WildcardOperators.CONTAINS}""`,
        })
      ).toBeInTheDocument();
    });

    it('normalizes typed pretty tag keys to the explicit string tag key', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo:');

      expect(
        await screen.findByRole('row', {
          name: `tags[foo,string]:${WildcardOperators.CONTAINS}""`,
        })
      ).toBeInTheDocument();
    });

    it('normalizes edited pretty tag keys to the explicit string tag key', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
      );
      const input = screen.getByRole('combobox', {name: 'Edit filter key'});
      await userEvent.clear(input);
      await userEvent.keyboard('foo{Enter}{Escape}');

      expect(
        screen.getByRole('row', {name: 'tags[foo,string]:firefox'})
      ).toBeInTheDocument();
    });

    it('uses the explicit string tag key when selecting a pretty has value', async () => {
      render(<SearchQueryBuilder {...builderProps} initialQuery="has:custom_tag_name" />);

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      );
      await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));
      await userEvent.keyboard('foo');
      await userEvent.click(screen.getByRole('option', {name: 'foo'}));

      expect(screen.getByRole('row', {name: 'has:tags[foo,string]'})).toBeInTheDocument();
    });

    it('renders explicit number tag filter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="tags[bar,number]:<=100" />
      );

      const editKeyButton = screen.getByRole('button', {
        name: 'Edit key for filter: tags[bar,number]',
      });
      expect(editKeyButton).toHaveTextContent('bar');
      await userEvent.click(editKeyButton);

      const input = screen.getByRole('combobox', {name: 'Edit filter key'});
      expect(input).toBeInTheDocument();
      expect(input).toHaveFocus();
      await userEvent.clear(input);
      await userEvent.keyboard('bar');

      expect(screen.getByRole('option', {name: 'bar'})).toBeInTheDocument();
    });

    it('renders has explicit string tag filter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="has:tags[foo,string]" />
      );

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('foo');

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      );

      expect(screen.getByPlaceholderText('foo')).toHaveFocus();
      const option = screen.getByRole('option', {name: 'foo'});
      expect(option).toBeInTheDocument();
      expect(option).toHaveTextContent('foo');
    });

    it('renders has explicit number tag filter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="has:tags[bar,number]" />
      );

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('bar');

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      );

      expect(screen.getByPlaceholderText('bar')).toHaveFocus();
      const option = screen.getByRole('option', {name: 'bar'});
      expect(option).toBeInTheDocument();
      expect(option).toHaveTextContent('bar');
    });

    it('renders aggregate filter with explicit string tag', async () => {
      render(
        <SearchQueryBuilder
          {...builderProps}
          initialQuery="count_unique(tags[foo,string]):5"
        />
      );

      expect(
        screen.getByRole('button', {name: 'Edit parameters for filter: count_unique'})
      ).toHaveTextContent('foo');

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit parameters for filter: count_unique'})
      );

      const input = screen.getByPlaceholderText('foo');
      expect(input).toBeInTheDocument();
      expect(input).toHaveFocus();
      await userEvent.keyboard('foo');
      expect(screen.getByRole('option', {name: 'foo'})).toBeInTheDocument();
    });

    it('renders aggregate filter with explicit number tag', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="p95(tags[bar,number]):5" />
      );

      expect(
        screen.getByRole('button', {name: 'Edit parameters for filter: p95'})
      ).toHaveTextContent('bar');

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit parameters for filter: p95'})
      );

      const input = screen.getByPlaceholderText('bar');
      expect(input).toBeInTheDocument();
      expect(input).toHaveFocus();
      await userEvent.keyboard('bar');
      expect(screen.getByRole('option', {name: 'bar'})).toBeInTheDocument();
    });
  });

  describe('autocomplete using suggestions', () => {
    function getSuggestedFilterKey(key: string) {
      if (key === 'foo') {
        return 'tags[foo,string]';
      }

      if (key === 'bar') {
        return 'tags[bar,number]';
      }

      return key;
    }

    const builderProps = {
      ...defaultProps,
      fieldDefinitionGetter: (key: string) =>
        getFieldDefinition(key, 'span', defaultProps.filterKeys[key]?.kind),
      getSuggestedFilterKey,
    };

    it('replace string key with suggestion when autocompleting', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo:{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit key for filter: tags[foo,string]'})
      ).toHaveTextContent('foo');
    });

    it('replace number key with suggestion when autocompleting', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('bar:{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit key for filter: tags[bar,number]'})
      ).toHaveTextContent('bar');
    });

    it('replaces number key with suggestion when typing comparison operator', async () => {
      render(<SearchQueryBuilder {...builderProps} />, {
        organization: numberOperatorConversionOrganization,
      });

      await userEvent.click(getLastInput());
      await userEvent.keyboard('bar>{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit key for filter: tags[bar,number]'})
      ).toHaveTextContent('bar');
      expect(
        screen.getByRole('row', {name: 'tags[bar,number]:>100'})
      ).toBeInTheDocument();
    });

    it('does not replace string key with suggestion when typing comparison operator', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo>');

      expect(getLastInput()).toHaveValue('foo>');
      expect(
        screen.queryByRole('button', {name: 'Edit key for filter: tags[foo,string]'})
      ).not.toBeInTheDocument();
    });

    it('replaces string key with suggestion on enter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
      );
      await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter key'}));
      await userEvent.keyboard('foo{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit key for filter: tags[foo,string]'})
      ).toHaveTextContent('foo');
    });

    it('replaces number key with suggestion on enter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
      );
      await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter key'}));
      await userEvent.keyboard('bar{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit key for filter: tags[bar,number]'})
      ).toHaveTextContent('bar');
    });

    it('replaces string key in has with suggestion on enter', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('has:foo{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('foo');
      expect(screen.getByLabelText('has:tags[foo,string]')).toBeInTheDocument();
    });

    it('replaces number key in has with suggestion on enter', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('has:bar{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('bar');
      expect(screen.getByLabelText('has:tags[bar,number]')).toBeInTheDocument();
    });

    it('replaces string key in has with suggestion on blur', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('has:foo{Enter}');
      await userEvent.click(document.body);

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('foo');
      expect(screen.getByLabelText('has:tags[foo,string]')).toBeInTheDocument();
    });

    it('replaces number key in has with suggestion on blur', async () => {
      render(<SearchQueryBuilder {...builderProps} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('has:bar{Enter}');
      await userEvent.click(document.body);

      expect(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      ).toHaveTextContent('bar');
      expect(screen.getByLabelText('has:tags[bar,number]')).toBeInTheDocument();
    });

    it('replaces aggregate param string key with suggestion on enter', async () => {
      render(
        <SearchQueryBuilder
          {...builderProps}
          initialQuery="count_unique(browser.name):>0"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit parameters for filter: count_unique'})
      );
      await userEvent.keyboard('foo{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit parameters for filter: count_unique'})
      ).toHaveTextContent('foo');
      expect(
        screen.getByLabelText('count_unique(tags[foo,string]):>0')
      ).toBeInTheDocument();
    });

    it('replaces aggregate param number key with suggestion on enter', async () => {
      render(
        <SearchQueryBuilder {...builderProps} initialQuery="avg(span.duration):>0" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit parameters for filter: avg'})
      );
      await userEvent.keyboard('bar{Enter}{Escape}');

      expect(
        screen.getByRole('button', {name: 'Edit parameters for filter: avg'})
      ).toHaveTextContent('bar');

      expect(screen.getByLabelText('avg(tags[bar,number]):>0')).toBeInTheDocument();
    });
  });

  describe('case sensitivity', () => {
    it('renders the case sensitivity toggle when the feature is enabled', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          caseInsensitive
          onCaseInsensitiveClick={() => Promise.resolve(new URLSearchParams())}
        />
      );

      expect(await screen.findByRole('button', {name: 'Match case'})).toBeInTheDocument();
    });

    it('should explicitly match case when toggled off', async () => {
      const onCaseInsensitiveClick = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          caseInsensitive
          onCaseInsensitiveClick={onCaseInsensitiveClick}
        />
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Match case'}));

      expect(onCaseInsensitiveClick).toHaveBeenCalledWith(false);
    });

    it('should ignore case when toggled on', async () => {
      const onCaseInsensitiveClick = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          caseInsensitive={false}
          onCaseInsensitiveClick={onCaseInsensitiveClick}
        />
      );

      await userEvent.click(await screen.findByRole('button', {name: 'Ignore case'}));

      expect(onCaseInsensitiveClick).toHaveBeenCalledWith(true);
    });
  });

  describe('replaceRawSearchKeys', () => {
    it('should replace raw search keys with defined key:value', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          replaceRawSearchKeys={['span.description']}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), 'randomValue');

      await userEvent.click(
        within(screen.getByRole('listbox')).getAllByText('span.description')[1]!
      );

      expect(
        screen.getByRole('row', {name: 'span.description:randomValue'})
      ).toBeInTheDocument();
    });

    it('can handle values with spaces', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          replaceRawSearchKeys={['span.description']}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), 'random value');

      await userEvent.click(
        within(screen.getByRole('listbox')).getAllByText('span.description')[1]!
      );

      expect(
        screen.getByRole('row', {name: 'span.description:"random value"'})
      ).toBeInTheDocument();
    });

    it('renders the escaped asterisk for the contains suggestion but a wildcard for the is suggestion', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          replaceRawSearchKeys={['span.description']}
        />
      );

      await userEvent.type(screen.getByRole('textbox'), 'test*');

      const options = within(screen.getByRole('listbox')).getAllByRole('option');
      expect(options).toHaveLength(2);

      expect(options[0]).toHaveTextContent('span.description contains test\\*');
      expect(options[1]).toHaveTextContent('span.description is test*');
    });

    it('calls onChange and onSearch with the rewritten query when initialQuery changes to raw text', async () => {
      const mockOnChange = jest.fn();
      const mockOnSearch = jest.fn();
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery=""
          onChange={mockOnChange}
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );

      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="randomValue"
          onChange={mockOnChange}
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );

      const rewrittenQuery = `span.description:${WildcardOperators.CONTAINS}randomValue`;
      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
      });
      expect(mockOnSearch).toHaveBeenCalledWith(rewrittenQuery, expect.anything());
      expect(mockOnChange).toHaveBeenCalledTimes(1);
      expect(mockOnChange).toHaveBeenCalledWith(rewrittenQuery, expect.anything());
    });

    it('calls onSearch when the user commits raw text that initialQuery held before being rewritten', async () => {
      const mockOnSearch = jest.fn();
      const rewrittenQuery = `span.description:${WildcardOperators.CONTAINS}randomValue`;
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery={rewrittenQuery}
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );
      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="randomValue"
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );
      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery={rewrittenQuery}
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}randomValue');
      await userEvent.click(document.body);

      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
      });
      expect(mockOnSearch).toHaveBeenCalledWith('randomValue', expect.anything());
    });

    it('calls onSearch when the user commits raw text after initialQuery changed to it without changing the committed query', async () => {
      const mockOnSearch = jest.fn();
      const rewrittenQuery = `span.description:${WildcardOperators.CONTAINS}randomValue`;
      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery={rewrittenQuery}
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );
      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="randomValue"
          onSearch={mockOnSearch}
          replaceRawSearchKeys={['span.description']}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{Control>}a{/Control}randomValue');
      await userEvent.click(document.body);

      await waitFor(() => {
        expect(mockOnSearch).toHaveBeenCalledTimes(1);
      });
      expect(mockOnSearch).toHaveBeenCalledWith('randomValue', expect.anything());
    });

    describe('selecting suggestions', () => {
      it('should replace raw search keys with defined key:contains:value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.type(screen.getByRole('textbox'), 'randomValue');

        await userEvent.click(
          within(screen.getByRole('listbox')).getAllByText('span.description')[0]!
        );

        expect(
          screen.getByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}randomValue`,
          })
        ).toBeInTheDocument();
      });

      it('should replace raw search keys with defined key:contains:"value space"', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.type(screen.getByRole('textbox'), 'random value');

        await userEvent.click(
          within(screen.getByRole('listbox')).getAllByText('span.description')[0]!
        );

        expect(
          screen.getByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}"random value"`,
          })
        ).toBeInTheDocument();
      });

      it('should replace raw search keys with fuzzy search', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.type(screen.getByRole('textbox'), 'random value');

        await userEvent.click(
          within(screen.getByRole('listbox')).getAllByText('span.description')[2]!
        );

        expect(
          screen.getByRole('row', {name: 'span.description:*random*value*'})
        ).toBeInTheDocument();
      });
    });

    describe('pasting text', () => {
      it('should not replace raw search keys on paste', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.click(getLastInput());
        await userEvent.paste('randomValue');

        // Should have the pasted text
        expect(screen.getByRole('row', {name: 'randomValue'})).toBeInTheDocument();
      });

      it('not should replace raw search keys on paste, leaving other tokens intact', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery="browser.name:firefox span.description:test"
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.click(getLastInput());
        await userEvent.paste('randomValue');
        await userEvent.keyboard('{Escape}');

        // leaves unrelated filter key tokens intact
        expect(
          screen.getByRole('row', {name: 'browser.name:firefox'})
        ).toBeInTheDocument();

        // leaves the same filter key minus the wildcard contains operator intact
        expect(
          screen.getByRole('row', {name: 'span.description:test'})
        ).toBeInTheDocument();

        // Should have the pasted text
        expect(screen.getByRole('row', {name: 'randomValue'})).toBeInTheDocument();
        // Focus should be at the end of the pasted text
        expect(
          screen.getAllByRole('combobox', {name: 'Add a search term'}).at(-1)
        ).toHaveFocus();
      });
    });

    describe('on commit', () => {
      it('should replace the raw search key with the defined key:value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.click(getLastInput());
        await userEvent.keyboard('randomValue{Enter}');

        expect(
          screen.getByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}randomValue`,
          })
        ).toBeInTheDocument();
        expect(getLastInput()).toHaveFocus();
      });
    });

    describe('on blur', () => {
      it('should not replace the raw search key with the defined key:value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        const input = getLastInput();
        await userEvent.click(input);
        await userEvent.keyboard('randomValue');
        await userEvent.click(document.body);

        expect(screen.getByRole('row', {name: 'randomValue'})).toBeInTheDocument();
        expect(getLastInput()).toHaveFocus();
      });
    });

    describe('on exit', () => {
      it('should replace the raw search key with the defined key:value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            replaceRawSearchKeys={['span.description']}
          />
        );

        const input = getLastInput();
        await userEvent.click(input);
        await userEvent.keyboard('randomValue');
        await userEvent.keyboard('{Enter}');

        expect(
          screen.getByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}randomValue`,
          })
        ).toBeInTheDocument();
        expect(getLastInput()).toHaveFocus();
      });
    });

    describe('selecting from filter key suggestions', () => {
      beforeEach(() => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          body: [{query: 'a or b'}, {query: 'some recent query'}],
        });
      });

      it('should replace the raw search key with the defined key:value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            initialQuery=""
            recentSearches={SavedSearchType.ISSUE}
            replaceRawSearchKeys={['span.description']}
          />
        );

        await userEvent.click(getLastInput());

        const aOrBOption = await screen.findByRole('option', {name: 'a or b'});
        expect(aOrBOption).toBeInTheDocument();

        await userEvent.hover(aOrBOption);
        await userEvent.keyboard('{enter}{enter}');

        expect(
          await screen.findByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}a`,
          })
        ).toBeInTheDocument();

        expect(await screen.findByRole('row', {name: 'OR'})).toBeInTheDocument();

        expect(
          await screen.findByRole('row', {
            name: `span.description:${WildcardOperators.CONTAINS}b`,
          })
        ).toBeInTheDocument();
      });
    });
  });

  describe('matchKeySuggestions', () => {
    it('renders the matched key suggestions when the value matches the pattern', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          matchKeySuggestions={[{key: 'trace', valuePattern: /^[0-9a-fA-F]{32}$/}]}
        />
      );

      await userEvent.type(
        screen.getByRole('textbox'),
        '12345678901234567890123456789012'
      );

      const listbox = screen.getByRole('listbox');
      expect(within(listbox).getByText('trace')).toBeInTheDocument();

      await userEvent.click(within(listbox).getByText('trace'));

      expect(
        screen.getByRole('row', {name: 'trace:12345678901234567890123456789012'})
      ).toBeInTheDocument();
    });
  });

  describe('ask seer', () => {
    it('renders ask seer in the footer', async () => {
      render(<SearchQueryBuilder {...defaultProps} enableAISearch />);

      await userEvent.click(getLastInput());

      expect(
        await screen.findByRole('button', {name: /Ask AI to build your query/})
      ).toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: /Ask AI to build your query/})
      ).not.toBeInTheDocument();
    });

    it('tabs from ask seer through the query builder actions', async () => {
      render(
        <Fragment>
          <SearchQueryBuilder
            {...defaultProps}
            enableAISearch
            initialQuery="browser.name:Firefox"
            onCaseInsensitiveClick={jest.fn()}
          />
          <button>Next control</button>
        </Fragment>
      );

      await userEvent.click(getLastInput());
      const input = getLastInput();
      await userEvent.type(input, 'query');
      await userEvent.clear(input);
      const askSeerButton = await screen.findByRole('button', {
        name: /Ask AI to build your query/,
      });

      await userEvent.tab();
      expect(askSeerButton).toHaveFocus();

      await userEvent.keyboard('{ArrowDown}');
      expect(askSeerButton).toHaveFocus();

      await userEvent.tab();
      expect(screen.getByRole('button', {name: 'Ignore case'})).toHaveFocus();
      expect(
        screen.queryByRole('button', {name: /Ask AI to build your query/})
      ).not.toBeInTheDocument();

      await userEvent.tab();
      expect(screen.getByRole('button', {name: 'Clear search query'})).toHaveFocus();

      await userEvent.tab();
      expect(screen.getByRole('button', {name: 'Next control'})).toHaveFocus();
      expect(screen.getByTestId('search-query-builder')).not.toHaveFocus();
    });

    it('keeps ask seer in the footer after clearing an existing filter key', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          enableAISearch
          initialQuery="browser.name:Firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
      );
      await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter key'}));

      expect(
        screen.getByRole('button', {name: /Ask AI to build your query/})
      ).toBeInTheDocument();
    });

    it('does not render ask seer in the footer when AI search is disabled', async () => {
      render(<SearchQueryBuilder {...defaultProps} />);

      await userEvent.click(getLastInput());

      expect(
        screen.queryByRole('button', {name: /Ask AI to build your query/})
      ).not.toBeInTheDocument();
    });

    describe('user clicks on ask seer button', () => {
      it('renders the seer combobox', async () => {
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/prompts-activity/',
          method: 'PUT',
        });
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/recent-searches/',
          method: 'POST',
        });
        MockApiClient.addMockResponse({
          url: '/organizations/org-slug/search-agent/translate/',
          method: 'POST',
          body: {
            unsupported_reason: null,
            responses: [
              {
                query: 'span.duration:>30s',
                stats_period: '',
                group_by: [],
                start: null,
                end: null,
                mode: 'spans',
                visualization: [{chart_type: 1, y_axes: ['count()']}],
                sort: '-span.duration',
              },
            ],
          },
        });

        function AskSeerTestComponent({children}: {children: React.ReactNode}) {
          const {displayAskSeer} = useSearchQueryBuilderAI();
          const {query} = useSearchQueryBuilderState();
          return displayAskSeer ? (
            <AskSeerComboBox
              initialQuery={query}
              applySeerSearchQuery={() => {}}
              askSeerMutationOptions={mutationOptions({
                mutationFn: async (queryToSubmit: string) => {
                  const data = await fetchMutation<SeerRawResponse>({
                    url: getApiUrl(
                      '/organizations/$organizationIdOrSlug/search-agent/translate/',
                      {path: {organizationIdOrSlug: 'org-slug'}}
                    ),
                    method: 'POST',
                    data: {natural_language_query: queryToSubmit, project_ids: [1]},
                  });

                  return buildSeerMutationResult(data, [1], response =>
                    mapSeerResponseItem(response, 'spans')
                  );
                },
              })}
            />
          ) : (
            children
          );
        }

        function AskSeerWrapper({children}: {children: React.ReactNode}) {
          return (
            <SearchQueryBuilderProvider {...defaultProps} enableAISearch>
              <AskSeerTestComponent>{children}</AskSeerTestComponent>
            </SearchQueryBuilderProvider>
          );
        }

        const successMessageSpy = jest.spyOn(toast, 'success');
        const trackAnalyticsSpy = jest.spyOn(analytics, 'trackAnalytics');
        render(
          <AskSeerWrapper>
            <SearchQueryBuilder {...defaultProps} />
          </AskSeerWrapper>
        );

        await userEvent.click(getLastInput());

        const askSeer = await screen.findByRole('button', {
          name: /Ask AI to build your query/,
        });
        await userEvent.click(askSeer);

        expect(trackAnalyticsSpy).toHaveBeenCalledWith(
          'ai_query.interface',
          expect.objectContaining({action: 'opened'})
        );

        const input = await screen.findByRole('combobox', {
          name: 'Ask Seer with Natural Language',
        });
        await userEvent.type(input, 'some free text{enter}');

        const filter = await screen.findByRole('option', {
          name: "Query parameters: Filter is 'span.duration is greater than 30s ', visualizations are 'count()', sort is 'span.duration Desc'",
        });

        const feedback = await screen.findByText('How did we do?');
        expect(feedback).toBeInTheDocument();
        expect(
          screen.queryByText('We loaded the results. Does this look right?')
        ).not.toBeInTheDocument();
        expect(screen.getByRole('button', {name: 'Generate again'})).toBeInTheDocument();

        const yep = await screen.findByRole('button', {name: 'Yep, correct results'});
        await userEvent.click(yep);

        expect(successMessageSpy).toHaveBeenCalledWith('Thanks for the feedback!');
        expect(screen.queryByText('How did we do?')).not.toBeInTheDocument();
        expect(filter).toBeInTheDocument();
      });
    });

    describe('free text', () => {
      type AskSeerTestResponse = {
        queries: never[];
        status: string;
        unsupported_reason: string | null;
      };

      function makeMockAskSeer() {
        return jest.fn((_query: string) =>
          Promise.resolve<AskSeerTestResponse>({
            queries: [],
            status: 'ok',
            unsupported_reason: null,
          })
        );
      }

      function AskSeerAutoSubmitTestComponent({
        children,
        mockAskSeer,
      }: {
        children: React.ReactNode;
        mockAskSeer: ReturnType<typeof makeMockAskSeer>;
      }) {
        const {displayAskSeer} = useSearchQueryBuilderAI();
        const initialSeerQuery = useInitialSeerQuery();

        return displayAskSeer ? (
          <AskSeerComboBox
            initialQuery={initialSeerQuery}
            applySeerSearchQuery={() => {}}
            askSeerMutationOptions={mutationOptions({mutationFn: mockAskSeer})}
          />
        ) : (
          children
        );
      }

      it('keeps ask seer in the footer when searching free text', async () => {
        render(<SearchQueryBuilder {...defaultProps} enableAISearch />);

        await userEvent.click(getLastInput());
        await userEvent.type(screen.getByRole('combobox'), 'some free text');

        expect(
          screen.getByRole('button', {name: /Ask AI to build your query/i})
        ).toBeInTheDocument();
        expect(
          screen.queryByRole('option', {name: /Ask AI to build your query/i})
        ).not.toBeInTheDocument();
      });

      it('submits typed free text from the footer', async () => {
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          enableAISearch: true,
          initialQuery: 'browser.name:firefox',
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'find slow spans');
        await userEvent.click(
          screen.getByRole('button', {name: /Ask AI to build your query/})
        );

        expect(
          await screen.findByRole('combobox', {name: 'Ask Seer with Natural Language'})
        ).toHaveValue('browser.name is firefox find slow spans ');
        await waitFor(() => {
          expect(mockAskSeer).toHaveBeenCalledWith(
            'browser.name is firefox find slow spans',
            expect.anything()
          );
        });
      });

      it('submits free text to ask seer when defaulting to ask seer is enabled', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          defaultToAskSeerOnFreeTextSearch: true,
          enableAISearch: true,
          onSearch: mockOnSearch,
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'slow spans{enter}');

        expect(
          await screen.findByRole('combobox', {name: 'Ask Seer with Natural Language'})
        ).toHaveValue('slow spans ');
        await waitFor(() => {
          expect(mockAskSeer).toHaveBeenCalledWith('slow spans', expect.anything());
        });
        expect(mockOnSearch).not.toHaveBeenCalled();

        await userEvent.click(screen.getByRole('button', {name: 'Close Seer Search'}));

        expect(screen.queryByRole('row', {name: 'slow spans'})).not.toBeInTheDocument();
        expect(screen.queryByDisplayValue('slow spans')).not.toBeInTheDocument();
      });

      it('submits a single word as a regular search when defaulting to ask seer', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          defaultToAskSeerOnFreeTextSearch: true,
          enableAISearch: true,
          onSearch: mockOnSearch,
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'error{enter}');

        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalledWith('error', expect.anything());
        });
        expect(mockAskSeer).not.toHaveBeenCalled();
      });

      it('does not duplicate committed free text when defaulting to ask seer', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          defaultToAskSeerOnFreeTextSearch: true,
          enableAISearch: true,
          initialQuery: 'find slow',
          onSearch: mockOnSearch,
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(screen.getByRole('row', {name: 'find slow'}));
        await userEvent.type(screen.getByDisplayValue('find slow'), ' spans{enter}');

        expect(
          await screen.findByRole('combobox', {name: 'Ask Seer with Natural Language'})
        ).toHaveValue('find slow spans ');
        await waitFor(() => {
          expect(mockAskSeer).toHaveBeenCalledWith('find slow spans', expect.anything());
        });
        expect(mockAskSeer).not.toHaveBeenCalledWith(
          'find slow find slow spans',
          expect.anything()
        );
        expect(mockOnSearch).not.toHaveBeenCalled();
      });

      it('does not submit free text to ask seer when valid filters are present', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          defaultToAskSeerOnFreeTextSearch: true,
          enableAISearch: true,
          initialQuery: 'browser.name:firefox',
          onSearch: mockOnSearch,
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'find slow spans{enter}');

        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalledWith(
            'browser.name:firefox find slow spans',
            expect.anything()
          );
        });
        expect(mockAskSeer).not.toHaveBeenCalled();
      });

      it('does not submit free text to ask seer when incomplete filters are present', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {
          ...defaultProps,
          defaultToAskSeerOnFreeTextSearch: true,
          enableAISearch: true,
          initialQuery: 'browser.name:',
          onSearch: mockOnSearch,
        };

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'find slow spans{enter}');

        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalled();
        });
        expect(mockOnSearch.mock.calls.at(-1)?.[0]).toEqual(
          expect.stringContaining('browser.name:')
        );
        expect(mockOnSearch.mock.calls.at(-1)?.[0]).toEqual(
          expect.stringContaining('find slow spans')
        );
        expect(mockAskSeer).not.toHaveBeenCalled();
      });

      it('does not submit free text to ask seer when defaulting to ask seer is disabled', async () => {
        const mockOnSearch = jest.fn();
        const mockAskSeer = makeMockAskSeer();
        const props = {...defaultProps, enableAISearch: true, onSearch: mockOnSearch};

        render(
          <SearchQueryBuilderProvider {...props}>
            <AskSeerAutoSubmitTestComponent mockAskSeer={mockAskSeer}>
              <SearchQueryBuilder {...props} />
            </AskSeerAutoSubmitTestComponent>
          </SearchQueryBuilderProvider>
        );

        await userEvent.click(getLastInput());
        await userEvent.type(getLastInput(), 'some free text{enter}');

        await waitFor(() => {
          expect(mockOnSearch).toHaveBeenCalledWith('some free text', expect.anything());
        });
        expect(mockAskSeer).not.toHaveBeenCalled();
      });
    });
  });

  describe('field definition options', () => {
    const addressFilterKeys: TagCollection = {
      ip_address: {key: 'ip_address', name: 'ip_address', kind: FieldKind.FIELD},
    };
    const addressProps: SearchQueryBuilderProps = {
      ...defaultProps,
      filterKeys: addressFilterKeys,
      filterKeySections: [],
      fieldDefinitionGetter: () => ({
        kind: FieldKind.FIELD,
        valueType: FieldValueType.STRING,
        allowWildcard: false,
        disallowWildcardOperators: true,
        operatorLabels: {
          [TermOperator.DEFAULT]: 'matches',
          [TermOperator.NOT_EQUAL]: 'does not match',
        },
        valueHint: () => 'An address or a range',
      }),
    };

    it('names the operators the way the field asks', async () => {
      render(
        <SearchQueryBuilder {...addressProps} initialQuery="ip_address:10.0.0.0/8" />
      );

      const editOpBtn = screen.getByRole('button', {
        name: 'Edit operator for filter: ip_address',
      });
      expect(within(editOpBtn).getByText('matches')).toBeInTheDocument();

      await userEvent.click(editOpBtn);
      expect(screen.getByRole('option', {name: 'does not match'})).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'is not'})).not.toBeInTheDocument();
    });

    it('shows the value hint of the field instead of the wildcard hint', async () => {
      render(
        <SearchQueryBuilder {...addressProps} initialQuery="ip_address:10.0.0.0/8" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: ip_address'})
      );

      expect(await screen.findByText('An address or a range')).toBeInTheDocument();
      expect(screen.queryByText('Wildcard (*) matching allowed')).not.toBeInTheDocument();
    });

    it('lists the comparison operators first when the field asks', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={{release: {key: 'release', name: 'release', kind: FieldKind.FIELD}}}
          filterKeySections={[]}
          fieldDefinitionGetter={() => ({
            kind: FieldKind.FIELD,
            valueType: FieldValueType.STRING,
            allowComparisonOperators: true,
            comparisonOperatorsFirst: true,
          })}
          initialQuery="release:1.0"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: release'})
      );

      const names = screen.getAllByRole('option').map(option => option.textContent);
      expect(names.slice(0, 6)).toEqual(['is', 'is not', '>=', '<=', '>', '<']);
      expect(names).toContain('contains');
    });

    it('keeps the contains operator on a value pick when asked', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          keepOperatorOnValueSelect
          initialQuery={`browser.name:${WildcardOperators.CONTAINS}""`}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.click(await screen.findByRole('option', {name: 'Firefox'}));

      expect(
        await screen.findByRole('row', {
          name: `browser.name:${WildcardOperators.CONTAINS}Firefox`,
        })
      ).toBeInTheDocument();
    });
  });

  describe('wildcard operators', () => {
    describe('selecting contains', () => {
      describe('single value', () => {
        it('applies the contains operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const containsOption = screen.getByRole('option', {name: 'contains'});
          await userEvent.click(containsOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.CONTAINS}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('contains')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.CONTAINS}firefox`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the contains operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const containsOption = screen.getByRole('option', {name: 'contains'});
          await userEvent.click(containsOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.CONTAINS}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('contains')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.CONTAINS}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });

    describe('selecting does not contain', () => {
      describe('single value', () => {
        it('applies the does not contain operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotContainOption = screen.getByRole('option', {
            name: 'does not contain',
          });
          await userEvent.click(doesNotContainOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.CONTAINS}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not contain')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.CONTAINS}firefox`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the does not contain operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotContainOption = screen.getByRole('option', {
            name: 'does not contain',
          });
          await userEvent.click(doesNotContainOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.CONTAINS}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not contain')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.CONTAINS}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });

    describe('selecting starts with', () => {
      describe('single value', () => {
        it('applies the starts with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const startsWithOption = screen.getByRole('option', {name: 'starts with'});
          await userEvent.click(startsWithOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.STARTS_WITH}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('starts with')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.STARTS_WITH}firefox`,
              expect.anything()
            );
          });
          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the starts with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const startsWithOption = screen.getByRole('option', {name: 'starts with'});
          await userEvent.click(startsWithOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.STARTS_WITH}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('starts with')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.STARTS_WITH}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });

    describe('selecting does not start with', () => {
      describe('single value', () => {
        it('applies the does not start with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotStartWithOption = screen.getByRole('option', {
            name: 'does not start with',
          });
          await userEvent.click(doesNotStartWithOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.STARTS_WITH}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not start with')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.STARTS_WITH}firefox`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the does not start with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotStartWithOption = screen.getByRole('option', {
            name: 'does not start with',
          });
          await userEvent.click(doesNotStartWithOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.STARTS_WITH}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not start with')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.STARTS_WITH}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });

    describe('selecting ends with', () => {
      describe('single value', () => {
        it('applies the ends with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const endsWithOption = screen.getByRole('option', {name: 'ends with'});
          await userEvent.click(endsWithOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.ENDS_WITH}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('ends with')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.ENDS_WITH}firefox`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the ends with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const endsWithOption = screen.getByRole('option', {name: 'ends with'});
          await userEvent.click(endsWithOption);

          const row = screen.getByRole('row', {
            name: `browser.name:${WildcardOperators.ENDS_WITH}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(updatedEditOpBtn).getByText('ends with')).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `browser.name:${WildcardOperators.ENDS_WITH}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });

    describe('selecting does not end with', () => {
      describe('single value', () => {
        it('applies the does not end with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:firefox"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotEndWithOption = screen.getByRole('option', {
            name: 'does not end with',
          });
          await userEvent.click(doesNotEndWithOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.ENDS_WITH}firefox`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not end with')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.ENDS_WITH}firefox`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });

      describe('multiple values', () => {
        it('applies the does not end with operator', async () => {
          const mockOnChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...defaultProps}
              initialQuery="browser.name:[firefox,chrome]"
              onChange={mockOnChange}
            />
          );

          const editOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(within(editOpBtn).getByText('is')).toBeInTheDocument();
          await userEvent.click(editOpBtn);

          const doesNotEndWithOption = screen.getByRole('option', {
            name: 'does not end with',
          });
          await userEvent.click(doesNotEndWithOption);

          const row = screen.getByRole('row', {
            name: `!browser.name:${WildcardOperators.ENDS_WITH}[firefox,chrome]`,
          });
          expect(row).toBeInTheDocument();

          const updatedEditOpBtn = screen.getByRole('button', {
            name: 'Edit operator for filter: browser.name',
          });
          expect(
            within(updatedEditOpBtn).getByText('does not end with')
          ).toBeInTheDocument();

          await waitFor(() => {
            expect(mockOnChange).toHaveBeenCalledWith(
              `!browser.name:${WildcardOperators.ENDS_WITH}[firefox,chrome]`,
              expect.anything()
            );
          });

          expect(mockOnChange).toHaveBeenCalledTimes(1);
        });
      });
    });
  });

  describe('regex operators', () => {
    it('does not offer the regex operators when allowRegexOperators is not set', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name:firefox" />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );

      expect(screen.getByRole('option', {name: 'contains'})).toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'matches regex'})
      ).not.toBeInTheDocument();
    });

    it('wraps the value in slashes when matches regex is selected', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'matches regex'}));
      await userEvent.keyboard('{Enter}');

      expect(
        within(
          screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
        ).getByText('matches regex')
      ).toBeInTheDocument();
      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name://firefox//',
          expect.anything()
        );
      });
    });

    it('focuses the value input when matches regex is selected', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery='browser.name:""'
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'matches regex'}));

      await waitFor(() => {
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();
      });
    });

    it('does not mark an empty pattern invalid until the value is committed', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery='browser.name:""'
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'matches regex'}));

      expect(
        await screen.findByRole('row', {name: 'browser.name:////', hidden: true})
      ).toHaveAttribute('aria-invalid', 'false');

      await userEvent.keyboard('{Enter}');

      expect(screen.getByRole('row', {name: 'browser.name:////'})).toHaveAttribute(
        'aria-invalid',
        'true'
      );
    });

    it('shows slashes when the value is a non-empty regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://^a.*b//"
        />
      );

      const valueButton = await screen.findByRole('button', {
        name: 'Edit value for filter: browser.name',
      });

      expect(within(valueButton).getAllByText('/')).toHaveLength(2);
      expect(within(valueButton).getByText('^a.*b')).toBeInTheDocument();
    });

    it('shows slashes when the value is an empty regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name:////"
        />
      );

      const valueButton = await screen.findByRole('button', {
        name: 'Edit value for filter: browser.name',
      });

      expect(within(valueButton).getAllByText('/')).toHaveLength(2);
    });

    it('keeps slashes around the input while editing a regex value', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://^a.*b//"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      expect(
        within(screen.getByTestId('filter-value-editing')).getAllByText('/')
      ).toHaveLength(2);
      expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveValue(
        '^a.*b'
      );
    });

    it('keeps the input focused when a slash is clicked while editing', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://^a.*b//"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.click(
        within(screen.getByTestId('filter-value-editing')).getAllByText('/')[1]!
      );

      expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();
      expect(mockOnChange).not.toHaveBeenCalled();
    });

    it('offers the regex operators for an array membership filter', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="csv_headers[*]:foo"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        await screen.findByRole('button', {
          name: 'Edit operator for filter: csv_headers[*]',
        })
      );
      expect(screen.getByRole('option', {name: 'includes'})).toBeInTheDocument();
      await userEvent.click(screen.getByRole('option', {name: 'matches regex'}));
      await userEvent.keyboard('{Enter}');

      expect(
        within(
          screen.getByRole('button', {name: 'Edit operator for filter: csv_headers[*]'})
        ).getByText('matches regex')
      ).toBeInTheDocument();
      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'csv_headers[*]://foo//',
          expect.anything()
        );
      });
    });

    it('labels an existing array membership regex filter as matches regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="csv_headers[*]://^a.*b//"
        />
      );

      expect(
        within(
          await screen.findByRole('button', {
            name: 'Edit operator for filter: csv_headers[*]',
          })
        ).getByText('matches regex')
      ).toBeInTheDocument();
    });

    it('labels a negated array membership regex filter as does not match regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="!csv_headers[*]://^a.*b//"
        />
      );

      expect(
        within(
          await screen.findByRole('button', {
            name: 'Edit operator for filter: csv_headers[*]',
          })
        ).getByText('does not match regex')
      ).toBeInTheDocument();
    });

    it('negates the filter when does not match regex is selected', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name:firefox"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: browser.name'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'does not match regex'}));
      await userEvent.keyboard('{Enter}');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          '!browser.name://firefox//',
          expect.anything()
        );
      });
    });

    it('commits a typed pattern without escaping, quoting, or splitting it', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://firefox//"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.keyboard('{Control>}a{/Control}[[0-9], .*foo{{1,2} "x"{enter}');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name://[0-9], .*foo{1,2} "x"//',
          expect.anything()
        );
      });
    });

    it('displays the pattern in the filter when the operator is matches regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://fire.*fox//"
        />
      );

      expect(
        within(
          await screen.findByRole('row', {name: 'browser.name://fire.*fox//'})
        ).getByText('fire.*fox')
      ).toBeInTheDocument();
    });

    it('displays the pattern over the input when editing a regex value', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://fire.*fox//"
        />
      );
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      expect(
        await screen.findByRole('combobox', {name: 'Edit filter value'})
      ).toHaveValue('fire.*fox');
      expect(
        screen.getByText('fire.*fox', {selector: '[aria-hidden="true"] *'})
      ).toBeInTheDocument();
    });
  });

  describe('regex pattern validation', () => {
    it('marks a pattern that RE2 rejects invalid once the engine loads', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://(?=a)b//"
        />
      );

      await waitFor(() => {
        expect(
          screen.getByRole('row', {name: 'browser.name://(?=a)b//'})
        ).toHaveAttribute('aria-invalid', 'true');
      });

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{ArrowLeft}');

      expect(
        await screen.findByText(
          'Invalid regex (RE2 syntax): invalid or unsupported Perl syntax'
        )
      ).toBeInTheDocument();
    });

    it('does not mark valid RE2 patterns as invalid', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://^a.*b//"
        />
      );

      expect(
        await screen.findByRole('row', {name: 'browser.name://^a.*b//'})
      ).toHaveAttribute('aria-invalid', 'false');
    });

    it('does not mark a pattern invalid when regex operators are disabled', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} initialQuery="browser.name://(?=a)b//" />
      );

      expect(
        await screen.findByRole('row', {name: 'browser.name://(?=a)b//'})
      ).toHaveAttribute('aria-invalid', 'false');
    });
  });

  describe('regex operators with an early delimiter', () => {
    it('does not commit a pattern that the closing delimiter would cut short', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name://firefox//"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.keyboard('{Control>}a{/Control}a// b{enter}');

      expect(mockOnChange).not.toHaveBeenCalled();
    });
  });

  describe('async filter keys (getTagKeys)', () => {
    const asyncTags = [
      {key: 'async_tag_one', name: 'Async Tag One', kind: FieldKind.TAG},
      {key: 'async_tag_two', name: 'Async Tag Two', kind: FieldKind.TAG},
    ];

    it('displays async keys in the filter key dropdown', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue(asyncTags);
      render(<SearchQueryBuilder {...defaultProps} getTagKeys={mockGetTagKeys} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('async');

      expect(
        await screen.findByRole('option', {name: 'async_tag_one'})
      ).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'async_tag_two'})).toBeInTheDocument();
    });

    it('deduplicates async keys that overlap with static keys', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue([
        {key: FieldKey.BROWSER_NAME, name: 'Browser Name', kind: FieldKind.FIELD},
        {key: 'novel_async_key', name: 'Novel Async Key', kind: FieldKind.TAG},
      ]);
      render(<SearchQueryBuilder {...defaultProps} getTagKeys={mockGetTagKeys} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('brow');

      // browser.name should appear only once despite being in both static and async keys
      await waitFor(() => {
        expect(screen.getAllByRole('option', {name: 'browser.name'})).toHaveLength(1);
      });
    });

    it('can select an async-only key to create a filter token', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue(asyncTags);
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          getTagKeys={mockGetTagKeys}
          onChange={mockOnChange}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('async');

      await userEvent.click(await screen.findByRole('option', {name: 'async_tag_one'}));

      expect(await screen.findByRole('row', {name: /async_tag_one/})).toBeInTheDocument();
    });

    it('uses async key metadata to create measurement filters', async () => {
      const mockGetTagKeys = jest
        .fn()
        .mockResolvedValue([
          {
            key: 'some.attribute.value',
            name: 'some.attribute.value',
            kind: FieldKind.MEASUREMENT,
          },
        ]);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          fieldDefinitionGetter={(key, options) =>
            getFieldDefinition(key, 'span', options?.kind)
          }
          getTagKeys={mockGetTagKeys}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('some.attribute');
      await userEvent.click(
        await screen.findByRole('option', {name: 'some.attribute.value'})
      );

      expect(
        await screen.findByRole('row', {name: 'some.attribute.value:>100'})
      ).toBeInTheDocument();
    });

    it('scopes in-flight async key responses to the active registry query key', async () => {
      const staleRequest = makeDeferred<typeof asyncTags>();
      const staleGetTagKeys = jest.fn(() => staleRequest.promise);
      const currentGetTagKeys = jest.fn().mockResolvedValue([]);

      const {rerender} = render(
        <SearchQueryBuilder
          {...defaultProps}
          asyncFilterKeyRegistryQueryKey={['filter-key-registry', 'old-scope']}
          getTagKeys={staleGetTagKeys}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('async');

      await waitFor(() => {
        expect(staleGetTagKeys).toHaveBeenCalledWith('async');
      });

      rerender(
        <SearchQueryBuilder
          {...defaultProps}
          asyncFilterKeyRegistryQueryKey={['filter-key-registry', 'new-scope']}
          getTagKeys={currentGetTagKeys}
        />
      );

      await waitFor(() => {
        expect(currentGetTagKeys).toHaveBeenCalledWith('async');
      });

      await act(async () => {
        staleRequest.resolve(asyncTags);
        await staleRequest.promise;
      });

      expect(
        screen.queryByRole('option', {name: 'async_tag_one'})
      ).not.toBeInTheDocument();
      expect(
        screen.queryByRole('option', {name: 'async_tag_two'})
      ).not.toBeInTheDocument();
    });

    it('normalizes typed pretty tag keys using loaded async explicit keys', async () => {
      const mockGetTagKeys = jest
        .fn()
        .mockResolvedValue([{key: 'tags[foo,string]', name: 'foo', kind: FieldKind.TAG}]);
      render(<SearchQueryBuilder {...defaultProps} getTagKeys={mockGetTagKeys} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('foo');
      expect(await screen.findByRole('option', {name: 'foo'})).toBeInTheDocument();
      await userEvent.keyboard(':');

      expect(
        await screen.findByRole('row', {
          name: `tags[foo,string]:${WildcardOperators.CONTAINS}""`,
        })
      ).toBeInTheDocument();
    });

    it('shows async keys when editing an existing filter key', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue(asyncTags);
      render(
        <SearchQueryBuilder
          {...defaultProps}
          getTagKeys={mockGetTagKeys}
          initialQuery="browser.name:Firefox"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit key for filter: browser.name'})
      );

      const input = screen.getByRole('combobox', {name: 'Edit filter key'});
      await userEvent.clear(input);
      await userEvent.type(input, 'async');

      expect(
        await screen.findByRole('option', {name: 'async_tag_one'})
      ).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'async_tag_two'})).toBeInTheDocument();
    });

    it('calls getTagKeys with the current search input', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue([]);
      render(<SearchQueryBuilder {...defaultProps} getTagKeys={mockGetTagKeys} />);

      await userEvent.click(getLastInput());
      await userEvent.keyboard('some_query');

      await waitFor(() => {
        expect(mockGetTagKeys).toHaveBeenCalledWith('some_query');
      });
    });

    it('uses getTagKeys for has value suggestions and deduplicates static keys', async () => {
      const mockGetTagKeys = jest.fn().mockResolvedValue([
        {key: 'custom_tag_name', name: 'Custom Tag Name', kind: FieldKind.TAG},
        {key: 'async_tag_one', name: 'Async Tag One', kind: FieldKind.TAG},
      ]);
      const mockGetTagValues = jest.fn().mockResolvedValue([]);

      render(
        <SearchQueryBuilder
          {...defaultProps}
          getTagKeys={mockGetTagKeys}
          getTagValues={mockGetTagValues}
          initialQuery="has:custom_tag_name"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      );
      const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
      await userEvent.clear(input);
      await userEvent.type(input, 'tag');

      await waitFor(() => {
        expect(mockGetTagKeys).toHaveBeenCalledWith('tag');
      });

      expect(
        await screen.findByRole('option', {name: 'async_tag_one'})
      ).toBeInTheDocument();
      expect(screen.getAllByRole('option', {name: 'custom_tag_name'})).toHaveLength(1);
      expect(mockGetTagValues).not.toHaveBeenCalled();
    });

    it('saves the selected async has suggestion as the returned key', async () => {
      const mockGetTagKeys = jest
        .fn()
        .mockResolvedValue([
          {key: 'async_tag_one', name: 'Async Tag One', kind: FieldKind.TAG},
        ]);
      const mockOnChange = jest.fn();

      render(
        <SearchQueryBuilder
          {...defaultProps}
          getTagKeys={mockGetTagKeys}
          initialQuery="has:custom_tag_name"
          onChange={mockOnChange}
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: has'})
      );
      const input = await screen.findByRole('combobox', {name: 'Edit filter value'});
      await userEvent.clear(input);
      await userEvent.type(input, 'async');
      await userEvent.click(await screen.findByRole('option', {name: 'async_tag_one'}));

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenLastCalledWith(
          'has:async_tag_one',
          expect.anything()
        );
      });
    });
  });
});
