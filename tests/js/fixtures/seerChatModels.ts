import type {ChatModels, ReasoningEffort} from 'sentry/views/seerExplorer/chatModels';

const ALL_EFFORTS: ReasoningEffort[] = ['low', 'medium', 'high', 'xhigh', 'max'];

export function SeerChatModelsFixture(params: Partial<ChatModels> = {}): ChatModels {
  return {
    models: [
      {
        alias: 'opus-5.5',
        label: 'Opus 5.5',
        efforts: ALL_EFFORTS,
        default_effort: 'medium',
      },
      {
        alias: 'sonnet-5.5',
        label: 'Sonnet 5.5',
        efforts: ALL_EFFORTS,
        default_effort: 'medium',
      },
      {
        alias: 'haiku-5.5',
        label: 'Haiku 5.5',
        efforts: ALL_EFFORTS,
        default_effort: 'medium',
      },
    ],
    default_selection: {model: 'sonnet-5.5', reasoning_effort: 'medium'},
    ...params,
  };
}
