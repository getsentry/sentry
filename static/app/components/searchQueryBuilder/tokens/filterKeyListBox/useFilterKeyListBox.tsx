import type React from 'react';
import {useCallback, useEffect, useMemo, useState} from 'react';
import type {ComboBoxState} from '@react-stately/combobox';

import {
  useSearchQueryBuilderConfig,
  useSearchQueryBuilderState,
} from 'sentry/components/searchQueryBuilder/context';
import type {CustomComboboxMenu} from 'sentry/components/searchQueryBuilder/tokens/combobox';
import {FilterKeyListBox} from 'sentry/components/searchQueryBuilder/tokens/filterKeyListBox';
import {itemIsSection} from 'sentry/components/searchQueryBuilder/tokens/utils';
import type {FieldDefinitionGetter} from 'sentry/components/searchQueryBuilder/types';
import type {RecentSearch, TagCollection} from 'sentry/types/group';
import {clamp} from 'sentry/utils/number/clamp';
import {usePrevious} from 'sentry/utils/usePrevious';

import type {FilterKeyItem, RecentQueryItem, Section} from './types';
import {useRecentSearches} from './useRecentSearches';
import {
  ALL_CATEGORY,
  ALL_CATEGORY_VALUE,
  createLogicFilterItem,
  createRecentQueryItem,
  createSection,
  LOGIC_CATEGORY,
  LOGIC_CATEGORY_VALUE,
  RECENT_SEARCH_CATEGORY,
  RECENT_SEARCH_CATEGORY_VALUE,
} from './utils';

const MAX_OPTIONS_WITHOUT_SEARCH = 100;
const MAX_OPTIONS_WITH_SEARCH = 8;

function makeRecentSearchQueryItems({
  recentSearches,
  filterKeys,
  getFieldDefinition,
}: {
  filterKeys: TagCollection;
  getFieldDefinition: FieldDefinitionGetter;
  recentSearches: RecentSearch[] | undefined;
}): RecentQueryItem[] {
  if (!recentSearches) {
    return [];
  }
  return recentSearches.map(search =>
    createRecentQueryItem({search, filterKeys, getFieldDefinition})
  );
}

function useFilterKeyItems({enabled}: {enabled: boolean}) {
  const {filterKeySections, getFieldDefinition, filterKeys} =
    useSearchQueryBuilderConfig();

  const sectionedItems = useMemo(() => {
    if (!enabled) {
      return [];
    }

    const flatFilterKeys = Object.keys(filterKeys);

    const categorizedItems = filterKeySections
      .flatMap(section => section.children)
      .reduce<Record<string, boolean>>(function reduceKeys(acc, nextFilterKey) {
        acc[nextFilterKey] = true;
        return acc;
      }, {});

    const uncategorizedFilterKeys = flatFilterKeys.filter(
      filterKey => !categorizedItems[filterKey]
    );

    const sections = filterKeySections.map(section =>
      createSection(section, filterKeys, getFieldDefinition)
    );
    if (uncategorizedFilterKeys.length) {
      sections.push(
        createSection(
          {value: 'uncategorized', label: '', children: uncategorizedFilterKeys},
          filterKeys,
          getFieldDefinition
        )
      );
    }
    return sections;
  }, [enabled, filterKeySections, filterKeys, getFieldDefinition]);

  return {sectionedItems};
}

function useFilterKeySections({
  recentSearches,
}: {
  recentSearches: RecentSearch[] | undefined;
}) {
  const {query} = useSearchQueryBuilderState();
  const {filterKeySections, disallowLogicalOperators} = useSearchQueryBuilderConfig();
  const sections = useMemo<Section[]>(() => {
    const definedSections = filterKeySections.map(section => ({
      value: section.value,
      label: section.label,
    }));

    if (!definedSections.length) {
      return [];
    }

    if (recentSearches?.length && !query) {
      const recentSearchesSections: Section[] = [
        RECENT_SEARCH_CATEGORY,
        ALL_CATEGORY,
        ...definedSections,
      ];

      if (!disallowLogicalOperators) {
        recentSearchesSections.push(LOGIC_CATEGORY);
      }
      return recentSearchesSections;
    }

    const customSections: Section[] = [ALL_CATEGORY, ...definedSections];
    if (!disallowLogicalOperators) {
      customSections.push(LOGIC_CATEGORY);
    }

    return customSections;
  }, [disallowLogicalOperators, filterKeySections, query, recentSearches?.length]);

  const [selectedSection, setSelectedSection] = useState(sections[0]?.value ?? '');

  const numSections = sections.length;
  const previousNumSections = usePrevious(numSections);
  useEffect(() => {
    if (previousNumSections !== numSections) {
      // eslint-disable-next-line react/set-state-in-effect
      setSelectedSection(sections[0]!.value);
    }
  }, [numSections, previousNumSections, sections]);

  return {sections, selectedSection, setSelectedSection};
}

const logicFilterItems = [
  createLogicFilterItem({value: 'AND'}),
  createLogicFilterItem({value: 'OR'}),
  createLogicFilterItem({value: '('}),
  createLogicFilterItem({value: ')'}),
];

interface UseFilterKeyListBoxArgs {
  enabled: boolean;
  filterValue: string;
}

export function useFilterKeyListBox({enabled, filterValue}: UseFilterKeyListBoxArgs) {
  const {filterKeys, getFieldDefinition, disallowLogicalOperators} =
    useSearchQueryBuilderConfig();
  const {sectionedItems} = useFilterKeyItems({enabled});
  const {data: recentSearches} = useRecentSearches();
  const {sections, selectedSection, setSelectedSection} = useFilterKeySections({
    recentSearches,
  });

  const filterKeyMenuItems = useMemo(() => {
    if (!enabled) {
      return [];
    }

    if (selectedSection === RECENT_SEARCH_CATEGORY_VALUE) {
      return makeRecentSearchQueryItems({recentSearches, filterKeys, getFieldDefinition});
    }

    if (!disallowLogicalOperators && selectedSection === LOGIC_CATEGORY_VALUE) {
      return logicFilterItems;
    }

    const filteredByCategory = sectionedItems.filter(item => {
      if (itemIsSection(item)) {
        if (selectedSection === ALL_CATEGORY_VALUE) {
          return true;
        }
        return item.key === selectedSection;
      }

      return true;
    });

    return filteredByCategory;
  }, [
    disallowLogicalOperators,
    enabled,
    filterKeys,
    getFieldDefinition,
    recentSearches,
    sectionedItems,
    selectedSection,
  ]);

  const customMenu: CustomComboboxMenu<FilterKeyItem> = props => {
    return (
      <FilterKeyListBox
        {...props}
        selectedSection={selectedSection}
        setSelectedSection={setSelectedSection}
        sections={sections}
      />
    );
  };

  const shouldShowExplorationMenu = filterValue.length === 0 && sections.length > 0;

  const handleCycleSections = useCallback(
    (e: React.KeyboardEvent<HTMLInputElement>) => {
      const sectionKeyOrder = sections.map(section => section.value);

      const selectedSectionIndex = sectionKeyOrder.indexOf(selectedSection);
      const newIndex = clamp(
        selectedSectionIndex + (e.key === 'ArrowRight' ? 1 : -1),
        0,
        sectionKeyOrder.length - 1
      );
      const newSectionKey = sectionKeyOrder[newIndex]!;
      setSelectedSection(newSectionKey);
    },
    [sections, selectedSection, setSelectedSection]
  );

  /**
   * Handles switching between sections with ArrowRight and ArrowLeft.
   * Only enabled when the special menu is shown and there is a focused option.
   * This must be implemented with onKeyDownCapture because the focused key gets
   * reset on ArrowRight and ArrowLeft by default [1], so we must intercept the event
   * before that happens.
   *
   * [1]: https://github.com/adobe/react-spectrum/blob/3691c7fc9c4f4138e268704bb776694018f04259/packages/@react-aria/combobox/src/useComboBox.ts#L171
   */
  const onKeyDownCapture = useCallback(
    (
      e: React.KeyboardEvent<HTMLInputElement>,
      {state}: {state: ComboBoxState<FilterKeyItem>}
    ) => {
      if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) {
        return;
      }

      if (state.selectionManager.focusedKey === null) {
        return;
      }

      e.preventDefault();
      e.stopPropagation();

      handleCycleSections(e);
    },
    [handleCycleSections]
  );

  return {
    sectionItems: filterKeyMenuItems,
    customMenu: shouldShowExplorationMenu ? customMenu : undefined,
    maxOptions:
      filterValue.length === 0 ? MAX_OPTIONS_WITHOUT_SEARCH : MAX_OPTIONS_WITH_SEARCH,
    onKeyDownCapture: shouldShowExplorationMenu ? onKeyDownCapture : undefined,
  };
}
