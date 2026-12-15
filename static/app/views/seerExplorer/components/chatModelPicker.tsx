import {useTheme} from '@emotion/react';

import {DropdownMenu, type MenuItemProps} from '@sentry/scraps/dropdownMenu';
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
      return t('Max effort');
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
  const theme = useTheme();

  // A click on the chosen entry isn't a pick: it would turn a followed default into a hand
  // pick, or reset a hand-picked effort to the model's default effort.
  const modelItems: MenuItemProps[] = [
    {
      key: DEFAULT_OPTION,
      label: t('Org default'),
      details: defaultSelection
        ? getSeerModelSelectionLabel(models, defaultSelection)
        : undefined,
      isSelected: followsDefault,
      onAction: () => {
        if (!followsDefault) {
          onChange(null);
        }
      },
    },
    ...models.map(seerModel => {
      const isSelected = !followsDefault && seerModel.alias === selection.model;
      return {
        key: `model:${seerModel.alias}`,
        label: seerModel.label,
        isSelected,
        onAction: () => {
          if (!isSelected) {
            onChange({
              model: seerModel.alias,
              reasoning_effort: seerModel.default_effort,
            });
          }
        },
      };
    }),
  ];
  const effortItems: MenuItemProps[] = (
    model?.efforts ?? [selection.reasoning_effort]
  ).map(effort => ({
    key: `effort:${effort}`,
    label: getEffortOptionLabel(effort),
    isSelected: effort === selection.reasoning_effort,
    onAction: () => {
      if (effort !== selection.reasoning_effort) {
        onChange({...selection, reasoning_effort: effort});
      }
    },
  }));

  return (
    <DropdownMenu
      size="sm"
      position="top-end"
      usePortal
      // Seer can sit beside the widget builder, and this menu opens past Seer's edge
      zIndex={theme.zIndex.sidebarPanel}
      // Wide enough that the org default's model and effort stay on one line.
      minMenuWidth={220}
      preventOverflowOptions={{boundary: document.body}}
      isDisabled={readOnly}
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
      items={[
        {key: 'models', label: t('Model'), children: modelItems},
        {
          key: 'efforts',
          label: getEffortOptionLabel(selection.reasoning_effort),
          submenu: true,
          children: effortItems,
        },
      ]}
    />
  );
}
