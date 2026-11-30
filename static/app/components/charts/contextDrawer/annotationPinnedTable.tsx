import {useTimezone} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';
import {Table, type TableColumnConfig} from '@sentry/scraps/table';
import {Text} from '@sentry/scraps/text';

import {ANNOTATION_KIND_ICONS} from 'sentry/components/charts/annotations/kinds';
import {
  formatAnnotationTime,
  summarizeAnnotation,
} from 'sentry/components/charts/annotations/summarizeAnnotation';
import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {usePageFilters} from 'sentry/components/pageFilters/usePageFilters';
import {t} from 'sentry/locale';

const COLUMNS: TableColumnConfig[] = [
  {key: 'type', width: 'max-content'},
  {key: 'description', width: 'minmax(0, 1fr)'},
  {key: 'severity', width: 'max-content'},
  {key: 'time', width: 'minmax(0, max-content)'},
];

interface AnnotationPinnedTableProps {
  items: readonly AnnotationItem[];
}

export function AnnotationPinnedTable({items}: AnnotationPinnedTableProps) {
  const {selection} = usePageFilters();
  const userTimezone = useTimezone();
  const timezone = selection.datetime.utc ? 'UTC' : userTimezone;
  const rows = items.toSorted((a, b) => b.start - a.start);

  return (
    <Table
      aria-label={t('Pinned annotations')}
      columns={COLUMNS}
      header={
        <Table.HeaderRow>
          <Table.HeaderCell>{t('Type')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Description')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Severity')}</Table.HeaderCell>
          <Table.HeaderCell>{t('Time')}</Table.HeaderCell>
        </Table.HeaderRow>
      }
    >
      {rows.map(item => {
        const {heading, description, tag} = summarizeAnnotation(item);
        const KindIcon = ANNOTATION_KIND_ICONS[item.kind];
        return (
          <Table.Row key={item.id}>
            <Table.RowCell>
              <Flex align="center" gap="sm">
                <KindIcon size="xs" variant="muted" />
                <Text>{heading}</Text>
              </Flex>
            </Table.RowCell>
            <Table.RowCell>
              <Text>{description}</Text>
            </Table.RowCell>
            <Table.RowCell>{tag}</Table.RowCell>
            <Table.RowCell>
              <Text variant="muted">{formatAnnotationTime(item, timezone)}</Text>
            </Table.RowCell>
          </Table.Row>
        );
      })}
    </Table>
  );
}
