import {useMemo} from 'react';

import {Chip} from '@sentry/scraps/chip';
import {Container, Flex, type FlexProps} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {
  FilterType,
  Token,
  type ParseResultToken,
  type TokenResult,
} from 'sentry/components/searchSyntax/parser';
import {getKeyLabel} from 'sentry/components/searchSyntax/utils';
import type {TagCollection} from 'sentry/types/group';
import {getFieldDefinition as defaultGetFieldDefinition} from 'sentry/utils/fields';

import {AggregateKeyVisual} from './tokens/filter/aggregateKeyVisual';
import {FilterValueText} from './tokens/filter/filterValueText';
import {getOperatorInfo} from './tokens/filter/getOperatorInfo';
import {isAggregateFilterToken} from './tokens/filter/utils';
import {SearchQueryBuilderParenIcon} from './tokens/paren';
import {SearchQueryBuilderProvider, useSearchQueryBuilderConfig} from './context';
import type {FieldDefinitionGetter} from './types';
import {parseQueryBuilderValue} from './utils';

export type FormattedQueryProps = {
  query: string;
  className?: string;
  fieldDefinitionGetter?: FieldDefinitionGetter;
  filterKeyAliases?: TagCollection;
  filterKeys?: TagCollection;
  getFilterTokenWarning?: (key: string) => React.ReactNode;
};

type ProvidedFormattedQueryProps = FormattedQueryProps & {
  allowCrossAttribute?: boolean;
  allowRegexOperators?: boolean;
};

type TokenProps = {token: ParseResultToken};

const EMPTY_FILTER_KEYS: TagCollection = {};
const defaultFieldDefinitionGetter: FieldDefinitionGetter = key =>
  defaultGetFieldDefinition(key);

function FilterKey({token}: {token: TokenResult<Token.FILTER>}) {
  if (token.filter === FilterType.IS || token.filter === FilterType.HAS) {
    return null;
  }

  return (
    <Chip.Property>
      {isAggregateFilterToken(token) ? (
        <AggregateKeyVisual token={token} />
      ) : (
        getKeyLabel(token.key)
      )}
    </Chip.Property>
  );
}

function Filter({token}: {token: TokenResult<Token.FILTER>}) {
  const {getFieldDefinition} = useSearchQueryBuilderConfig();
  const label = useMemo(
    () =>
      getOperatorInfo({
        filterToken: token,
        fieldDefinition: getFieldDefinition(token.key.text),
      }).label,
    [token, getFieldDefinition]
  );

  return (
    <Chip.Root readonly size="sm" aria-label={token.text}>
      {/* The spaces don't affect the flex layout, but keep the text readable when copied
          or read as an option's content. */}
      <FilterKey token={token} /> <Chip.Operator>{label}</Chip.Operator>{' '}
      <Chip.Value ellipsis variant="accent">
        <Container maxWidth="300px">
          <FilterValueText token={token} />
        </Container>
      </Chip.Value>
    </Chip.Root>
  );
}

function BooleanToken({token}: {token: TokenResult<Token.LOGIC_BOOLEAN>}) {
  const label = token.text.toUpperCase();
  return <Chip size="sm" value={label} aria-label={label} />;
}

function QueryToken({token}: TokenProps) {
  switch (token.type) {
    case Token.FILTER:
      return <Filter token={token} />;
    case Token.FREE_TEXT:
      if (token.value.trim()) {
        return <Text as="span">{token.value.trim()}</Text>;
      }
      return null;
    case Token.L_PAREN:
    case Token.R_PAREN:
      return (
        <Paren>
          <SearchQueryBuilderParenIcon token={token} />
        </Paren>
      );
    case Token.LOGIC_BOOLEAN:
      return <BooleanToken token={token} />;
    default:
      return null;
  }
}

/**
 * Renders a formatted query string similar to how it appears in the search bar,
 * but without all the interactivity.
 *
 * Accepts `filterKeys` and `fieldDefinitionGetter`, but is only necessary for
 * rendering some filter types such as dates.
 */
export function FormattedQuery({
  className,
  query,
  fieldDefinitionGetter = defaultFieldDefinitionGetter,
  filterKeys = EMPTY_FILTER_KEYS,
  filterKeyAliases = EMPTY_FILTER_KEYS,
}: FormattedQueryProps) {
  const {allowCrossAttribute, allowRegexOperators} = useSearchQueryBuilderConfig();
  const parsedQuery = useMemo(() => {
    return parseQueryBuilderValue(query, fieldDefinitionGetter, {
      allowCrossAttribute,
      allowRegexOperators,
      filterKeys,
      filterKeyAliases,
    });
  }, [
    allowCrossAttribute,
    allowRegexOperators,
    fieldDefinitionGetter,
    filterKeys,
    query,
    filterKeyAliases,
  ]);

  if (!parsedQuery) {
    return <QueryWrapper className={className} />;
  }

  return (
    <QueryWrapper aria-label={query} className={className}>
      {parsedQuery.map((token: any, index: any) => {
        return <QueryToken key={index} token={token} />;
      })}
    </QueryWrapper>
  );
}

/**
 * Renders a formatted query string similar to how it appears in the search bar,
 * but without all the interactivity.
 *
 * Accepts `filterKeys` and `fieldDefinitionGetter`, but is only necessary for
 * rendering some filter types such as dates.
 *
 * Use this one if your component is not wrapped in a `SearchQueryBuilderProvider`.
 */
export function ProvidedFormattedQuery({
  allowCrossAttribute,
  allowRegexOperators,
  className,
  query,
  fieldDefinitionGetter = defaultFieldDefinitionGetter,
  filterKeys = EMPTY_FILTER_KEYS,
  filterKeyAliases = EMPTY_FILTER_KEYS,
  getFilterTokenWarning,
}: ProvidedFormattedQueryProps) {
  return (
    <SearchQueryBuilderProvider
      allowCrossAttribute={allowCrossAttribute}
      allowRegexOperators={allowRegexOperators}
      filterKeys={filterKeys}
      fieldDefinitionGetter={fieldDefinitionGetter}
      getTagValues={() => Promise.resolve([])}
      initialQuery={query}
      searchSource="formatted_query"
      getFilterTokenWarning={getFilterTokenWarning}
    >
      <FormattedQuery
        className={className}
        query={query}
        fieldDefinitionGetter={fieldDefinitionGetter}
        filterKeys={filterKeys}
        filterKeyAliases={filterKeyAliases}
      />
    </SearchQueryBuilderProvider>
  );
}

function QueryWrapper(props: FlexProps) {
  return <Flex {...props} align="center" wrap="wrap" gap="xs md" />;
}

export function FilterWrapper(props: FlexProps) {
  return (
    <Flex
      {...props}
      align="center"
      gap="xs"
      background="primary"
      padding="2xs xs"
      borderColor="secondary"
      radius="md"
      minHeight="24px"
      height="24px"
      maxWidth="100%"
      whiteSpace="nowrap"
      overflow="hidden"
    />
  );
}

function Paren({children}: {children: React.ReactNode}) {
  return (
    <Text variant="muted">
      {props => (
        <Flex {...props} align="center">
          {children}
        </Flex>
      )}
    </Text>
  );
}
