/**
 * SearchQueryBuilder tests for how each filter type and operator is parsed,
 * displayed, and edited: is, has, string, numeric, duration, size, percentage,
 * currency, date, device, and aggregate filters, plus wildcard and regex
 * operators and regex validation.
 */

import {type ComponentProps} from 'react';

import {
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';
import {textWithMarkupMatcher} from 'sentry-test/utils';

import {
  SearchQueryBuilder,
  type SearchQueryBuilderProps,
} from 'sentry/components/searchQueryBuilder';
import {WildcardOperators} from 'sentry/components/searchSyntax/parser';
import {type TagCollection} from 'sentry/types/group';
import * as analytics from 'sentry/utils/analytics';
import {
  FieldKey,
  FieldKind,
  FieldValueType,
  getFieldDefinition,
} from 'sentry/utils/fields';

import {defaultProps, getLastInput, prepareSearchQueryBuilderTest} from './testUtils';
import {type FieldDefinitionGetter} from './types';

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
        expect(screen.getByText('Sentry Attribute')).toBeInTheDocument();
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
        expect(screen.getByText('Sentry Attribute')).toBeInTheDocument();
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

      describe('filter-first conditional aggregates', () => {
        const conditionalGetFieldDefinition: FieldDefinitionGetter = (key, options) => {
          if (key === 'p95_if') {
            return {
              desc: 'p95_if() description',
              kind: FieldKind.FUNCTION,
              valueType: null,
              parameterDependentValueType: parameters => {
                const column = parameters[1];
                const fieldDef = column ? getFieldDefinition(column) : null;
                return fieldDef?.valueType ?? FieldValueType.NUMBER;
              },
              parameters: [
                {
                  name: 'filter',
                  kind: 'value' as const,
                  dataType: FieldValueType.STRING,
                  defaultValue: '``',
                  required: true,
                },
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
          if (key !== 'count_if') {
            return aggregateGetFieldDefinition(key, options);
          }
          return {
            desc: 'count_if() description',
            kind: FieldKind.FUNCTION,
            valueType: FieldValueType.INTEGER,
            parameters: [
              {
                name: 'filter',
                kind: 'value' as const,
                dataType: FieldValueType.STRING,
                defaultValue: '``',
                required: true,
              },
              {
                name: 'column',
                kind: 'column' as const,
                columnTypes: [FieldValueType.DURATION],
                defaultValue: 'transaction.duration',
                defaultLabel: 'transactions',
                required: false,
              },
            ],
          };
        };

        const conditionalDefaultProps: SearchQueryBuilderProps = {
          ...aggregateDefaultProps,
          fieldDefinitionGetter: conditionalGetFieldDefinition,
        };

        it('adds the aggregate with an empty filter and one input per argument', async () => {
          render(<SearchQueryBuilder {...conditionalDefaultProps} />);
          await userEvent.click(getLastInput());
          await userEvent.click(screen.getByRole('option', {name: 'count_if(...)'}));

          expect(
            await screen.findByRole('row', {
              name: 'count_if(``,transaction.duration):>100',
            })
          ).toBeInTheDocument();

          // Like the equation builder, the filter and the column get separate inputs
          expect(
            await screen.findByRole('combobox', {name: 'Add a filter'})
          ).toHaveFocus();
          expect(screen.getByPlaceholderText('transactions')).toHaveAccessibleName(
            'Select an attribute'
          );
          // The suggestions menu is the only overlay, as in the equation builder
          expect(screen.queryByText('count_if() description')).not.toBeInTheDocument();
        });

        it('shows the filter without backticks and the column default label', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(`timesSeen:5`,transaction.duration):>100"
            />
          );

          expect(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          ).toHaveTextContent('count_if(timesSeen:5,transactions)');
        });

        it('suggests filter keys and values for the filter argument', async () => {
          const getTagValues = jest.fn().mockResolvedValue(['foo']);
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              getTagValues={getTagValues}
              initialQuery="count_if(``,transaction.duration):>100"
            />
          );
          await userEvent.click(
            screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
          );
          const input = await screen.findByRole('combobox', {name: 'Add a filter'});

          // Aggregates are not valid filter keys
          expect(screen.queryByRole('option', {name: 'count:'})).not.toBeInTheDocument();

          await userEvent.click(await screen.findByRole('option', {name: 'timesSeen:'}));
          await waitFor(() => {
            expect(input).toHaveValue('timesSeen:');
          });

          await userEvent.click(await screen.findByRole('option', {name: 'foo'}));
          await waitFor(() => {
            expect(input).toHaveValue('timesSeen:foo');
          });
          expect(getTagValues).toHaveBeenCalledWith(
            expect.objectContaining({tag: expect.objectContaining({key: 'timesSeen'})})
          );

          await userEvent.click(document.body);

          expect(
            await screen.findByRole('row', {
              name: 'count_if(`timesSeen:foo`,transaction.duration):>100',
            })
          ).toBeInTheDocument();
        });

        it('moves from the filter to the column on enter, then commits', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(``,transaction.duration):>100"
            />
          );
          await userEvent.click(
            screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
          );
          await userEvent.keyboard('timesSeen:5 lastSeen:-24h{Enter}');

          expect(
            screen.getByRole('combobox', {name: 'Select an attribute'})
          ).toHaveFocus();
          await userEvent.keyboard('{Enter}');

          expect(
            await screen.findByRole('row', {
              name: 'count_if(`timesSeen:5 lastSeen:-24h`,transaction.duration):>100',
            })
          ).toBeInTheDocument();
        });

        it('focuses the value on enter when the arguments are unchanged', async () => {
          const onChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(`timesSeen:5`,transaction.duration):>100"
              onChange={onChange}
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          );
          await userEvent.keyboard('{Enter}{Enter}');

          expect(await screen.findByLabelText('Edit filter value')).toHaveFocus();
          expect(onChange).not.toHaveBeenCalled();
        });

        it('marks an empty filter invalid and keeps enter on it', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(``,transaction.duration):>100"
            />
          );

          expect(
            await screen.findByRole('row', {
              name: 'count_if(``,transaction.duration):>100',
            })
          ).toHaveAttribute('aria-invalid', 'true');

          await userEvent.click(
            screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
          );
          await userEvent.keyboard('{Enter}{Enter}');

          expect(screen.getByRole('combobox', {name: 'Add a filter'})).toHaveFocus();
        });

        it('keeps the threshold when only the filter changes', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="p95_if(`timesSeen:5`,transaction.duration):>500"
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: p95_if',
            })
          );
          await userEvent.keyboard('{Backspace}6');
          await userEvent.click(document.body);

          expect(
            await screen.findByRole('row', {
              name: 'p95_if(`timesSeen:6`,transaction.duration):>500',
            })
          ).toBeInTheDocument();
        });

        it('keeps backticks inside quoted filter values', async () => {
          const query = 'count_if(`message:"a `b` c"`,transaction.duration):>100';
          const onChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery={query}
              onChange={onChange}
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          );
          await userEvent.click(document.body);

          expect(await screen.findByRole('row', {name: query})).toBeInTheDocument();
          expect(onChange).not.toHaveBeenCalled();

          await userEvent.click(
            screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
          );
          await userEvent.keyboard('{End} timesSeen:5');
          await userEvent.click(document.body);

          expect(
            await screen.findByRole('row', {
              name: 'count_if(`message:"a `b` c" timesSeen:5`,transaction.duration):>100',
            })
          ).toBeInTheDocument();
        });

        it('keeps a typed column after moving back to the filter', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(`timesSeen:5`,transaction.duration):>100"
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          );
          await userEvent.click(
            screen.getByRole('combobox', {name: 'Select an attribute'})
          );
          await userEvent.keyboard('measurements.lcp');
          await userEvent.click(screen.getByRole('combobox', {name: 'Add a filter'}));
          await userEvent.click(document.body);

          expect(
            await screen.findByRole('row', {
              name: 'count_if(`timesSeen:5`,measurements.lcp):>100',
            })
          ).toBeInTheDocument();
        });

        it.each(['ArrowLeft', 'Backspace'])(
          'suggests and replaces the final clause when %s returns to the filter',
          async key => {
            render(
              <SearchQueryBuilder
                {...conditionalDefaultProps}
                initialQuery="count_if(`timesSeen:5 last`,transaction.duration):>100"
              />
            );
            await userEvent.click(
              screen.getByRole('button', {name: 'Edit parameters for filter: count_if'})
            );
            const filter = screen.getByRole('combobox', {name: 'Add a filter'});
            await userEvent.pointer({target: filter, keys: '[MouseLeft]', offset: 2});
            await userEvent.keyboard('{Enter}');
            const column = screen.getByRole('combobox', {name: 'Select an attribute'});
            expect(column).toHaveFocus();
            await userEvent.keyboard(`{${key}>}`);

            expect(filter).toHaveFocus();
            expect(filter).toHaveValue('timesSeen:5 last');
            expect(column).toHaveAttribute('aria-expanded', 'false');
            await userEvent.click(await screen.findByRole('option', {name: 'lastSeen:'}));
            expect(filter).toHaveValue('timesSeen:5 lastSeen:');
          }
        );

        it('finds the default column by its key', async () => {
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery="count_if(`timesSeen:5`,transaction.duration):>100"
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          );
          await userEvent.click(
            screen.getByRole('combobox', {name: 'Select an attribute'})
          );
          await userEvent.keyboard('transaction.duration');

          expect(
            await screen.findByRole('option', {name: 'transactions'})
          ).toBeInTheDocument();
        });

        it('discards edits on escape', async () => {
          const query = 'count_if(`timesSeen:5`,transaction.duration):>100';
          const onChange = jest.fn();
          render(
            <SearchQueryBuilder
              {...conditionalDefaultProps}
              initialQuery={query}
              onChange={onChange}
            />
          );
          await userEvent.click(
            await screen.findByRole('button', {
              name: 'Edit parameters for filter: count_if',
            })
          );
          await userEvent.keyboard(' lastSeen:-24h');
          await userEvent.click(
            screen.getByRole('combobox', {name: 'Select an attribute'})
          );
          await userEvent.keyboard('measurements.lcp{Escape}');

          expect(await screen.findByRole('row', {name: query})).toBeInTheDocument();
          expect(onChange).not.toHaveBeenCalled();
        });
      });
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

    it('renders the regex value list outside the scrolling value row', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowRegexOperators
          initialQuery="browser.name:////"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: browser.name'})
      );
      const listbox = await screen.findByRole('listbox');

      expect(screen.getByTestId('filter-value-editing')).not.toContainElement(listbox);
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
});
