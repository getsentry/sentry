import {useTheme} from '@emotion/react';

import {Button, LinkButton} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {DropdownMenu} from '@sentry/scraps/dropdownMenu';
import {Container, Flex} from '@sentry/scraps/layout';
import type {LinkProps} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {LinkTabs} from '@sentry/scraps/tabs';

import {
  DatePageFilter,
  type DatePageFilterProps,
} from 'sentry/components/pageFilters/date/datePageFilter';
import {
  EnvironmentPageFilter,
  type EnvironmentPageFilterProps,
} from 'sentry/components/pageFilters/environment/environmentPageFilter';
import {PageFilterBar} from 'sentry/components/pageFilters/pageFilterBar';
import {
  ProjectPageFilter,
  type ProjectPageFilterProps,
} from 'sentry/components/pageFilters/project/projectPageFilter';
import {SearchBar} from 'sentry/components/searchBar';
import {
  SearchQueryBuilder,
  type SearchQueryBuilderProps,
} from 'sentry/components/searchQueryBuilder';
import {TOP_BAR_HEIGHT_CSS_VAR} from 'sentry/views/navigation/constants';

export interface CollectionFilters {
  date?: Pick<
    DatePageFilterProps,
    | 'defaultPeriod'
    | 'disabled'
    | 'disallowArbitraryRelativeRanges'
    | 'isOptionDisabled'
    | 'maxDateRange'
    | 'maxPickableDays'
    | 'resetParamsOnChange'
    | 'showAbsolute'
  >;
  environments?: Pick<EnvironmentPageFilterProps, 'disabled' | 'resetParamsOnChange'>;
  projects?: Pick<ProjectPageFilterProps, 'disabled' | 'resetParamsOnChange'>;
}

export type CollectionQueryConfig = Pick<
  SearchQueryBuilderProps,
  | 'disallowLogicalOperators'
  | 'disallowUnsupportedFilters'
  | 'fieldDefinitionGetter'
  | 'filterKeys'
  | 'filterKeySections'
  | 'getTagKeys'
  | 'getTagValues'
  | 'initialQuery'
  | 'recentSearches'
  | 'replaceRawSearchKeys'
  | 'searchSource'
> &
  Required<Pick<SearchQueryBuilderProps, 'onSearch' | 'placeholder'>>;

export type CollectionSearch =
  | {onSearch: (query: string) => void; placeholder: string; query: string; type: 'text'}
  | {config: CollectionQueryConfig; type: 'query'};

export interface CollectionSort {
  label: string;
  onChange: (value: string) => void;
  options: ReadonlyArray<{label: string; value: string}>;
  value: string;
}

type CollectionDestination = LinkProps['to'];

type CollectionMenuItem = {key: string; label: string; disabled?: boolean} & (
  | {to: CollectionDestination; onAction?: never}
  | {onAction: () => void; to?: never}
);

export type CollectionAction = {label: string; disabled?: boolean} & (
  | {to: CollectionDestination; type: 'link'}
  | {onPress: () => void; type: 'button'}
  | {items: readonly CollectionMenuItem[]; type: 'menu'}
);

export interface CollectionTabs<Key extends string = string> {
  activeKey: NoInfer<Key>;
  items: readonly [
    {key: Key; label: string; to: CollectionDestination},
    ...Array<{key: Key; label: string; to: CollectionDestination}>,
  ];
  type: 'links';
}

export interface CollectionHeaderProps<TabKey extends string = string> {
  /** An accessible name for the header region. */
  label: string;
  actions?: ReadonlyArray<CollectionAction & {id: string}>;
  filters?: CollectionFilters;
  primaryAction?: CollectionAction;
  search?: CollectionSearch;
  sort?: CollectionSort;
  /** Sticks just below the TopBar by default. */
  sticky?: boolean;
  tabs?: CollectionTabs<TabKey>;
}

function HeaderAction({
  action,
  variant,
}: {
  action: CollectionAction;
  variant: 'primary' | 'secondary';
}) {
  switch (action.type) {
    case 'link':
      return (
        <LinkButton disabled={action.disabled} to={action.to} variant={variant}>
          {action.label}
        </LinkButton>
      );
    case 'button':
      return (
        <Button disabled={action.disabled} onClick={action.onPress} variant={variant}>
          {action.label}
        </Button>
      );
    case 'menu':
      return (
        <DropdownMenu
          isDisabled={action.disabled}
          items={[...action.items]}
          position="bottom-end"
          trigger={triggerProps => (
            <OverlayTrigger.Button {...triggerProps} variant={variant}>
              {action.label}
            </OverlayTrigger.Button>
          )}
        />
      );
    default:
      return action satisfies never;
  }
}

export function CollectionHeader<TabKey extends string>({
  actions,
  filters,
  label,
  primaryAction,
  search,
  sort,
  sticky = true,
  tabs,
}: CollectionHeaderProps<TabKey>) {
  const theme = useTheme();
  const hasFilters = Boolean(filters?.projects || filters?.environments || filters?.date);
  const hasTrailingControls = Boolean(
    sort || actions?.length || (!tabs && primaryAction)
  );
  const hasControls = hasFilters || search || hasTrailingControls;

  if (!tabs && !hasControls) {
    return null;
  }

  return (
    <Container
      aria-label={label}
      background="primary"
      borderBottomColor="primary"
      containerType="inline-size"
      flexShrink={0}
      minWidth="0"
      position={sticky ? 'sticky' : undefined}
      role="region"
      style={sticky ? {zIndex: theme.zIndex.stickyHeader} : undefined}
      top={sticky ? `var(${TOP_BAR_HEIGHT_CSS_VAR}, 0px)` : undefined}
    >
      {tabs && (
        <Flex
          align="end"
          gap="md"
          padding="0 xl"
          wrap="wrap"
          borderBottomColor={hasControls ? 'primary' : undefined}
        >
          <Flex flex={{zero: '1 1 100%', md: '1 1 0%'}} minWidth="0">
            <LinkTabs aria-label={label} value={tabs.activeKey}>
              {({TabList}) => (
                <TabList>
                  {tabs.items.map(({key, label: tabLabel, to}) => (
                    <TabList.Item key={key} textValue={tabLabel} to={to}>
                      {tabLabel}
                    </TabList.Item>
                  ))}
                </TabList>
              )}
            </LinkTabs>
          </Flex>
          {primaryAction && (
            <Container marginLeft="auto" padding="0 0 sm">
              <HeaderAction action={primaryAction} variant="primary" />
            </Container>
          )}
        </Flex>
      )}
      {hasControls && (
        <Flex align="center" gap="md" minWidth="0" padding="md xl" wrap="wrap">
          {hasFilters && (
            <PageFilterBar condensed>
              {filters?.projects && <ProjectPageFilter {...filters.projects} />}
              {filters?.environments && (
                <EnvironmentPageFilter {...filters.environments} />
              )}
              {filters?.date && <DatePageFilter {...filters.date} />}
            </PageFilterBar>
          )}
          {search && (
            <Container flex="1 1 min(100%, 16rem)" minWidth="0">
              {search.type === 'query' ? (
                <SearchQueryBuilder {...search.config} />
              ) : (
                <SearchBar
                  aria-label={search.placeholder}
                  onSearch={search.onSearch}
                  placeholder={search.placeholder}
                  query={search.query}
                />
              )}
            </Container>
          )}
          {hasTrailingControls && (
            <Flex align="center" gap="md" justify="end" marginLeft="auto" wrap="wrap">
              {sort && (
                <CompactSelect
                  onChange={option => sort.onChange(option.value)}
                  options={[...sort.options]}
                  position="bottom-end"
                  trigger={triggerProps => (
                    <OverlayTrigger.Button {...triggerProps} prefix={sort.label} />
                  )}
                  value={sort.value}
                />
              )}
              {actions?.map(action => (
                <HeaderAction key={action.id} action={action} variant="secondary" />
              ))}
              {!tabs && primaryAction && (
                <HeaderAction action={primaryAction} variant="primary" />
              )}
            </Flex>
          )}
        </Flex>
      )}
    </Container>
  );
}
