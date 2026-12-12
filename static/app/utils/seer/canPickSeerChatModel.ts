import type {Organization} from 'sentry/types/organization';

import {isTokenBilledSeerEnabled} from './isTokenBilledSeerEnabled';

/**
 * Whether the organization picks the model its Seer chats run on. Token-billed organizations
 * pay for the model, so only they pick it, and the rollout flag turns picking off without
 * touching token billing.
 */
export function canPickSeerChatModel(organization: Organization) {
  return (
    isTokenBilledSeerEnabled(organization) &&
    organization.features.includes('seer-chat-model-selection')
  );
}
