import {useId, useState, type ReactNode, type Ref} from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconClose} from '@sentry/icons/close';
import {skipToken, useInfiniteQuery} from '@tanstack/react-query';

import {Tag} from '@sentry/scraps/badge';
import {Button} from '@sentry/scraps/button';
import {DisplayField, withFieldGroup} from '@sentry/scraps/form';
import {Input, InputGroup} from '@sentry/scraps/input';
import {Flex, Grid, Stack} from '@sentry/scraps/layout';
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
  const hasWorkspaces = workspaces.length > 0;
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
            <AlertTargetTag
              target={{type: ActionType.SLACK, label: savedName}}
              detail={savedWorkspace?.name}
            />
          ) : (
            <Tag variant="muted">{t('Off')}</Tag>
          )}
          {savedName && !savedWorkspace && workspacesLoaded && (
            <Text size="sm" variant="muted">
              {t('Workspace unavailable')}
            </Text>
          )}
        </Flex>
      )}
      {!readOnly && (
        <Grid
          align="start"
          columns={hasWorkspaces ? 'minmax(0, 1fr) minmax(0, 2fr)' : 'minmax(0, 1fr)'}
          gap="sm"
        >
          {hasWorkspaces && (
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
              showIdInput={showIdInput}
              onShowIdInputChange={setShowIdInput}
              onChange={onChange}
              removeButton={removeButton}
            />
          ) : (
            <Flex align="center" gap="sm">
              {hasWorkspaces && (
                <Input
                  aria-label={t('Slack channel or user name')}
                  placeholder={t('Choose a workspace first')}
                  size="sm"
                  disabled
                />
              )}
              {removeButton}
            </Flex>
          )}
          {workspacesLoaded && !hasWorkspaces && (
            <Text size="sm">
              <Link
                to={`/settings/${organization.slug}/integrations/slack/?tab=configurations`}
              >
                {t('Connect Slack')}
              </Link>
            </Text>
          )}
          {workspacesQuery.isError && (
            <Flex column="1 / -1">
              <Button
                size="zero"
                variant="link"
                onClick={() => workspacesQuery.refetch()}
              >
                {t('Retry loading Slack workspaces')}
              </Button>
            </Flex>
          )}
        </Grid>
      )}
      {error && <VisuallyHidden id={errorId}>{error}</VisuallyHidden>}
    </Stack>
  );
}

function SlackRecipientInput({
  draft,
  errorId,
  hasSavedDestination,
  onChange,
  onShowIdInputChange,
  removeButton,
  showIdInput,
  workspaceId,
}: {
  draft: SlackChannelDraft;
  errorId: string | undefined;
  hasSavedDestination: boolean;
  onChange: (draft: SlackChannelDraft) => void;
  onShowIdInputChange: (show: boolean) => void;
  removeButton: ReactNode;
  showIdInput: boolean;
  workspaceId: string;
}) {
  const channelName = draft?.channelName ?? '';
  const channelId = draft?.channelId ?? '';

  function updateRecipient(recipient: string) {
    onChange(
      recipient || hasSavedDestination
        ? {
            integrationId: workspaceId,
            channelName: showIdInput ? '' : recipient,
            channelId: showIdInput ? recipient : '',
          }
        : null
    );
  }

  function toggleIdInput() {
    const nextRecipient = showIdInput ? channelName : channelId;
    if (draft && !nextRecipient) {
      updateRecipient('');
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
          data-1p-ignore
          spellCheck={false}
          size="sm"
          placeholder={
            showIdInput
              ? t('Paste a Slack channel or user ID')
              : t('Enter a channel or user name')
          }
          value={showIdInput ? channelId : channelName}
          onChange={event => updateRecipient(event.target.value)}
          onKeyDown={event => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) {
              event.preventDefault();
            }
          }}
        />
        {removeButton && (
          <InputGroup.TrailingItems>{removeButton}</InputGroup.TrailingItems>
        )}
      </InputGroup>
      <Flex>
        <Button size="zero" variant="link" onClick={toggleIdInput}>
          {showIdInput ? t('Use a Slack name') : t('Use a Slack ID')}
        </Button>
      </Flex>
    </Stack>
  );
}
