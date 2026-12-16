import {Fragment} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {useMutation} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import type {ModalRenderProps} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import type {TeamAccessRequestModalOptions} from 'sentry/actionCreators/modal';
import {t, tct} from 'sentry/locale';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';

export interface CreateTeamAccessRequestModalProps
  extends ModalRenderProps, TeamAccessRequestModalOptions {
  memberId: string;
  orgId: string;
  teamId: string;
}

export function CreateTeamAccessRequestModal(props: CreateTeamAccessRequestModalProps) {
  const {memberId, orgId, teamId, closeModal, Title, Body, Footer} = props;

  const {mutate: createRequest, isPending} = useMutation({
    mutationFn: () =>
      fetchMutation({
        url: getApiUrl(
          '/organizations/$organizationIdOrSlug/members/$memberId/teams/$teamIdOrSlug/',
          {path: {organizationIdOrSlug: orgId, memberId, teamIdOrSlug: teamId}}
        ),
        method: 'POST',
      }),
    onSuccess: () => toast.success(t('Team request sent for approval')),
    onError: () => toast.error(t('Unable to send team request')),
    onSettled: () => closeModal(),
  });

  return (
    <Fragment>
      <Body>
        <VisuallyHidden>
          <Title>{t('Request team access')}</Title>
        </VisuallyHidden>
        {tct(
          'You do not have permission to add members to the #[team] team, but we will send a request to your organization admins for approval.',
          {team: teamId}
        )}
      </Body>
      <Footer>
        <Button onClick={closeModal}>{t('Cancel')}</Button>
        <Button
          variant="primary"
          onClick={() => createRequest()}
          busy={isPending}
          autoFocus
        >
          {t('Continue')}
        </Button>
      </Footer>
    </Fragment>
  );
}
