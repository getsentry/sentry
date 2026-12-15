/**
 * SearchQueryBuilder tests for editing a query by typing: creating new tokens,
 * keyboard navigation and deletion, and editing token values.
 */

import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {SearchQueryBuilder} from 'sentry/components/searchQueryBuilder';
import {WildcardOperators} from 'sentry/components/searchSyntax/parser';
import {FieldKey, FieldKind, getFieldDefinition} from 'sentry/utils/fields';

import {
  defaultProps,
  FILTER_KEYS,
  getLastInput,
  prepareSearchQueryBuilderTest,
  numberOperatorConversionOrganization,
} from './testUtils';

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

    it('removes both parens when backspacing the closing paren after a filter', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:firefox (custom_tag_name:123)"
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('{backspace}{backspace}');

      expect(mockOnChange).toHaveBeenLastCalledWith(
        'browser.name:firefox custom_tag_name:123',
        expect.anything()
      );
      expect(getLastInput()).toHaveFocus();
    });

    it.each([
      ['Backspace', '{backspace}'],
      ['Space', ' '],
    ])(
      'removes enclosing parens when pressing %s over the only selected filter inside them',
      async (_keyName, key) => {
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
        await userEvent.keyboard(key);

        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:firefox',
          expect.anything()
        );
      }
    );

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
    it('skips hidden value suggestions when navigating with the keyboard', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="browser.name:" />);
      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.keyboard('fir');

      const firefox = await screen.findByRole('option', {name: 'Firefox'});
      expect(screen.queryByRole('option', {name: 'Edge'})).not.toBeInTheDocument();

      await userEvent.keyboard('{ArrowUp}');
      expect(screen.getByRole('combobox', {name: 'Edit filter value'})).toHaveAttribute(
        'aria-activedescendant',
        firefox.id
      );
      await userEvent.keyboard('{Enter}');
      expect(
        await screen.findByRole('row', {name: 'browser.name:Firefox'})
      ).toBeInTheDocument();
    });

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

    it('removes a middle value when its chip edit is cleared and confirmed', async () => {
      const mockOnChange = jest.fn();
      render(
        <SearchQueryBuilder
          {...defaultProps}
          onChange={mockOnChange}
          initialQuery="browser.name:[Firefox,custom,Chrome]"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      await userEvent.click(
        await screen.findByRole('button', {name: 'Edit value: custom'})
      );

      await userEvent.clear(screen.getByRole('combobox', {name: 'Edit filter value'}));
      await userEvent.keyboard('{Enter}');

      await waitFor(() => {
        expect(mockOnChange).toHaveBeenCalledWith(
          'browser.name:[Firefox,Chrome]',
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

    it('keeps every value chip button in the tab order', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          initialQuery="browser.name:[Firefox,Chrome]"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );

      for (const name of ['Edit value: Firefox', 'Edit value: Chrome']) {
        expect(screen.getByRole('button', {name})).not.toHaveAttribute('tabindex');
      }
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
});
