import {CompositeSelect} from '@sentry/scraps/compactSelect';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';

import {t} from 'sentry/locale';
import {
  CHAT_MODELS,
  getChatModel,
  getReasoningEffortLabel,
  type ChatModelSelection,
} from 'sentry/views/seerExplorer/chatModels';

interface ChatModelPickerProps {
  onChange: (selection: ChatModelSelection) => void;
  selection: ChatModelSelection;
}

/**
 * Picks the model and reasoning effort for the next message. The effort choices, and the
 * effort a newly picked model starts on, come from that model.
 */
export function ChatModelPicker({selection, onChange}: ChatModelPickerProps) {
  const model = getChatModel(selection.model);
  const modelLabel = model?.label ?? selection.model;
  const effortLabel = getReasoningEffortLabel(selection.reasoning_effort);

  return (
    <CompositeSelect
      size="sm"
      position="top-end"
      preventOverflowOptions={{boundary: document.body}}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          size="zero"
          variant="transparent"
          aria-label={t('Model: %s, effort: %s', modelLabel, effortLabel)}
        >
          {`${modelLabel} · ${effortLabel}`}
        </OverlayTrigger.Button>
      )}
    >
      <CompositeSelect.Region
        label={t('Model')}
        value={selection.model}
        onChange={option => {
          const picked = getChatModel(option.value);
          if (picked) {
            onChange({model: picked.alias, reasoning_effort: picked.defaultEffort});
          }
        }}
        options={CHAT_MODELS.map(chatModel => ({
          value: chatModel.alias,
          label: chatModel.label,
        }))}
      />
      <CompositeSelect.Region
        label={t('Effort')}
        value={selection.reasoning_effort}
        onChange={option => onChange({...selection, reasoning_effort: option.value})}
        options={(model?.efforts ?? [selection.reasoning_effort]).map(effort => ({
          value: effort,
          label: getReasoningEffortLabel(effort),
        }))}
      />
    </CompositeSelect>
  );
}
