import {useQuery} from '@tanstack/react-query';

import {FeatureBadge} from '@sentry/scraps/badge';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Switch} from '@sentry/scraps/switch';
import {Text} from '@sentry/scraps/text';

import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
import {Panel} from 'sentry/components/panels/panel';
import {PanelBody} from 'sentry/components/panels/panelBody';
import {PanelHeader} from 'sentry/components/panels/panelHeader';
import {t} from 'sentry/locale';
import {apiOptions} from 'sentry/utils/api/apiOptions';

type ScopeBundle = {
  description: string;
  label: string;
  permissions: Array<{description: string; label: string}>;
};

/**
 * Bundles keyed by their scope, such as `bundle:read_only`. Sentry decides
 * which permissions each bundle includes, so they come from the API.
 */
const scopeBundlesOptions = apiOptions.as<Record<string, ScopeBundle>>()(
  '/scope-bundles/',
  {staleTime: Infinity}
);

type Props = {onChange: (bundles: string[]) => void; selected: string[]};

export function PermissionBundleSelection({selected, onChange}: Props) {
  const {data: bundles, isPending, isError, refetch} = useQuery(scopeBundlesOptions);

  const toggle = (scope: string) =>
    onChange(
      selected.includes(scope)
        ? selected.filter(bundle => bundle !== scope)
        : [...selected, scope]
    );

  return (
    <Panel>
      <PanelHeader>
        <Flex align="center" gap="sm">
          {t('Permission Bundles')}
          <FeatureBadge type="beta" />
        </Flex>
      </PanelHeader>
      <PanelBody>
        <Flex padding="md xl">
          <Text variant="muted" size="sm">
            {t(
              'Sentry manages these bundles. When Sentry adds a permission to a bundle, tokens that hold it get that permission automatically. Your role in each organization still limits what the token can do.'
            )}
          </Text>
        </Flex>
        {isPending ? (
          <LoadingIndicator />
        ) : isError ? (
          <LoadingError onRetry={refetch} />
        ) : (
          Object.entries(bundles).map(([scope, bundle]) => (
            <Stack key={scope} gap="md" padding="xl" borderTopColor="secondary">
              <Flex align="center" justify="between" gap="xl">
                <Stack gap="xs">
                  <Text>{bundle.label}</Text>
                  <Text size="sm" variant="muted">
                    {bundle.description}
                  </Text>
                </Stack>
                <Switch
                  aria-label={bundle.label}
                  checked={selected.includes(scope)}
                  onChange={() => toggle(scope)}
                  size="lg"
                />
              </Flex>
              <Disclosure size="xs">
                <Disclosure.Title>{t('Included permissions')}</Disclosure.Title>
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
            </Stack>
          ))
        )}
      </PanelBody>
    </Panel>
  );
}
