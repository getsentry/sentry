/**
 * SearchQueryBuilder tests for the component shell: rendering, portals,
 * callbacks, the actions menu, the disabled and plain text modes, the filter
 * key menu, mouse interactions, and filter key suggestions.
 *
 * Tests for typing and keyboard editing are in index.editing.spec.tsx, tests
 * for individual filter types and operators are in index.filterTypes.spec.tsx,
 * and tests for optional props are in index.props.spec.tsx.
 */

import {Fragment, useLayoutEffect, useState} from 'react';

import {
  act,
  fireEvent,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {GlobalModal} from '@sentry/scraps/modal';

import {CommandPaletteHotkeys} from 'sentry/components/commandPalette/ui/commandPaletteStateContext';
import {
  SearchQueryBuilder,
  type SearchQueryBuilderProps,
} from 'sentry/components/searchQueryBuilder';
import {SavedSearchType, type TagCollection} from 'sentry/types/group';
import {FieldKind, getFieldDefinition} from 'sentry/utils/fields';

import {SearchQueryBuilderProvider} from './context';
import {
  defaultProps,
  FILTER_KEYS,
  getLastInput,
  prepareSearchQueryBuilderTest,
} from './testUtils';
import {QueryInterfaceType, type FieldDefinitionGetter} from './types';

jest.mock('@tanstack/react-pacer', () => ({
  ...jest.requireActual('@tanstack/react-pacer'),
  useDebouncedValue: <T,>(value: T) => [value] as const,
}));

describe('SearchQueryBuilder', () => {
  beforeEach(() => {
    prepareSearchQueryBuilderTest();
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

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

    it('does not render a severity indicator next to example patterns when the severity value is a regex', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          filterKeys={severityFilterKeys}
          initialQuery='severity:""'
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit operator for filter: severity'})
      );
      await userEvent.click(screen.getByRole('option', {name: 'matches regex'}));

      const option = await screen.findByRole('option', {name: 'UUID'});
      expect(within(option).queryByTestId('severity-indicator')).not.toBeInTheDocument();
    });
  });

  describe('rendering search query builder', () => {
    it('offers suggestions when focusing a gap between filters without sections', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="is:unresolved assigned:me"
          filterKeySections={[]}
        />
      );

      const inputs = screen.getAllByRole('combobox', {name: 'Add a search term'});
      await userEvent.click(inputs[1]!);
      await userEvent.click(await screen.findByRole('option', {name: 'browser.name'}));
      await userEvent.click(await screen.findByRole('option', {name: 'Chrome'}));

      expect(
        await screen.findByRole('row', {name: 'browser.name:Chrome'})
      ).toBeInTheDocument();
    });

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
      it('links the RE2 syntax hint to the regex search docs when editing a regex value', async () => {
        render(
          <SearchQueryBuilder
            {...defaultProps}
            allowRegexOperators
            initialQuery="browser.name://firefox//"
          />
        );

        await userEvent.click(
          screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
        );
        const link = await screen.findByRole('link', {name: 'RE2 syntax'});
        await userEvent.pointer({keys: '[MouseLeft>]', target: link});

        expect(link).toHaveAttribute(
          'href',
          'https://docs.sentry.io/concepts/search/#regular-expressions-logs-only'
        );
        expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveFocus();
        expect(
          screen.getByText(/Patterns match anywhere in the value/)
        ).toBeInTheDocument();
      });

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

      expect(
        await screen.findByRole('combobox', {name: 'Add a search term'})
      ).toHaveValue('');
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

    it.each([
      [
        'Backspace',
        'browser.name:firefox (custom_tag_name:123) browser.name:chrome',
        3,
        'browser.name:chrome',
      ],
      [
        'Delete',
        'browser.name:firefox (custom_tag_name:123) browser.name:chrome',
        2,
        'browser.name:firefox',
      ],
      [
        'Backspace',
        '(browser.name:firefox (custom_tag_name:123) browser.name:chrome)',
        3,
        'custom_tag_name:123 browser.name:chrome',
      ],
    ])(
      'removes the matching paren of each deleted paren with Ctrl+%s in %s',
      async (key, initialQuery, inputIndex, expectedQuery) => {
        const mockOnChange = jest.fn();
        render(
          <SearchQueryBuilder
            {...defaultProps}
            onChange={mockOnChange}
            initialQuery={initialQuery}
          />
        );

        await userEvent.click(
          screen.getAllByRole('combobox', {name: 'Add a search term'})[inputIndex]!
        );
        await userEvent.keyboard(`{Control>}{${key}}{/Control}`);

        await waitFor(() => {
          expect(mockOnChange).toHaveBeenCalledWith(expectedQuery, expect.anything());
        });
      }
    );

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
      expect(screen.getByText('Sentry Attribute')).toBeInTheDocument();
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
      expect(screen.queryByText('Sentry Attribute')).not.toBeInTheDocument();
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
      expect(screen.queryByText('Sentry Attribute')).not.toBeInTheDocument();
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

  describe('filter key suggestions', () => {
    it('can search for and select a key beyond the visible sections with the keyboard', async () => {
      const keys = Array.from({length: 101}, (_, index) => 'field.' + index);
      const filterKeys = Object.fromEntries(
        keys.map(key => [key, {key, name: key, kind: FieldKind.TAG}])
      );
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={filterKeys}
          filterKeySections={[
            {label: 'First', value: 'first', children: keys.slice(0, 50)},
            {label: 'Second', value: 'second', children: keys.slice(50)},
          ]}
        />
      );

      await userEvent.click(getLastInput());
      expect(
        await screen.findByText('Use search to find more options…')
      ).toBeInTheDocument();
      expect(screen.getByRole('option', {name: 'field.99'})).toBeInTheDocument();
      expect(screen.queryByRole('option', {name: 'field.100'})).not.toBeInTheDocument();

      await userEvent.keyboard('field.');
      await waitFor(() => expect(screen.getAllByRole('option')).toHaveLength(8));
      await userEvent.keyboard('100');
      expect(await screen.findByRole('option', {name: 'field.100'})).toBeInTheDocument();
      await userEvent.keyboard('{ArrowDown}{Enter}');
      expect(await screen.findByRole('row', {name: /field\.100:/})).toBeInTheDocument();
    });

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

    it('promotes a key below the search result limit before trimming the menu', async () => {
      const keys = Array.from({length: 12}, (_, index) => 'custom.field.' + index);
      const filterKeys = Object.fromEntries(
        keys.map(key => [key, {key, name: key, kind: FieldKind.TAG}])
      );
      render(
        <SearchQueryBuilder
          {...defaultProps}
          filterKeys={filterKeys}
          filterKeySections={[]}
          prioritizedFilterKeys={['custom.field.11']}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('custom');
      const options = await screen.findAllByRole('option');
      expect(options).toHaveLength(8);
      expect(options[0]).toHaveAccessibleName('custom.field.11');
      expect(options[1]).toHaveAccessibleName('custom.field.0');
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
});
