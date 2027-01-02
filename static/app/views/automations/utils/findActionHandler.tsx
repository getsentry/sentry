import {
  ActionType,
  type Action,
  type ActionHandler,
} from 'sentry/types/workflowEngine/actions';

/**
 * Finds the handler that an action can be shown and edited with.
 *
 * Sentry apps with an alert-rule-action component have a handler of their own. The
 * others are only listed as services of the webhook handler, so that is returned for
 * actions that send to them.
 */
export function findActionHandler(
  action: Action,
  availableActions: ActionHandler[]
): ActionHandler | undefined {
  if (action.type !== ActionType.SENTRY_APP) {
    return availableActions.find(handler => handler.type === action.type);
  }

  const sentryAppId = action.config.targetIdentifier;
  if (!sentryAppId) {
    return undefined;
  }

  return (
    availableActions.find(
      handler =>
        handler.type === ActionType.SENTRY_APP && handler.sentryApp?.id === sentryAppId
    ) ??
    availableActions.find(
      handler =>
        handler.type === ActionType.WEBHOOK &&
        handler.services?.some(service => service.sentryAppId === sentryAppId)
    )
  );
}
