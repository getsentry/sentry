import {useId, useState, type Ref} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {skipToken, useInfiniteQuery, useQuery} from '@tanstack/react-query';

import {Button} from '@sentry/scraps/button';
import {DisplayField, withFieldGroup} from '@sentry/scraps/form';
import {Input} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {t, tct} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SeerWorkflowSlackChannel} from 'sentry/views/seerWorkflows/types';

import {getSlackChannelDraft, type SlackChannelDraft} from './slackChannel';

const defaultSlackNotificationsFieldProps: {
  hintText: string;
  readOnly: boolean;
  savedDestination: SeerWorkflowSlackChannel | null;
} = {hintText: '', readOnly: true, savedDestination: null};

export const SlackNotificationsField = withFieldGroup({
  defaultValues: {slackChannel: getSlackChannelDraft(null)},
  props: defaultSlackNotificationsFieldProps,
  render: ({group, hintText, readOnly, savedDestination}) => (
    <group.AppField name="slackChannel">
      {field => {
        // A field group doesn't carry the parent form's schema or server error type.
        const errors: ReadonlyArray<{message: string} | undefined> =
          field.state.meta.errors;
        return (
          <DisplayField.Stack label={t('Slack notifications')} hintText={hintText}>
            <field.Base<HTMLDivElement>>
              {({onBlur, ref}) => (
                <SlackNotificationsControl
                  key={readOnly ? 'read' : 'edit'}
                  draft={field.state.value}
                  error={errors[0]?.message}
                  onBlur={onBlur}
                  onChange={field.handleChange}
                  readOnly={readOnly}
                  ref={ref}
                  savedDestination={savedDestination}
                />
              )}
            </field.Base>
          </DisplayField.Stack>
        );
      }}
    </group.AppField>
  ),
});

function SlackNotificationsControl({
  draft,
  error,
  onBlur,
  onChange,
  readOnly,
  ref,
  savedDestination,
}: {
  draft: SlackChannelDraft;
  error: string | undefined;
  onBlur: () => void;
  onChange: (draft: SlackChannelDraft) => void;
  readOnly: boolean;
  ref: Ref<HTMLDivElement>;
  savedDestination: SeerWorkflowSlackChannel | null;
}) {
  const organization = useOrganization();
  const [isEditing, setIsEditing] = useState(false);
  const errorId = useId();
  const workspacesQuery = useInfiniteQuery(
    apiOptions.asInfinite<OrganizationIntegration[]>()(
      '/organizations/$organizationIdOrSlug/integrations/',
      {
        path:
          !readOnly || savedDestination
            ? {organizationIdOrSlug: organization.slug}
            : skipToken,
        query: {providerKey: 'slack', includeConfig: 0},
        staleTime: 0,
      }
    )
  );
  useFetchAllPages({result: workspacesQuery});
  const workspaces =
    workspacesQuery.data?.pages
      .flatMap(page => page.json)
      .filter(
        integration =>
          integration.status === 'active' &&
          integration.organizationIntegrationStatus === 'active'
      ) ?? [];
  const workspace = workspaces.find(
    integration => integration.id === draft?.integrationId
  );
  const workspacesLoaded = workspacesQuery.isSuccess && !workspacesQuery.hasNextPage;
  const savedName = draft ? savedDestination?.channelName : undefined;

  function startEditing() {
    if (!draft || !workspace) {
      onChange({
        integrationId: workspaces.length === 1 ? (workspaces[0]?.id ?? '') : '',
        method: 'channel',
        recipient: '',
      });
    }
    setIsEditing(true);
  }

  function remove() {
    onChange(null);
    setIsEditing(false);
  }

  return (
    <Stack gap="md" width="100%" onBlur={onBlur} ref={ref} tabIndex={-1}>
      {isEditing && draft ? (
        <SlackRecipientEditor
          draft={draft}
          errorId={error ? errorId : undefined}
          onChange={onChange}
          workspace={workspace}
          workspaces={workspaces}
        />
      ) : (
        <Flex align="center" gap="sm" wrap="wrap">
          <Text>
            {savedName && workspace
              ? tct('[destination] in [workspace]', {
                  destination: savedName,
                  workspace: workspace.name,
                })
              : (savedName ?? t('Off'))}
          </Text>
          {savedName && !workspace && workspacesLoaded && (
            <Text size="sm" variant="muted">
              {t('Workspace unavailable')}
            </Text>
          )}
        </Flex>
      )}
      {!readOnly && (
        <Flex gap="md" wrap="wrap">
          {isEditing ? (
            <Button
              size="sm"
              onClick={() => {
                onChange(getSlackChannelDraft(savedDestination));
                setIsEditing(false);
              }}
            >
              {t('Cancel Slack change')}
            </Button>
          ) : workspaces.length > 0 ? (
            <Button size="sm" onClick={startEditing}>
              {draft ? t('Change Slack destination') : t('Add Slack destination')}
            </Button>
          ) : null}
          {draft && savedDestination && (
            <Button size="sm" onClick={remove}>
              {t('Remove Slack destination')}
            </Button>
          )}
          {workspacesLoaded && workspaces.length === 0 && (
            <Text size="sm">
              <Link
                to={`/settings/${organization.slug}/integrations/slack/?tab=configurations`}
              >
                {t('Connect a Slack workspace')}
              </Link>
            </Text>
          )}
          {workspacesQuery.isError && (
            <Button size="sm" onClick={() => workspacesQuery.refetch()}>
              {t('Retry loading Slack workspaces')}
            </Button>
          )}
        </Flex>
      )}
      {error && <VisuallyHidden id={errorId}>{error}</VisuallyHidden>}
    </Stack>
  );
}

type SlackChannelOption = {display: string; id: string};

function SlackRecipientEditor({
  draft,
  errorId,
  onChange,
  workspace,
  workspaces,
}: {
  draft: NonNullable<SlackChannelDraft>;
  errorId: string | undefined;
  onChange: (draft: SlackChannelDraft) => void;
  workspace: OrganizationIntegration | undefined;
  workspaces: OrganizationIntegration[];
}) {
  const organization = useOrganization();
  const workspaceInputId = useId();
  const methodInputId = useId();
  const recipientInputId = useId();
  const channels = useQuery(
    apiOptions.as<{results: SlackChannelOption[]}>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {
        path:
          workspace && draft.method === 'channel'
            ? {organizationIdOrSlug: organization.slug, integrationId: workspace.id}
            : skipToken,
        staleTime: 0,
      }
    )
  );
  const methods: Array<{label: string; value: NonNullable<SlackChannelDraft>['method']}> =
    [
      {value: 'channel', label: t('Choose a channel')},
      {value: 'name', label: t('Enter a name')},
      {value: 'id', label: t('Enter an ID')},
    ];
  const recipientLabel =
    draft.method === 'channel'
      ? t('Slack channel')
      : draft.method === 'name'
        ? t('Slack channel or user name')
        : t('Slack channel or user ID');

  return (
    <Stack gap="md">
      <Stack gap="xs">
        <Text as="label" htmlFor={workspaceInputId} size="sm">
          {t('Slack workspace')}
        </Text>
        <Select
          id={workspaceInputId}
          value={workspace?.id ?? null}
          options={workspaces.map(integration => ({
            value: integration.id,
            label: integration.name,
          }))}
          placeholder={t('Choose a workspace')}
          onChange={option =>
            onChange({...draft, integrationId: option.value, recipient: ''})
          }
          aria-invalid={!!errorId && !workspace}
          aria-describedby={workspace ? undefined : errorId}
        />
      </Stack>
      {workspace && (
        <Stack gap="md">
          <Stack gap="xs">
            <Text as="label" htmlFor={methodInputId} size="sm">
              {t('Find a destination')}
            </Text>
            <Select
              id={methodInputId}
              value={draft.method}
              options={methods}
              onChange={option =>
                onChange({...draft, method: option.value, recipient: ''})
              }
            />
          </Stack>
          <Stack gap="xs">
            <Text as="label" htmlFor={recipientInputId} size="sm">
              {recipientLabel}
            </Text>
            {draft.method === 'channel' ? (
              <Select
                id={recipientInputId}
                options={(channels.data?.results ?? []).map(channel => ({
                  value: channel.id,
                  label: channel.display,
                }))}
                value={draft.recipient || null}
                searchable
                isLoading={channels.isPending}
                placeholder={t('Search channels')}
                aria-invalid={!!errorId}
                aria-describedby={errorId}
                onChange={option => onChange({...draft, recipient: option.value})}
              />
            ) : (
              <Input
                id={recipientInputId}
                value={draft.recipient}
                aria-invalid={!!errorId}
                aria-describedby={errorId}
                onChange={event => onChange({...draft, recipient: event.target.value})}
              />
            )}
            {draft.method === 'channel' && channels.isError && (
              <Text size="sm" variant="muted" role="status">
                {t('Could not load channels. Enter a name or ID to continue.')}
              </Text>
            )}
          </Stack>
        </Stack>
      )}
    </Stack>
  );
}
