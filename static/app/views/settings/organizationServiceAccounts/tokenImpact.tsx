import {openConfirmModal} from '@sentry/scraps/confirm';
import {Container, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t, tct, tn} from 'sentry/locale';

import type {ServiceAccount, ServiceAccountInput, ServiceAccountToken} from './types';

const MAX_TOKEN_NAMES = 3;

interface ScopeChange {
  scope: string;
  tokens: ServiceAccountToken[];
}

interface TokenImpact {
  /** Tokens have no projects of their own, so a project change reaches all of them. */
  projectTokenCount: number;
  removed: ScopeChange[];
  /** Scopes the tokens were created with that the account gets back. */
  restored: ScopeChange[];
}

function projectsChanged(account: ServiceAccount, input: ServiceAccountInput) {
  if (account.allProjects !== input.allProjects) {
    return true;
  }
  if (input.allProjects) {
    return false;
  }
  const current = new Set(account.projectIds.map(Number));
  return (
    current.size !== input.projectIds.length ||
    input.projectIds.some(projectId => !current.has(projectId))
  );
}

/**
 * A token can use only the scopes it was created with that its account still has, and
 * every project of its account. Returns how saving `input` changes that for `tokens`, or
 * null when it changes nothing.
 */
export function getTokenImpact(
  account: ServiceAccount,
  input: ServiceAccountInput,
  tokens: ServiceAccountToken[],
  now = new Date()
): TokenImpact | null {
  const liveTokens = tokens.filter(
    token => token.dateExpires === null || new Date(token.dateExpires) > now
  );
  const scopeChanges = (from: string[], to: string[]) =>
    from
      .filter(scope => !to.includes(scope))
      .map(scope => ({
        scope,
        tokens: liveTokens.filter(token => token.scopes.includes(scope)),
      }))
      .filter(change => change.tokens.length > 0);

  const impact = {
    removed: scopeChanges(account.scopes, input.scopes),
    restored: scopeChanges(input.scopes, account.scopes),
    projectTokenCount: projectsChanged(account, input) ? liveTokens.length : 0,
  };
  if (
    impact.removed.length === 0 &&
    impact.restored.length === 0 &&
    impact.projectTokenCount === 0
  ) {
    return null;
  }
  return impact;
}

function tokenNames(tokens: ServiceAccountToken[]) {
  const names = tokens.slice(0, MAX_TOKEN_NAMES).map(token => token.name);
  const rest = tokens.length - names.length;
  return rest > 0 ? t('%s and %s more', names.join(', '), rest) : names.join(', ');
}

function TokenImpactMessage({impact}: {impact: TokenImpact}) {
  return (
    <Stack gap="md">
      <Text>{t('Saving changes what this account’s existing tokens can do.')}</Text>
      <Stack as="ul" gap="sm">
        {impact.removed.map(({scope, tokens}) => (
          <Container as="li" key={`removed-${scope}`}>
            <Text>
              {tct('[scope] removed from [count]: [names]', {
                count: tn('%s token', '%s tokens', tokens.length),
                scope: <Text monospace>{scope}</Text>,
                names: tokenNames(tokens),
              })}
            </Text>
          </Container>
        ))}
        {impact.restored.map(({scope, tokens}) => (
          <Container as="li" key={`restored-${scope}`}>
            <Text>
              {tct('[scope] given back to [count] created with it: [names]', {
                count: tn('%s token', '%s tokens', tokens.length),
                scope: <Text monospace>{scope}</Text>,
                names: tokenNames(tokens),
              })}
            </Text>
          </Container>
        ))}
        {impact.projectTokenCount > 0 && (
          <Container as="li">
            <Text>
              {tn(
                'The project change applies to %s token, because tokens use the account’s projects.',
                'The project change applies to all %s tokens, because tokens use the account’s projects.',
                impact.projectTokenCount
              )}
            </Text>
          </Container>
        )}
      </Stack>
      {impact.restored.length > 0 && (
        <Text variant="muted">
          {t(
            'To keep a token from getting a permission back, revoke it and create a new one.'
          )}
        </Text>
      )}
    </Stack>
  );
}

/** Resolves true when the person confirms, false when they cancel or close the modal. */
export function confirmTokenImpact(impact: TokenImpact): Promise<boolean> {
  return new Promise(resolve => {
    openConfirmModal({
      header: t('Change token access?'),
      message: <TokenImpactMessage impact={impact} />,
      confirmText: t('Save Changes'),
      onConfirm: () => resolve(true),
      // Also runs after confirming, when the promise is already resolved.
      onClose: () => resolve(false),
    });
  });
}
