import {Stack} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {useClassifierPreview} from 'sentry/views/classifiers/hooks/useClassifierPreview';
import {ConversationsTable} from 'sentry/views/explore/conversations/components/conversationsTable';

const PREVIEW_COLUMNS: React.ComponentProps<typeof ConversationsTable>['columns'] = [
  'conversation',
  'timeSpan',
  'messages',
  'errors',
  'cost',
  'tools',
  'age',
];

interface ClassifierPreviewResultsProps {
  preview: ReturnType<typeof useClassifierPreview>;
}

export function ClassifierPreviewResults({preview}: ClassifierPreviewResultsProps) {
  const {data, error, isIdle, isPending} = preview;

  if (isIdle) {
    return null;
  }

  return (
    <Stack gap="lg">
      <Stack gap="xs">
        <Heading as="h2" size="md">
          {t('Matched Conversations')}
        </Heading>
        {data && (
          <Text variant="muted">
            {tct('[count] conversations matched with this classifier', {
              count: (
                <Text bold variant="muted">
                  {`${data.matches.length}/${data.total}`}
                </Text>
              ),
            })}
          </Text>
        )}
      </Stack>
      <ConversationsTable
        conversations={{data: data?.matches ?? [], error, isFetching: isPending}}
        columns={PREVIEW_COLUMNS}
        hidePagination
        readOnly
      />
    </Stack>
  );
}
