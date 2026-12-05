import {useId, useState, type ReactNode, type Ref} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconClose} from '@sentry/icons/close';
import {skipToken, useInfiniteQuery, useQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {DisplayField, withFieldGroup} from '@sentry/scraps/form';
import {Input, InputGroup} from '@sentry/scraps/input';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Link} from '@sentry/scraps/link';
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
  const [showIdInput, setShowIdInput] = useState(false);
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
    draft?.integrationId === savedDestination?.integrationId &&
    draft?.recipient === savedDestination?.channelId &&
    draft?.method === 'id';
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
        setShowIdInput(false);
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
                setShowIdInput(false);
                if (draft) {
                  onChange({integrationId: value, method: 'name', recipient: ''});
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
              savedName={savedWorkspace?.id === workspace.id ? savedName : undefined}
              errorId={error ? errorId : undefined}
              showIdInput={showIdInput}
              onShowIdInputChange={setShowIdInput}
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
  onShowIdInputChange,
  removeButton,
  savedName,
  showIdInput,
  workspaceId,
}: {
  draft: SlackChannelDraft;
  errorId: string | undefined;
  hasSavedDestination: boolean;
  onChange: (draft: SlackChannelDraft) => void;
  onShowIdInputChange: (show: boolean) => void;
  removeButton: ReactNode;
  savedName: string | undefined;
  showIdInput: boolean;
  workspaceId: string;
}) {
  const {slug} = useOrganization();
  const suggestionsId = useId();
  const channels = useQuery(
    apiOptions.as<{results: SlackChannelOption[]}>()(
      '/organizations/$organizationIdOrSlug/integrations/$integrationId/channels/',
      {path: {organizationIdOrSlug: slug, integrationId: workspaceId}, staleTime: 0}
    )
  );
  const channelOptions = channels.data?.results ?? [];
  const id = draft?.method === 'id' ? draft.recipient : undefined;
  const selectedChannel = channelOptions.find(option => option.id === id);
  const name = selectedChannel?.display ?? savedName ?? draft?.recipient ?? '';
  const hasSuggestions = !showIdInput && channelOptions.length > 0;

  function updateRecipient(value: string) {
    if (!value && !hasSavedDestination) {
      onChange(null);
      return;
    }

    const channelId = showIdInput
      ? value
      : channelOptions.find(option => option.display === value)?.id;
    onChange({
      integrationId: workspaceId,
      method: channelId === undefined ? 'name' : 'id',
      recipient: channelId ?? value,
    });
  }

  function toggleIdInput() {
    if (!showIdInput && draft?.method === 'name') {
      onChange(hasSavedDestination ? {...draft, method: 'id', recipient: ''} : null);
    }
    onShowIdInputChange(!showIdInput);
  }

  return (
    <Stack gap="xs" width="100%">
      <InputGroup>
        <InputGroup.Input
          key={showIdInput ? 'id' : 'name'}
          autoFocus={showIdInput}
          aria-label={
            showIdInput ? t('Slack channel or user ID') : t('Slack channel or user name')
          }
          aria-invalid={!!errorId}
          aria-describedby={errorId}
          autoComplete="off"
          spellCheck={false}
          list={hasSuggestions ? suggestionsId : undefined}
          placeholder={
            showIdInput
              ? t('Paste a Slack channel or user ID')
              : t('Search channels or enter a name')
          }
          value={showIdInput ? (id ?? '') : name}
          onChange={event => updateRecipient(event.target.value)}
        />
        {removeButton && (
          <InputGroup.TrailingItems>{removeButton}</InputGroup.TrailingItems>
        )}
      </InputGroup>
      {hasSuggestions && (
        <datalist id={suggestionsId}>
          {channelOptions.map(channel => (
            <option key={channel.id} value={channel.display} />
          ))}
        </datalist>
      )}
      <Flex>
        <Button size="zero" variant="link" onClick={toggleIdInput}>
          {showIdInput ? t('Search by name') : t('Use a Slack ID')}
        </Button>
      </Flex>
      {!showIdInput && channels.isError && (
        <Text size="sm" variant="muted" role="status">
          {t('Could not load channels. Enter a name or ID to continue.')}
        </Text>
      )}
    </Stack>
  );
}
