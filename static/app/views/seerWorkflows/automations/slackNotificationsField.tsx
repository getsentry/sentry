import {useId, useState, type ReactNode, type Ref} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconClose} from '@sentry/icons/close';
import {skipToken, useInfiniteQuery, useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {CompactSelect} from '@sentry/scraps/compactSelect';
import {DisplayField, withFieldGroup} from '@sentry/scraps/form';
import {Input, InputGroup} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import type {OrganizationIntegration} from 'sentry/types/integrations';
import {ActionType} from 'sentry/types/workflowEngine/actions';
import {useFetchAllPages} from 'sentry/utils/api/apiFetch';
import {apiOptions} from 'sentry/utils/api/apiOptions';
import {useOrganization} from 'sentry/utils/useOrganization';
import type {SeerWorkflowSlackChannel} from 'sentry/views/seerWorkflows/types';

import {AlertTargetTag} from './alertTargetTag';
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
          <DisplayField.Row label={t('Slack notifications')} hintText={hintText}>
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
          </DisplayField.Row>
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
  const [workspaceId, setWorkspaceId] = useState<string>();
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
  const workspacesLoaded = workspacesQuery.isSuccess && !workspacesQuery.hasNextPage;
  const workspace =
    workspaces.find(
      integration => integration.id === (draft?.integrationId ?? workspaceId)
    ) ?? (workspacesLoaded && workspaces.length === 1 ? workspaces[0] : undefined);
  const savedWorkspace = workspaces.find(
    integration => integration.id === savedDestination?.integrationId
  );
  const showsSavedRecipient =
    readOnly ||
    (draft?.integrationId === savedDestination?.integrationId &&
      draft?.channelId === savedDestination?.channelId);
  const savedName = showsSavedRecipient ? savedDestination?.channelName : undefined;
  const workspaceLabel = workspaces.length > 1 ? savedWorkspace?.name : undefined;
  const workspaceUnavailable = !savedWorkspace && workspacesLoaded;
  const workspaceDetail = workspaceUnavailable
    ? t('Workspace unavailable')
    : workspaceLabel;
  const recipientDraft = draft?.integrationId === workspace?.id ? draft : null;
  const removeButton = !readOnly && draft && (
    <Button
      size="xs"
      variant="transparent"
      icon={<IconClose />}
      aria-label={t('Remove destination')}
      onClick={() => {
        setWorkspaceId(workspace?.id);
        onChange(null);
      }}
    />
  );

  return (
    <Stack gap="sm" width="100%" onBlur={onBlur} ref={ref} tabIndex={-1}>
      {(readOnly || (savedName && !savedWorkspace)) && (
        <Flex align="center" gap="sm" wrap="wrap">
          {savedName ? (
            <AlertTargetTag target={{type: ActionType.SLACK, label: savedName}} />
          ) : (
            <Tag variant="muted">{t('Off')}</Tag>
          )}
          {savedName && workspaceDetail && (
            <Text size="sm" variant="muted">
              {workspaceDetail}
            </Text>
          )}
        </Flex>
      )}
      {!readOnly && (
        <Stack gap="sm">
          {workspaces.length > 1 && (
            <Select
              aria-label={t('Slack workspace')}
              aria-invalid={!!error && !workspace}
              aria-describedby={workspace || !error ? undefined : errorId}
              size="sm"
              value={workspace?.id ?? null}
              options={workspaces.map(integration => ({
                value: integration.id,
                label: integration.name,
              }))}
              placeholder={t('Choose a workspace')}
              onChange={({value}) => {
                if (value === workspace?.id) {
                  return;
                }
                setWorkspaceId(value);
                if (draft) {
                  onChange({integrationId: value, channelName: '', channelId: ''});
                }
              }}
            />
          )}
          {workspace ? (
            <SlackRecipientInput
              key={workspace.id}
              workspaceId={workspace.id}
              draft={recipientDraft}
              hasSavedDestination={savedDestination !== null}
              errorId={error ? errorId : undefined}
              onChange={onChange}
              removeButton={removeButton}
            />
          ) : (
            <Flex align="center" gap="sm">
              {workspaces.length > 1 && (
                <Input
                  aria-label={t('Slack channel or user name')}
                  placeholder={t('Choose a workspace first')}
                  disabled
                />
              )}
              {removeButton}
            </Flex>
          )}
          {workspacesLoaded && workspaces.length === 0 && (
            <Text size="sm">
              <Link
                to={`/settings/${organization.slug}/integrations/slack/?tab=configurations`}
              >
                {t('Connect Slack')}
              </Link>
            </Text>
          )}
          {workspacesQuery.isError && (
            <Flex>
              <Button
                size="zero"
                variant="link"
                onClick={() => workspacesQuery.refetch()}
              >
                {t('Retry loading Slack workspaces')}
              </Button>
            </Flex>
          )}
        </Stack>
      )}
      {error && <VisuallyHidden id={errorId}>{error}</VisuallyHidden>}
    </Stack>
  );
}

type SlackChannelOption = {display: string; id: string};

function SlackRecipientInput({
  draft,
  errorId,
  hasSavedDestination,
  onChange,
  removeButton,
  workspaceId,
}: {
  draft: SlackChannelDraft;
  errorId: string | undefined;
  hasSavedDestination: boolean;
  onChange: (draft: SlackChannelDraft) => void;
  removeButton: ReactNode;
  workspaceId: string;
}) {
  const {slug} = useOrganization();
  const channels = useQuery(
    apiOptions.as<{results: SlackChannelOption[]}>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {path: {organizationIdOrSlug: slug, integrationId: workspaceId}, staleTime: 0}
    )
  );
  const channelOptions = channels.data?.results ?? [];
  const channelId = draft?.channelId ?? '';
  const channelName = draft?.channelName ?? '';
  const selectedChannel = channelOptions.find(option => option.id === channelId);

  function updateRecipient(nextName: string, nextId: string) {
    onChange(
      nextName || nextId || hasSavedDestination
        ? {integrationId: workspaceId, channelName: nextName, channelId: nextId}
        : null
    );
  }

  return (
    <Stack gap="xs" width="100%">
      <InputGroup>
        <InputGroup.Input
          aria-label={t('Slack channel or user name')}
          aria-invalid={!!errorId}
          aria-describedby={errorId}
          autoComplete="off"
          spellCheck={false}
          placeholder={selectedChannel?.display ?? t('Enter a channel or user name')}
          value={channelName}
          onChange={event => updateRecipient(event.target.value, channelId)}
        />
        {(channelOptions.length > 0 || removeButton) && (
          <InputGroup.TrailingItems>
            {channelOptions.length > 0 && (
              <CompactSelect
                options={channelOptions.map(({display, id}) => ({
                  label: display,
                  value: id,
                }))}
                value={channelName ? undefined : selectedChannel?.id}
                onChange={({value}) => updateRecipient('', value)}
                search
                trigger={triggerProps => (
                  <OverlayTrigger.Button
                    {...triggerProps}
                    size="xs"
                    variant="transparent"
                  >
                    {t('Browse channels')}
                  </OverlayTrigger.Button>
                )}
              />
            )}
            {removeButton}
          </InputGroup.TrailingItems>
        )}
      </InputGroup>
      <Input
        aria-label={t('Slack channel or user ID')}
        aria-invalid={!!errorId}
        aria-describedby={errorId}
        autoComplete="off"
        spellCheck={false}
        placeholder={t('Channel or user ID (optional)')}
        value={channelId}
        onChange={event => updateRecipient(channelName, event.target.value)}
      />
      {channels.isError && (
        <Text size="sm" variant="muted" role="status">
          {t('Could not load channels. Enter a name or ID to continue.')}
        </Text>
      )}
    </Stack>
  );
}
