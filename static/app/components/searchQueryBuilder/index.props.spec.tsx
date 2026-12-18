/**
 * SearchQueryBuilder tests for optional props that change behavior, such as
 * the disallow* flags, invalid filter keys and messages, autofocus, explicitly
 * typed tags, suggestions, case sensitivity, replaceRawSearchKeys,
 * allowCrossAttribute, Ask Seer, field definitions, and async filter keys.
 */

import {Fragment} from 'react';
import {mutationOptions, QueryClientProvider} from '@tanstack/react-query';

import {makeTestQueryClient} from 'sentry-test/queryClient';
import {
  act,
  render,
  screen,
  userEvent,
  waitFor,
  within,
} from 'sentry-test/reactTestingLibrary';

import {toast} from '@sentry/scraps/toast';

import {
  SearchQueryBuilder,
  type SearchQueryBuilderProps,
} from 'sentry/components/searchQueryBuilder';
import {InvalidReason} from 'sentry/components/searchSyntax/parser';
import {TermOperator} from 'sentry/components/searchSyntax/tokens';
import {WildcardOperators} from 'sentry/components/searchSyntax/wildcardOperators';
import {SavedSearchType, type TagCollection} from 'sentry/types/group';
import * as analytics from 'sentry/utils/analytics';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {getFieldDefinition} from 'sentry/utils/fields';
import {FieldKey} from 'sentry/utils/fields/fieldKey';
import {FieldKind, FieldValueType} from 'sentry/utils/fields/types';
import {fetchMutation} from 'sentry/utils/queryClient';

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
  defaultProps,
  getLastInput,
  makeDeferred,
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

  describe('cross-attribute key', () => {
    it('creates a * filter from free text on commit when allowCrossAttribute is set', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowCrossAttribute
          initialQuery=""
          replaceRawSearchKeys={['*']}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('randomValue{Enter}');

      expect(
        screen.getByRole('row', {name: `*:${WildcardOperators.CONTAINS}randomValue`})
      ).toBeInTheDocument();
      expect(
        screen.getByRole('button', {name: 'Edit key for filter: *'})
      ).toBeInTheDocument();
    });

    it('keeps a free text value that starts with an operator literal when committing it as a * filter', async () => {
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowCrossAttribute
          initialQuery=""
          replaceRawSearchKeys={['*']}
        />
      );

      await userEvent.click(getLastInput());
      await userEvent.keyboard('>5{Enter}');

      expect(
        screen.getByRole('row', {name: `*:${WildcardOperators.CONTAINS}>5`})
      ).not.toHaveAttribute('aria-invalid', 'true');
    });

    it('renders a * filter whose value starts with an operator as a valid chip', async () => {
      render(
        <SearchQueryBuilder {...defaultProps} allowCrossAttribute initialQuery="*:>5" />
      );

      expect(await screen.findByRole('row', {name: '*:>5'})).not.toHaveAttribute(
        'aria-invalid',
        'true'
      );
      expect(
        screen.getByRole('button', {name: 'Edit value for filter: *'})
      ).toHaveTextContent('>5');
    });

    it('does not fetch values when editing a * filter', async () => {
      const getTagValues = jest.fn(() => Promise.resolve([]));
      render(
        <SearchQueryBuilder
          {...defaultProps}
          allowCrossAttribute
          getTagValues={getTagValues}
          initialQuery="*:foo"
        />
      );

      await userEvent.click(
        screen.getByRole('button', {name: 'Edit value for filter: *'})
      );

      expect(
        await screen.findByRole('combobox', {name: 'Edit filter value'})
      ).toBeInTheDocument();
      expect(getTagValues).not.toHaveBeenCalled();
    });

    it('does not parse * as a filter key when allowCrossAttribute is not set', async () => {
      render(<SearchQueryBuilder {...defaultProps} initialQuery="*:foo" />);

      expect(await screen.findByRole('row', {name: '*:foo'})).toBeInTheDocument();
      expect(
        screen.queryByRole('button', {name: 'Edit key for filter: *'})
      ).not.toBeInTheDocument();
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

  describe('async filter keys (getTagKeys)', () => {
    const asyncTags = [
      {key: 'async_tag_one', name: 'Async Tag One', kind: FieldKind.TAG},
      {key: 'async_tag_two', name: 'Async Tag Two', kind: FieldKind.TAG},
    ];

    it('fetches keys only for the trailing input and the focused gap', async () => {
      const queryClient = makeTestQueryClient();
      const getTagKeys = jest.fn().mockResolvedValue([]);
      render(
        <QueryClientProvider client={queryClient}>
          <SearchQueryBuilder
            {...defaultProps}
            getTagKeys={getTagKeys}
            initialQuery="foo is:unresolved brow assigned:me"
          />
        </QueryClientProvider>
      );

      expect(getTagKeys).toHaveBeenCalledWith('');
      expect(getTagKeys).not.toHaveBeenCalledWith('foo');
      expect(getTagKeys).not.toHaveBeenCalledWith('brow');

      await userEvent.click(screen.getByDisplayValue('brow'));

      expect(getTagKeys).toHaveBeenCalledWith('brow');
      expect(getTagKeys).not.toHaveBeenCalledWith('foo');
      expect(
        await screen.findByRole('option', {name: 'browser.name'})
      ).toBeInTheDocument();

      await userEvent.click(document.body);
      getTagKeys.mockClear();
      await act(() => queryClient.refetchQueries({type: 'active'}));

      expect(getTagKeys).toHaveBeenCalledWith('');
      expect(getTagKeys).not.toHaveBeenCalledWith('brow');
    });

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
