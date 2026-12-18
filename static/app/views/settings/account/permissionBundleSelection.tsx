import {useQuery} from '@tanstack/react-query';

import {Alert} from '@sentry/scraps/alert';
import {FeatureBadge} from '@sentry/scraps/badge';
import {Disclosure} from '@sentry/scraps/disclosure';
import {Flex, Stack} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';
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

type OptionProps = {
  checked: boolean;
  description: string;
  label: React.ReactNode;
  onSelect: () => void;
  textValue: string;
  children?: React.ReactNode;
};

function PermissionOption({
  checked,
  description,
  label,
  onSelect,
  textValue,
  children,
}: OptionProps) {
  return (
    <Stack gap="md" padding="xl" borderBottomColor="secondary">
      <Flex as="label" align="center" gap="lg" margin="0">
        <Radio
          name="token-permissions"
          aria-label={textValue}
          checked={checked}
          onChange={onSelect}
        />
        <Stack gap="xs">
          <Text bold>{label}</Text>
          <Text size="sm" variant="muted" bold={false}>
            {description}
          </Text>
        </Stack>
      </Flex>
      {children}
    </Stack>
  );
}

type Props = {
  onChange: (selection: string) => void;
  /**
   * A bundle scope, `CUSTOM_PERMISSIONS`, or null before the user chooses.
   */
  selected: string | null;
};

/**
 * Pick one Sentry-managed bundle, or custom permissions. Bundles replace
 * custom permissions rather than adding to them.
 */
export function PermissionBundleSelection({selected, onChange}: Props) {
  const {data: bundles, isPending, isError, refetch} = useQuery(scopeBundlesOptions);

  return (
    <Stack>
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
      {isPending ? (
        <LoadingIndicator />
      ) : isError ? (
        <LoadingError onRetry={refetch} />
      ) : (
        Object.entries(bundles).map(([scope, bundle]) => (
          <PermissionOption
            key={scope}
            checked={selected === scope}
            onSelect={() => onChange(scope)}
            textValue={bundle.label}
            label={
              <Flex as="span" align="center" gap="sm">
                {bundle.label}
                <FeatureBadge type="experimental" />
              </Flex>
            }
            description={bundle.description}
          >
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
          </PermissionOption>
        ))
      )}
      <PermissionOption
        checked={selected === CUSTOM_PERMISSIONS}
        onSelect={() => onChange(CUSTOM_PERMISSIONS)}
        textValue={t('Custom')}
        label={t('Custom')}
        description={t('Choose individual permissions, up to what your role allows.')}
      />
    </Stack>
  );
}
