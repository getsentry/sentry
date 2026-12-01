import {Stack} from '@sentry/scraps/layout';
import {Heading} from '@sentry/scraps/text';

import type {AnnotationItem} from 'sentry/components/charts/annotations/types';
import {tn} from 'sentry/locale';

import {AnnotationsList} from './annotationsList';
import {useAnnotationListRows} from './useAnnotationListRows';

interface AnnotationsPanelProps {
  items: readonly AnnotationItem[];
}

export function AnnotationsPanel({items}: AnnotationsPanelProps) {
  const {rows, page, pageCount, total, setPage} = useAnnotationListRows(items);

  return (
    <Stack flex="1" gap="xl" padding="2xl">
      <Heading as="h3" size="lg">
        {tn('%s annotation', '%s annotations', total)}
      </Heading>
      <AnnotationsList
        rows={rows}
        page={page}
        pageCount={pageCount}
        onPageChange={nextPage => void setPage(nextPage)}
      />
    </Stack>
  );
}
