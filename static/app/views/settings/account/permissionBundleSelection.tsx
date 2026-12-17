import {Fragment} from 'react';
import {useQuery} from '@tanstack/react-query';

import {FeatureBadge} from '@sentry/scraps/badge';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Select} from '@sentry/scraps/select';
import {Text} from '@sentry/scraps/text';

import {FieldGroup} from 'sentry/components/forms/fieldGroup';
import {LoadingError} from 'sentry/components/loadingError';
import {LoadingIndicator} from 'sentry/components/loadingIndicator';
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

  if (isPending) {
    return <LoadingIndicator />;
  }
  if (isError) {
    return <LoadingError onRetry={refetch} />;
  }

  return (
    <Fragment>
      <FieldGroup
        label={
          <Flex align="center" gap="sm">
            {t('Bundles')}
            <FeatureBadge type="beta" />
          </Flex>
        }
        help={t(
          'Sentry manages these bundles. When Sentry adds a permission to a bundle, tokens that hold it get that permission automatically. Your role in each organization still limits what the token can do.'
        )}
      >
        <Select
          multiple
          aria-label={t('Bundles')}
          placeholder={t('Choose bundles')}
          value={selected}
          options={Object.entries(bundles).map(([scope, bundle]) => ({
            value: scope,
            label: bundle.label,
          }))}
          onChange={options => onChange(options.map(option => option.value))}
        />
      </FieldGroup>
      {selected.flatMap(scope => {
        const bundle = bundles[scope];
        if (!bundle) {
          return [];
        }
        return (
          <Stack key={scope} gap="md" padding="xl" borderBottomColor="secondary">
            <Stack gap="xs">
              <Text>{bundle.label}</Text>
              <Text size="sm" variant="muted">
                {bundle.description}
              </Text>
            </Stack>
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
        );
      })}
    </Fragment>
  );
}
