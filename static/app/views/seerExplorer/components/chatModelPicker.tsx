import {useTheme} from '@emotion/react';

import {CompositeSelect} from '@sentry/scraps/compactSelect';
import {Flex} from '@sentry/scraps/layout';
import {OverlayTrigger} from '@sentry/scraps/overlayTrigger';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';
import {
  getSeerModel,
  getSeerModelSelectionLabel,
  getReasoningEffortLabel,
  type ReasoningEffort,
  type SeerModel,
  type SeerModelSelection,
} from 'sentry/views/seerExplorer/chatModels';

const DEFAULT_OPTION = 'default';

function getEffortOptionLabel(effort: ReasoningEffort): string {
  switch (effort) {
    case 'low':
      return t('Low effort');
    case 'medium':
      return t('Medium effort');
    case 'high':
      return t('High effort');
    case 'xhigh':
      return t('Extra high effort');
    case 'max':
      return t('Maximum effort');
    default:
      return effort;
  }
}

interface ChatModelPickerProps {
  defaultSelection: SeerModelSelection | undefined;
  /** Whether the default entry is chosen rather than a model. */
  followsDefault: boolean;
  models: readonly SeerModel[];
  /** Called with a hand pick, or with null when the user picks the default. */
  onChange: (selection: SeerModelSelection | null) => void;
  /** Whether the chat has started, so the picker only shows its model and effort. */
  readOnly: boolean;
  selection: SeerModelSelection;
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
  const model = getSeerModel(models, selection.model);
  const modelLabel = model?.label ?? selection.model;
  const effortLabel = getReasoningEffortLabel(selection.reasoning_effort);
  const chosenModelOption = followsDefault ? DEFAULT_OPTION : selection.model;
  const theme = useTheme();

  return (
    <CompositeSelect
      size="sm"
      position="top-end"
      usePortal
      // Seer can sit beside the widget builder, and this menu opens past Seer's edge
      menuZIndex={theme.zIndex.sidebarPanel}
      // Wide enough that the org default's model and effort stay on one line.
      menuMinWidth="220px"
      preventOverflowOptions={{boundary: document.body}}
      disabled={readOnly}
      trigger={triggerProps => (
        <OverlayTrigger.Button
          {...triggerProps}
          size="zero"
          aria-label={t('Model: %s, effort: %s', modelLabel, effortLabel)}
          tooltipProps={
            readOnly
              ? {
                  title: t(
                    'The model is only configurable at the beginning of a conversation'
                  ),
                }
              : undefined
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
          const picked = getSeerModel(models, option.value);
          if (picked) {
            onChange({model: picked.alias, reasoning_effort: picked.default_effort});
          }
        }}
        options={[
          {
            value: DEFAULT_OPTION,
            label: t('Org default'),
            details: defaultSelection
              ? getSeerModelSelectionLabel(models, defaultSelection)
              : undefined,
          },
          ...models.map(seerModel => ({value: seerModel.alias, label: seerModel.label})),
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
          label: getEffortOptionLabel(effort),
        }))}
      />
    </CompositeSelect>
  );
}
