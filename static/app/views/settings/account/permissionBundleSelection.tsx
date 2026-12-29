import type * as React from 'react';
import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {FeatureBadge} from '@sentry/scraps/badge';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Container, Flex, Stack} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';

export const CUSTOM_PERMISSIONS = 'custom';

type ScopeBundle = {
  description: string;
  label: string;
  permissions: Array<{description: string; label: string; scopes: string[]}>;
};

/**
 * Bundles keyed by their scope, such as `bundle:read_only`. Sentry decides
 * which permissions each bundle includes, so they come from the API.
 */
const scopeBundlesOptions = apiOptions.as<Record<string, ScopeBundle>>()(
  '/scope-bundles/',
  {staleTime: Infinity}
);

export function PermissionBundleIntro() {
  return (
    <Stack gap="md" padding="xl" borderBottomColor="secondary">
      <Text>
        {t(
          'A bundle is a Sentry-managed group of permissions for a common use. Sentry may add permissions to a bundle over time, and tokens that hold it get them automatically.'
        )}
      </Text>
      <Alert variant="info" showIcon>
        {t(
          'Your role still limits every permission. In each organization, the token only gets the permissions your role there already has, even if the bundle includes more.'
        )}
      </Alert>
    </Stack>
  );
}

type RadioItem = (props: {
  children: React.ReactNode;
  value: string;
  description?: React.ReactNode;
}) => React.JSX.Element;

type Props = {
  /**
   * The `Item` from the `field.RadioGroup` that holds the selection.
   */
  Item: RadioItem;
};

/**
 * One option for each Sentry-managed bundle, then custom permissions. Bundles
 * replace custom permissions rather than adding to them.
 */
export function PermissionBundleOptions({Item}: Props) {
  const {data: bundles, isPending, isError, refetch} = useQuery(scopeBundlesOptions);

  return (
    <Stack gap="xl">
      {isPending ? (
        <LoadingIndicator />
      ) : isError ? (
        <LoadingError onRetry={refetch} />
      ) : (
        Object.entries(bundles).map(([scope, bundle]) => (
          <Stack key={scope} gap="sm">
            <Item value={scope} description={bundle.description}>
              <Flex as="span" align="center" gap="sm">
                {bundle.label}
                <FeatureBadge type="experimental" />
              </Flex>
            </Item>
            <Container paddingLeft="3xl">
              <Disclosure size="xs">
                <Disclosure.Title>{t('View permissions')}</Disclosure.Title>
                <Disclosure.Content>
                  <Stack gap="sm">
                    {bundle.permissions.map(permission => (
                      <Stack key={permission.label} gap="2xs">
                        <Text size="sm" bold>
                          {permission.label}
                        </Text>
                        <Text size="sm" variant="muted">
                          {permission.description}
                        </Text>
                      </Stack>
                    ))}
                  </Stack>
                </Disclosure.Content>
              </Disclosure>
            </Container>
          </Stack>
        ))
      )}
      <Item
        value={CUSTOM_PERMISSIONS}
        description={t('Choose individual permissions, up to what your role allows.')}
      >
        {t('Custom')}
      </Item>
    </Stack>
  );
}
