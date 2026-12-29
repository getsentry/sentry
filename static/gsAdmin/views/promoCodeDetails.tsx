import {useMutation, useQueryClient, useQuery} from '@tanstack/react-query';
import moment from 'moment-timezone';

import {DescriptionList} from '@sentry/scraps/descriptionList';
import {useModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';

import {DetailLabel} from 'admin/components/detailLabel';
import {DetailsContainer} from 'admin/components/detailsContainer';
import {DetailsPage} from 'admin/components/detailsPage';
import {PromoCodeClaimants} from 'admin/components/promoCodes/promoCodeClaimants';
import {AddPromoCodeModal as PromoCodeModal} from 'admin/components/promoCodes/promoCodeModal';
import type {PromoCode} from 'admin/types';
import {titleCase} from 'getsentry/utils/titleCase';

function getCreditExpiry(promoCode: PromoCode) {
  if (promoCode.creditExpiresAt) {
    return moment(promoCode.creditExpiresAt).format('ll');
  }
  const months = promoCode.creditExpiresAfterMonths;
  if (months) {
    return `${months} ${months === 1 ? 'month' : 'months'} after redemption`;
  }
  return 'never';
}

export function PromoCodeDetails() {
  const {openModal} = useModal();

  const {codeId} = useParams<{codeId: string}>();
  const api = useApi({persistInFlight: true});
  const queryClient = useQueryClient();
  const ENDPOINT = getApiUrl('/promocodes/$code/', {path: {code: codeId}});

  const queryOptions = apiOptions.as<PromoCode>()('/promocodes/$code/', {
    path: {code: codeId},
    staleTime: 0,
  });

  const {data: promoCode, isPending, isError, refetch} = useQuery(queryOptions);

  const onUpdateMutation = useMutation({
    mutationFn: (updatedData: Record<string, any>) => {
      return api.requestPromise(ENDPOINT, {method: 'PUT', data: updatedData});
    },
    onMutate: () => {
      toast.loading('Saving Changes...');
    },
    onSuccess: data => {
      toast.success(`Promo code has been updated with ${JSON.stringify(data)}.`);
      queryClient.setQueryData(queryOptions.queryKey, previous => {
        return previous ? {...previous, json: {...previous.json, data}} : previous;
      });
    },
    onError: () => {
      toast.error('There was an internal error with updating the promo code.');
      toast.dismiss();
    },
  });

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  const isActive = promoCode.status === 'active';

  const overviewPanel = (
    <DetailsContainer>
      <DescriptionList gap="md">
        <DetailLabel title="Code">
          <code>{promoCode.code}</code>
        </DetailLabel>
        <DetailLabel title="Campaign">{promoCode.campaign || 'n/a'}</DetailLabel>
        <DetailLabel title="Amount">${promoCode.amount}</DetailLabel>
        <DetailLabel title="Claims">
          {promoCode.numClaims}
          {promoCode.maxClaims ? ` / ${promoCode.maxClaims}` : null}
        </DetailLabel>
        <DetailLabel title="New Only">{promoCode.newOnly ? 'Yes' : 'No'}</DetailLabel>
      </DescriptionList>
      <DescriptionList gap="md">
        <DetailLabel title="Status">{titleCase(promoCode.status)}</DetailLabel>
        <DetailLabel title="Duration">{promoCode.duration}</DetailLabel>
        <DetailLabel title="Created">
          {moment(promoCode.dateCreated).fromNow()}
        </DetailLabel>
        <DetailLabel title="Expires">
          {promoCode.dateExpires ? moment(promoCode.dateExpires).fromNow() : 'never'}
        </DetailLabel>
        <DetailLabel title="Credit Expires">{getCreditExpiry(promoCode)}</DetailLabel>
        <DetailLabel title="Trial Duration">
          {promoCode.trialDays ? promoCode.trialDays + ' days' : 'N/A'}
        </DetailLabel>
      </DescriptionList>
    </DetailsContainer>
  );

  return (
    <DetailsPage
      rootName="Promo Codes"
      name={promoCode.code}
      badges={[
        {name: isActive ? 'Active' : 'Inactive', level: isActive ? 'success' : 'danger'},
      ]}
      actions={[
        {
          key: 'toggle-activation',
          name: `${isActive ? 'Disable' : 'Reactivate'} Promo Code`,
          help: isActive
            ? 'Disable this promo, preventing future claims'
            : 'Restore this promo, allowing it to be claimed',
          onConfirm: () =>
            onUpdateMutation.mutate({status: isActive ? 'inactive' : 'active'}),
        },
        {
          key: 'edit-code',
          name: 'Edit',
          onAction: () => {
            openModal(deps => (
              <PromoCodeModal
                {...deps}
                promoCode={promoCode}
                onSubmit={(newCode: PromoCode) => {
                  queryClient.setQueryData(queryOptions.queryKey, previous => ({
                    ...previous,
                    headers: previous?.headers ?? {},
                    json: newCode,
                  }));
                }}
              />
            ));
          },
        },
      ]}
      sections={[
        {content: overviewPanel},
        {content: <PromoCodeClaimants promoCode={promoCode} />, noPanel: true},
      ]}
    />
  );
}
