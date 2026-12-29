import {useMemo} from 'react';
import {useSortable} from '@dnd-kit/sortable';
import {CSS} from '@dnd-kit/utilities';
import styled from '@emotion/styled';
import {IconAdd} from '@sentry/icons/add';
import {IconDelete} from '@sentry/icons/delete';

import {Button} from '@sentry/scraps/button';
import type {SelectKey, SelectOption} from '@sentry/scraps/compactSelect';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Tooltip} from '@sentry/scraps/tooltip';

import {DragReorderButton} from 'sentry/components/dnd/dragReorderButton';
import {t} from 'sentry/locale';
import {type GetFieldDefinitionType} from 'sentry/utils/fields';
import {
  ToolbarFooterButton,
  ToolbarHeader,
  ToolbarLabel,
  ToolbarRow,
} from 'sentry/views/explore/components/toolbar/styles';
import type {Column} from 'sentry/views/explore/hooks/useDragNDropColumns';
import {sortSearchedAttributes} from 'sentry/views/explore/utils/sortSearchedAttributes';

export function ToolbarGroupByHeader() {
  return (
    <ToolbarHeader>
      <Tooltip
        position="right"
        title={t(
          'Aggregated data by a key attribute to calculate averages, percentiles, count and more'
        )}
      >
        <ToolbarLabel>{t('Group By')}</ToolbarLabel>
      </Tooltip>
    </ToolbarHeader>
  );
}

interface ToolbarGroupByDropdownProps {
  canDelete: boolean;
  column: Column<string>;
  onColumnChange: (column: string) => void;
  onColumnDelete: () => void;
  options: Array<SelectOption<string>>;
  fieldDefinitionType?: GetFieldDefinitionType;
  groupBys?: readonly string[];
  loading?: boolean;
  onClose?: () => void;
  onSearch?: (search: string) => void;
}

export function ToolbarGroupByDropdown({
  canDelete,
  column,
  onColumnChange,
  onColumnDelete,
  options,
  onSearch,
  loading,
  onClose,
  fieldDefinitionType = 'span',
  groupBys = [],
}: ToolbarGroupByDropdownProps) {
  const {attributes, listeners, setNodeRef, transform} = useSortable({
    id: column.id,
    transition: null,
  });

  const optionsWithDisabled = useMemo(() => {
    const usedByOtherColumns = new Set(
      groupBys.filter(groupBy => groupBy && groupBy !== column.column)
    );
    if (usedByOtherColumns.size === 0) {
      return options;
    }
    return options.map(option =>
      usedByOtherColumns.has(option.value)
        ? {
            ...option,
            disabled: true,
            tooltip: t('This attribute is already being grouped by.'),
            tooltipOptions: {position: 'left' as const},
          }
        : option
    );
  }, [options, groupBys, column.column]);

  function handleColumnChange(option: SelectOption<SelectKey>) {
    if (typeof option.value === 'string') {
      onColumnChange(option.value);
    }
  }

  const label = useMemo(() => {
    const tag = options.find(option => option.value === column.column);
    return <TriggerLabel>{tag?.label ?? column.column}</TriggerLabel>;
  }, [column.column, options]);

  return (
    <ToolbarRow
      key={column.id}
      ref={setNodeRef}
      style={{transform: CSS.Transform.toString(transform)}}
      {...attributes}
    >
      {canDelete ? <DragReorderButton iconSize="sm" {...listeners} /> : null}
      <StyledCompactSelect
        data-test-id="editor-column"
        options={optionsWithDisabled}
        value={column.column ?? ''}
        onChange={handleColumnChange}
        search={{
          highlight: true,
          onChange: onSearch,
          filter: (option, search) => {
            return sortSearchedAttributes({
              fieldDefinitionType,
              option,
              searchText: search,
            });
          },
        }}
        trigger={triggerProps => (
          <OverlayTrigger.Button {...triggerProps} style={{width: '100%'}}>
            {label}
          </OverlayTrigger.Button>
        )}
        menuTitle="Group By"
        onClose={onClose}
        loading={loading}
      />
      {canDelete ? (
        <Button
          aria-label={t('Remove Column')}
          variant="transparent"
          size="zero"
          icon={<IconDelete size="sm" />}
          onClick={() => onColumnDelete()}
        />
      ) : column.column ? (
        <Button
          aria-label={t('Clear Group By')}
          variant="transparent"
          size="zero"
          icon={<IconDelete size="sm" />}
          onClick={() => onColumnChange('')}
        />
      ) : null}
    </ToolbarRow>
  );
}

interface ToolbarVisualizeAddProps {
  add: () => void;
  disabled: boolean;
}

export function ToolbarGroupByAddGroupBy({add, disabled}: ToolbarVisualizeAddProps) {
  return (
    <ToolbarFooterButton
      size="zero"
      icon={<IconAdd />}
      onClick={add}
      variant="link"
      aria-label={t('Add Group')}
      disabled={disabled}
    >
      {t('Add Group')}
    </ToolbarFooterButton>
  );
}

const StyledCompactSelect = styled(CompactSelect)`
  flex-grow: 1;
  min-width: 0;
`;

const TriggerLabel = styled('span')`
  display: block;
  width: 100%;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  text-align: left;
  line-height: normal;
  position: relative;
  font-weight: ${p => p.theme.font.weight.sans.regular};
`;
