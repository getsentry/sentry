import {useRef, useState} from 'react';
import {uuid4} from '@sentry/core';
import {useMutation, useQueryClient} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {Stack} from '@sentry/scraps/layout';
import {TextArea} from '@sentry/scraps/textarea';
import {toast} from '@sentry/scraps/toast';

import {t} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {useOrganization} from 'sentry/utils/useOrganization';
import {getInvestigationDetailQueryOptions} from 'sentry/views/investigations/api';
import type {WorkflowReport} from 'sentry/views/investigations/types';

export function WorkflowInputForm({
  report,
  notebookId,
}: {
  notebookId: string;
  report: WorkflowReport;
}) {
  const organization = useOrganization();
  const client = useQueryClient();
  const [answers, setAnswers] = useState<Record<string, string[]>>({});
  const last = useRef<{id: string; key: string} | null>(null);
  const mutation = useMutation({
    mutationFn: (data: {answers: string[]; inputId: string; nodeId: string}) => {
      const key = JSON.stringify([report.runId, data]);
      if (last.current?.key !== key) {
        last.current = {key, id: uuid4()};
      }
      return fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/investigation-workflows/runs/$runId/commands/',
          {path: {organizationIdOrSlug: organization.slug, runId: report.runId}}
        ),
        method: 'POST',
        data: {...data, command: 'provide_input', requestId: last.current.id},
      });
    },
    onSuccess: async () => {
      await client.invalidateQueries({
        queryKey: getInvestigationDetailQueryOptions(organization.slug, notebookId)
          .queryKey,
      });
      last.current = null;
    },
    onError: () =>
      toast.error(
        t('Unable to update the investigation. Refresh to check its latest status.')
      ),
  });
  return (
    <Stack gap="md">
      {report.pendingInputs?.map(input => (
        <Stack key={input.inputId} gap="sm">
          {input.questions.map((question, i) => (
            <label key={question}>
              {question}
              <TextArea
                value={answers[input.inputId]?.[i] ?? ''}
                maxLength={4000}
                onChange={event => {
                  const updated = [...(answers[input.inputId] ?? [])];
                  updated[i] = event.target.value;
                  setAnswers({...answers, [input.inputId]: updated});
                }}
              />
            </label>
          ))}
          <Button
            size="sm"
            disabled={
              mutation.isPending ||
              input.questions.some((_, i) => !answers[input.inputId]?.[i]?.trim())
            }
            onClick={() =>
              mutation.mutate({
                nodeId: input.nodeId,
                inputId: input.inputId,
                answers: answers[input.inputId]!,
              })
            }
          >
            {t('Send answer')}
          </Button>
        </Stack>
      ))}
    </Stack>
  );
}
