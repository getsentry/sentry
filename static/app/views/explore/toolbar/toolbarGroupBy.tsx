import {useCallback, useMemo} from 'react';

import {TraceItemDataset} from 'sentry/types/traceItem';
import {
  ToolbarFooter,
  ToolbarSection,
} from 'sentry/views/explore/components/toolbar/styles';
import {
  ToolbarGroupByAddGroupBy,
  ToolbarGroupByDropdown,
  ToolbarGroupByHeader,
} from 'sentry/views/explore/components/toolbar/toolbarGroupBy';
import {DASHBOARD_ONLY_SPAN_ATTRIBUTES} from 'sentry/views/explore/constants';
import {DragNDropContext} from 'sentry/views/explore/contexts/dragNDropContext';
import {Mode} from 'sentry/views/explore/contexts/pageParamsContext/mode';
import type {Column} from 'sentry/views/explore/hooks/useDragNDropColumns';
import {useGroupByFields} from 'sentry/views/explore/hooks/useGroupByFields';
import {useTraceItemAttributeSearch} from 'sentry/views/explore/hooks/useTraceItemAttributeSearch';
import {useValidatedGroupBys} from 'sentry/views/explore/hooks/useValidatedGroupBys';
import {useQueryParamsQuery} from 'sentry/views/explore/queryParams/context';
import {useValidateSpansTab} from 'sentry/views/explore/spans/hooks/useValidateSpansTab';
import {
  mergeValidatedGroupByTags,
  shouldHideGroupByForValidation,
} from 'sentry/views/explore/utils/groupByValidation';
import type {EventValidationData} from 'sentry/views/explore/utils/validateEventParamsOptions';

interface ToolbarGroupByProps {
  groupBys: readonly string[];
  setGroupBys: (groupBys: string[], mode?: Mode) => void;
}

export function ToolbarGroupBy({groupBys, setGroupBys}: ToolbarGroupByProps) {
  const {
    data: validatedSearchQueryData,
    isFetching: validationFetching,
    isLoading: validationLoading,
    isPlaceholderData: validationIsPlaceholderData,
  } = useValidateSpansTab();
  const validationIsPending =
    validationFetching || validationLoading || validationIsPlaceholderData;

  // Offer only attributes present on spans matching the search query. The
  // attributes endpoint rejects an invalid query, which would leave the
  // dropdown empty, so fall back to every attribute in that case.
  const query = useQueryParamsQuery();
  const attributeQuery =
    validatedSearchQueryData?.query.valid === false ? undefined : query || undefined;

  const cleanupInvalidGroupBys = useCallback(
    (validatedGroupBys: string[]) => {
      if (validatedGroupBys.some(Boolean)) {
        setGroupBys(validatedGroupBys);
      } else {
        setGroupBys(validatedGroupBys, Mode.SAMPLES);
      }
    },
    [setGroupBys]
  );
  const {visibleGroupBys} = useValidatedGroupBys({
    groupBys,
    validationData: validatedSearchQueryData,
    validationIsPending,
    onGroupBysCleanup: cleanupInvalidGroupBys,
  });

  const setGroupBysWithOp = useCallback(
    (columns: string[], op: 'insert' | 'update' | 'delete' | 'reorder') => {
      const hasValidGroupBy = columns.some(Boolean);

      // insert/update keeps aggregate mode while a valid group by exists
      if (op === 'insert' || (op === 'update' && hasValidGroupBy)) {
        setGroupBys(columns, Mode.AGGREGATE);
        return;
      }

      if (hasValidGroupBy) {
        setGroupBys(columns);
      } else {
        // when the last group by is cleared, return to samples table
        setGroupBys(columns, Mode.SAMPLES);
      }
    },
    [setGroupBys]
  );

  return (
    <DragNDropContext columns={groupBys.slice()} setColumns={setGroupBysWithOp}>
      {({editableColumns, insertColumn, updateColumnAtIndex, deleteColumnAtIndex}) => (
        <ToolbarSection data-test-id="section-group-by">
          <ToolbarGroupByHeader />
          {editableColumns.map((column, i) => (
            <ToolbarGroupByItem
              key={column.id}
              canDelete={editableColumns.length > 1}
              column={column}
              onColumnChange={c => updateColumnAtIndex(i, c)}
              onColumnDelete={() => deleteColumnAtIndex(i)}
              groupBys={visibleGroupBys}
              attributeQuery={attributeQuery}
              validationIsPending={validationIsPending}
              validatedSearchQueryData={validatedSearchQueryData}
            />
          ))}
          <ToolbarFooter>
            <ToolbarGroupByAddGroupBy add={() => insertColumn('')} disabled={false} />
          </ToolbarFooter>
        </ToolbarSection>
      )}
    </DragNDropContext>
  );
}

interface ToolbarGroupByItemProps {
  attributeQuery: string | undefined;
  canDelete: boolean;
  column: Column<string>;
  groupBys: readonly string[];
  onColumnChange: (column: string) => void;
  onColumnDelete: () => void;
  validationIsPending: boolean;
  validatedSearchQueryData?: EventValidationData;
}

function ToolbarGroupByItem({
  attributeQuery,
  groupBys,
  canDelete,
  column,
  onColumnChange,
  onColumnDelete,
  validationIsPending,
  validatedSearchQueryData,
}: ToolbarGroupByItemProps) {
  const {
    attributes: {number: numberTags, string: stringTags, boolean: booleanTags},
    isLoading: tagsLoading,
    setSearch,
  } = useTraceItemAttributeSearch({
    traceItemType: TraceItemDataset.SPANS,
    hiddenKeys: DASHBOARD_ONLY_SPAN_ATTRIBUTES,
    query: attributeQuery,
    fetchWithoutSearch: true,
    debounceMs: 200,
  });

  const {validatedBooleanTags, validatedNumberTags, validatedStringTags} = useMemo(() => {
    const validatedField = validatedSearchQueryData?.field.find(
      field => field.valid && field.name === column.column
    );

    if (!validatedField) {
      return {
        validatedBooleanTags: booleanTags,
        validatedNumberTags: numberTags,
        validatedStringTags: stringTags,
      };
    }

    return mergeValidatedGroupByTags({
      booleanTags,
      numberTags,
      stringTags,
      validatedFields: [validatedField],
    });
  }, [booleanTags, column, numberTags, stringTags, validatedSearchQueryData?.field]);

  const options = useGroupByFields({
    groupBys,
    numberTags: validatedNumberTags,
    stringTags: validatedStringTags,
    booleanTags: validatedBooleanTags,
    traceItemType: TraceItemDataset.SPANS,
  });

  const loading = validationIsPending || tagsLoading;
  const displayColumn = shouldHideGroupByForValidation(
    column.column,
    validatedSearchQueryData?.field,
    validationIsPending
  )
    ? {...column, column: ''}
    : column;

  return (
    <ToolbarGroupByDropdown
      column={displayColumn}
      options={options}
      groupBys={groupBys}
      loading={loading}
      onClose={() => setSearch('')}
      onSearch={setSearch}
      canDelete={canDelete}
      onColumnChange={onColumnChange}
      onColumnDelete={onColumnDelete}
    />
  );
}
