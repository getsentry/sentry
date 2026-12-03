import {mutationOptions, useQueryClient} from '@tanstack/react-query';
import {z} from 'zod';

import {AutoSaveForm} from '@sentry/scraps/form';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {updateOrganization} from 'sentry/actionCreators/organizations';
import {t} from 'sentry/locale';
import type {Organization} from 'sentry/types/organization';
import {getApiUrl} from 'sentry/utils/api/getApiUrl';
import {fetchMutation} from 'sentry/utils/queryClient';
import {isTokenBilledSeerEnabled} from 'sentry/utils/seer/isTokenBilledSeerEnabled';
import {useCanWriteSettings} from 'sentry/utils/seer/useCanWriteSettings';
import {
  CHAT_MODELS,
  chatModelSelectionQueryFilter,
  DEFAULT_CHAT_MODEL_SELECTION,
  getChatModel,
  getReasoningEffortLabel,
  type ChatModelSelection,
} from 'sentry/views/seerExplorer/chatModels';

const schema = z.object({defaultSeerChatModelSelection: z.string()});

// The select takes one key per option, so each key stands for a model and an effort.
function toKey(selection: {model: string; reasoning_effort: string}): string {
  return `${selection.model}:${selection.reasoning_effort}`;
}

const SELECTION_BY_KEY = new Map<string, ChatModelSelection>(
  CHAT_MODELS.flatMap(model =>
    model.efforts.map(effort => {
      const selection: ChatModelSelection = {
        model: model.alias,
        reasoning_effort: effort,
      };
      return [toKey(selection), selection] as const;
    })
  )
);

const OPTIONS = CHAT_MODELS.map(model => ({
  key: model.alias,
  label: model.label,
  options: model.efforts.map(effort => ({
    value: toKey({model: model.alias, reasoning_effort: effort}),
    label: getReasoningEffortLabel(effort),
  })),
}));

function getSelectionLabel(selection: ChatModelSelection): string {
  const modelLabel = getChatModel(selection.model)?.label ?? selection.model;
  return `${modelLabel} · ${getReasoningEffortLabel(selection.reasoning_effort)}`;
}

interface Props {
  organization: Organization;
}

/**
 * Sets the model and effort that Slack conversations, and chats by people who haven't
 * picked one, run on. Only token-billed organizations pay for and pick the model.
 */
export function DefaultChatModelField({organization}: Props) {
  const canWrite = useCanWriteSettings();
  const queryClient = useQueryClient();

  const orgEndpoint = getApiUrl('/organizations/$organizationIdOrSlug/', {
    path: {organizationIdOrSlug: organization.slug},
  });
  const mutationOpts = mutationOptions({
    mutationFn: (data: {defaultSeerChatModelSelection: string}) =>
      fetchMutation<Organization>({
        method: 'PUT',
        url: orgEndpoint,
        data: {
          defaultSeerChatModelSelection: SELECTION_BY_KEY.get(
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

  if (!isTokenBilledSeerEnabled(organization)) {
    return null;
  }

  // A stored default that chat no longer offers runs on the default, so show that.
  const stored = organization.defaultSeerChatModelSelection;
  const storedKey = stored ? toKey(stored) : undefined;
  const initialKey =
    storedKey && SELECTION_BY_KEY.has(storedKey)
      ? storedKey
      : toKey(DEFAULT_CHAT_MODEL_SELECTION);

  return (
    <AutoSaveForm
      name="defaultSeerChatModelSelection"
      schema={schema}
      initialValue={initialKey}
      mutationOptions={mutationOpts}
    >
      {field => {
        const selection = SELECTION_BY_KEY.get(field.state.value);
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
              options={OPTIONS}
              disabled={!canWrite}
              trigger={triggerProps => (
                <OverlayTrigger.Button {...triggerProps}>
                  {selection ? getSelectionLabel(selection) : field.state.value}
                </OverlayTrigger.Button>
              )}
            />
          </field.Layout.Row>
        );
      }}
    </AutoSaveForm>
  );
}
