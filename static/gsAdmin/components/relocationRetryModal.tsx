import {Fragment} from 'react';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import type {ModalRenderProps} from '@sentry/scraps/modal/store';
import {Heading, Text} from '@sentry/scraps/text';
import {toast} from '@sentry/scraps/toast';

import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {RequestError} from 'sentry/utils/requestError/requestError';

import type {Relocation} from 'admin/types';

type Props = ModalRenderProps & {
  relocation: Relocation;
  onSuccess?: (relocation: Relocation) => void;
};

export function RelocationRetryModal({
  Body,
  Header,
  Footer,
  relocation,
  onSuccess,
  closeModal,
}: Props) {
  const mutation = useMutation({
    mutationFn: () =>
      fetchMutation<Relocation>({
        method: 'POST',
        url: getApiUrl('/relocations/$relocationUuid/retry/', {
          path: {relocationUuid: relocation.uuid},
        }),
        options: {host: relocation.region.url},
      }),
    onSuccess: rawRelocation => {
      toast.success('This relocation is being retried.');
      onSuccess?.(rawRelocation);
      closeModal();
    },
    onError: (error: unknown) => {
      const fallback = 'Failed to retry relocation.';
      if (!(error instanceof RequestError)) {
        toast.error(fallback);
        return;
      }
      const detail = error.responseJSON?.detail;
      const message = typeof detail === 'string' ? detail : detail?.message;
      toast.error(message ?? fallback);
    },
  });

  return (
    <Fragment>
      <Header closeButton>
        <Heading as="h4">Retry Relocation</Heading>
      </Header>
      <Body>
        <Text as="p">
          Trigger a new relocation with all of the same user submitted data as its
          predecessor. This is useful when transient errors or since-fixed bugs cause a
          relocation attempt to fail.
        </Text>
      </Body>
      <Footer>
        <Button
          variant="primary"
          busy={mutation.isPending}
          onClick={() => mutation.mutate()}
        >
          Retry
        </Button>
      </Footer>
    </Fragment>
  );
}
