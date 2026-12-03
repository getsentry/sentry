import {CompositeSelect} from '@sentry/scraps/compactSelect';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {
  getChatModel,
  getReasoningEffortLabel,
  type ChatModel,
  type ChatModelSelection,
} from 'sentry/views/seerExplorer/chatModels';

const DEFAULT_OPTION = 'default';

function getModelLabel(
  models: readonly ChatModel[],
  selection: ChatModelSelection
): string {
  return getChatModel(models, selection.model)?.label ?? selection.model;
}

interface ChatModelPickerProps {
  defaultSelection: ChatModelSelection | undefined;
  /** Whether the default entry is chosen rather than a model. */
  followsDefault: boolean;
  models: readonly ChatModel[];
  /** Called with a hand pick, or with null when the user picks the default. */
  onChange: (selection: ChatModelSelection | null) => void;
  /** Whether the chat has started, so the picker only shows its model and effort. */
  readOnly: boolean;
  selection: ChatModelSelection;
}

/**
 * Picks the model and reasoning effort for a new chat. The effort choices, and the effort
 * a newly picked model starts on, come from that model.
 */
export function ChatModelPicker({
  selection,
  defaultSelection,
  followsDefault,
  models,
  onChange,
  readOnly,
}: ChatModelPickerProps) {
  const model = getChatModel(models, selection.model);
  const modelLabel = getModelLabel(models, selection);
  const effortLabel = getReasoningEffortLabel(selection.reasoning_effort);
  const chosenModelOption = followsDefault ? DEFAULT_OPTION : selection.model;

  return (
    <CompositeSelect
      size="sm"
      position="top-end"
      preventOverflowOptions={{boundary: document.body}}
      disabled={readOnly}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          size="zero"
          aria-label={t('Model: %s, effort: %s', modelLabel, effortLabel)}
          tooltipProps={
            readOnly ? {title: t('A chat keeps its model once it starts')} : undefined
          }
        >
          <Flex as="span" gap="sm" align="center">
            <Text bold>{modelLabel}</Text>
            <Text variant="muted">{effortLabel}</Text>
          </Flex>
        </OverlayTrigger.Button>
      )}
    >
      <CompositeSelect.Region
        label={t('Model')}
        value={chosenModelOption}
        onChange={option => {
          // The list reports a click on the chosen option too, which isn't a pick.
          if (option.value === chosenModelOption) {
            return;
          }
          if (option.value === DEFAULT_OPTION) {
            onChange(null);
            return;
          }
          const picked = getChatModel(models, option.value);
          if (picked) {
            onChange({model: picked.alias, reasoning_effort: picked.default_effort});
          }
        }}
        options={[
          {
            value: DEFAULT_OPTION,
            label: t('Org default'),
            // Picking the default needs its value, which loads with the user's picks.
            disabled: !defaultSelection,
            details: defaultSelection
              ? `${getModelLabel(models, defaultSelection)} · ${getReasoningEffortLabel(defaultSelection.reasoning_effort)}`
              : undefined,
          },
          ...models.map(chatModel => ({value: chatModel.alias, label: chatModel.label})),
        ]}
      />
      <CompositeSelect.Region
        label={t('Effort')}
        value={selection.reasoning_effort}
        onChange={option => {
          if (option.value !== selection.reasoning_effort) {
            onChange({...selection, reasoning_effort: option.value});
          }
        }}
        options={(model?.efforts ?? [selection.reasoning_effort]).map(effort => ({
          value: effort,
          label: getReasoningEffortLabel(effort),
        }))}
      />
    </CompositeSelect>
  );
}
