import {useMutation, useQueryClient, useQuery} from '@tanstack/react-query';

import {SentryAppAvatar} from '@sentry/scraps/avatar';
import {Tag} from '@sentry/scraps/badge';
import {DescriptionList} from '@sentry/scraps/descriptionList';
import {Link} from '@sentry/scraps/link';
import {useModal} from '@sentry/scraps/modal';
import {toast} from '@sentry/scraps/toast';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import type {SentryApp} from 'sentry/types/integrations';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {useApi} from 'sentry/utils/useApi';
import {useParams} from 'sentry/utils/useParams';

import {openAdminConfirmModal} from 'admin/components/adminConfirmationModal';
import {DetailLabel} from 'admin/components/detailLabel';
import {DetailsContainer} from 'admin/components/detailsContainer';
import type {ActionItem, BadgeItem} from 'admin/components/detailsPage';
import {DetailsPage} from 'admin/components/detailsPage';
import {SentryAppUpdateModal} from 'admin/components/sentryAppUpdateModal';

export function SentryAppDetails() {
  const {openModal} = useModal();

  const {sentryAppSlug} = useParams<{sentryAppSlug: string}>();
  const ENDPOINT = getApiUrl('/sentry-apps/$sentryAppIdOrSlug/', {
    path: {sentryAppIdOrSlug: sentryAppSlug},
  });
  const api = useApi();
  const queryClient = useQueryClient();

  const queryOptions = apiOptions.as<
    SentryApp & {isDisabled: boolean; owner: NonNullable<SentryApp['owner']>}
  >()('/sentry-apps/$sentryAppIdOrSlug/', {
    path: {sentryAppIdOrSlug: sentryAppSlug},
    staleTime: 0,
  });

  const {data, isPending, isError, refetch} = useQuery(queryOptions);

  const onUpdateMutation = useMutation({
    mutationFn: (
      updatedData: Record<string, unknown>
    ): Promise<
      SentryApp & {isDisabled: boolean; owner: NonNullable<SentryApp['owner']>}
    > => {
      return api.requestPromise(ENDPOINT, {method: 'PUT', data: updatedData});
    },
    onMutate: () => {
      toast.loading('Saving Changes...');
    },
    onSuccess: updatedData => {
      toast.success(`Resource has been updated with ${JSON.stringify(updatedData)}.`);
      toast.dismiss();
      queryClient.setQueryData(queryOptions.queryKey, previous =>
        updatedData === undefined
          ? previous
          : {...previous, headers: previous?.headers ?? {}, json: updatedData}
      );
    },
    onError: () => {
      toast.error('There was an internal error with updating the resource.');
      toast.dismiss();
    },
  });

  if (isPending) {
    return <LoadingIndicator />;
  }

  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  let publishingAction: ActionItem | undefined;
  switch (data.status) {
    case 'unpublished':
    case 'publish_request_inprogress':
      publishingAction = {
        key: 'publish',
        name: 'Publish App',
        help: 'Publishes this Sentry App',
        onAction: () =>
          openAdminConfirmModal({
            header: 'Publish App',
            modalSpecificContent: 'Publishes this Sentry App',
            onConfirm: () => onUpdateMutation.mutate({status: 'published'}),
          }),
      };
      break;
    case 'published':
      publishingAction = {
        key: 'unpublish',
        name: 'Unpublish App',
        help: 'Unpublishes this Sentry App',
        onAction: () =>
          openAdminConfirmModal({
            header: 'Unpublish App',
            modalSpecificContent: 'Unpublishes this Sentry App',
            onConfirm: () => onUpdateMutation.mutate({status: 'unpublished'}),
          }),
      };
      break;
    case 'internal':
    default:
      publishingAction = undefined;
  }

  const disableAction: ActionItem = data.isDisabled
    ? {
        key: 'enable',
        name: 'Enable App',
        help: 'Re-enables this Sentry App',
        onAction: () =>
          openAdminConfirmModal({
            header: 'Enable App',
            modalSpecificContent: 'Re-enables this Sentry App',
            onConfirm: () => onUpdateMutation.mutate({isDisabled: false}),
          }),
      }
    : {
        key: 'disable',
        name: 'Disable App',
        help: 'Disables this Sentry App, blocking all API access and webhook delivery',
        onAction: () =>
          openAdminConfirmModal({
            header: 'Disable App',
            modalSpecificContent:
              'Disables this Sentry App, blocking all API access and webhook delivery',
            onConfirm: () => onUpdateMutation.mutate({isDisabled: true}),
          }),
      };

  const updateDetailsAction = {
    key: 'update-details',
    name: 'Update Details',
    help: 'Update the details of this Sentry App (e.g. popularity)',
    onAction: () =>
      openModal(deps => <SentryAppUpdateModal {...deps} sentryAppData={data} />),
  };

  const actions =
    publishingAction === undefined
      ? [updateDetailsAction, disableAction]
      : [updateDetailsAction, publishingAction, disableAction];
  const sentryAppBadgeLevel: Partial<Record<string, NonNullable<BadgeItem['level']>>> = {
    unpublished: 'danger',
    internal: 'warning',
  };

  const overview = (
    <DetailsContainer>
      <DescriptionList gap="md">
        <DetailLabel title="Name">{data.name}</DetailLabel>
        <DetailLabel title="Slug">{data.slug}</DetailLabel>
        <DetailLabel title="Status">{data.status}</DetailLabel>
        <DetailLabel title="Owner">
          <Link to={`/_admin/customers/${data.owner.slug}/`}>{data.owner.slug}</Link>
        </DetailLabel>
        <DetailLabel title="isAlertable" yesNo={data.isAlertable} />
        <DetailLabel title="Enabled" yesNo={!data.isDisabled} />
        <DetailLabel title="Popularity">{data.popularity}</DetailLabel>
        <DetailLabel title="Scopes">
          {data.scopes.map(scope => (
            <div key={scope}>
              <code>{scope}</code>
            </div>
          ))}
        </DetailLabel>
        <DetailLabel title="Features">
          {data.featureData?.map(feature => (
            <div key={feature.featureGate}>
              {
                <Tag variant="warning">
                  {feature.featureGate.replace(/(^integrations-)/, '')}
                </Tag>
              }
            </div>
          ))}
        </DetailLabel>
      </DescriptionList>
      <DescriptionList gap="md">
        <DetailLabel title="Directory Logo" />
        <SentryAppAvatar sentryApp={data} size={100} />
        <br />
        <DetailLabel title="UI Component Icon" />
        <SentryAppAvatar sentryApp={data} size={30} isColor={false} />
      </DescriptionList>
    </DetailsContainer>
  );

  return (
    <DetailsPage
      rootName="Sentry Apps"
      name={data.name}
      badges={[
        {name: data.status, level: sentryAppBadgeLevel[data.status] ?? 'success'},
        ...(data.isDisabled ? [{name: 'disabled', level: 'danger' as const}] : []),
      ]}
      actions={actions}
      sections={[{content: overview}]}
    />
  );
}
