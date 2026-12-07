import {mutationOptions, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm} from '@sentry/scraps/form';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {canPickSeerChatModel} from 'sentry/utils/seer/canPickSeerChatModel';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {
  chatModelSelectionQueryFilter,
  getChatModel,
  getReasoningEffortLabel,
  useChatModels,
  type ChatModel,
  type ChatModelSelection,
} from 'sentry/views/seerExplorer/chatModels';

const schema = z.object({defaultSeerChatModelSelection: z.string()});

// The select takes one key per option, so each key stands for a model and an effort.
function toKey(selection: {model: string; reasoning_effort: string}): string {
  return `${selection.model}:${selection.reasoning_effort}`;
}

function getSelectionLabel(
  models: readonly ChatModel[],
  selection: ChatModelSelection
): string {
  const modelLabel = getChatModel(models, selection.model)?.label ?? selection.model;
  return `${modelLabel} · ${getReasoningEffortLabel(selection.reasoning_effort)}`;
}

interface Props {
  organization: Organization;
}

/**
 * Sets the model and effort that Slack conversations, and chats by people who haven't
 * picked one, run on, for organizations that pick the chat model.
 */
export function DefaultChatModelField({organization}: Props) {
  const canWrite = useCanWriteSettings();
  const queryClient = useQueryClient();
  const chatModels = useChatModels(organization);

  // Without models chat has no default either, so there is nothing to choose.
  if (!canPickSeerChatModel(organization) || !chatModels?.default_selection) {
    return null;
  }

  const {models} = chatModels;
  const selectionByKey = new Map(
    models.flatMap(model =>
      model.efforts.map(effort => {
        const selection = {model: model.alias, reasoning_effort: effort};
        return [toKey(selection), selection] as const;
      })
    )
  );
  const options = models.map(model => ({
    key: model.alias,
    label: model.label,
    options: model.efforts.map(effort => ({
      value: toKey({model: model.alias, reasoning_effort: effort}),
      label: getReasoningEffortLabel(effort),
    })),
  }));

  const orgEndpoint = getApiUrl('/organizations/$organizationIdOrSlug/', {
    path: {organizationIdOrSlug: organization.slug},
  });
  const mutationOpts = mutationOptions({
    mutationFn: (data: {defaultSeerChatModelSelection: string}) =>
      fetchMutation<Organization>({
        method: 'PUT',
        url: orgEndpoint,
        data: {
          defaultSeerChatModelSelection: selectionByKey.get(
            data.defaultSeerChatModelSelection
          ),
        },
      }),
    onSuccess: updatedOrganization => {
      updateOrganization(updatedOrganization);
      // A chat that hasn't picked a model yet starts on the new default.
      void queryClient.invalidateQueries(
        chatModelSelectionQueryFilter(organization.slug)
      );
    },
  });

  // The organization loads separately from the models, so its default may name a model
  // chat no longer offers. Chats then run on the models' default, so we show that.
  const stored = organization.defaultSeerChatModelSelection;
  const storedKey = stored ? toKey(stored) : undefined;
  const initialKey =
    storedKey && selectionByKey.has(storedKey)
      ? storedKey
      : toKey(chatModels.default_selection);

  return (
    <AutoSaveForm
      name="defaultSeerChatModelSelection"
      schema={schema}
      initialValue={initialKey}
      mutationOptions={mutationOpts}
    >
      {field => {
        const selection = selectionByKey.get(field.state.value);
        return (
          <field.Layout.Row
            label={t('Default Chat Model')}
            hintText={t(
              "Seer runs new Slack conversations on this model and effort, and chats by people who haven't picked a model yet. Larger models and higher effort use more tokens."
            )}
          >
            <field.CompactSelect
              value={field.state.value}
              onChange={field.handleChange}
              options={options}
              disabled={!canWrite}
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps}>
                  {selection ? getSelectionLabel(models, selection) : field.state.value}
                </OverlayTrigger.Button>
              )}
            />
          </field.Layout.Row>
        );
      }}
    </AutoSaveForm>
  );
}
