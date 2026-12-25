import type {DistributedOmit} from 'type-fest';

import type {InputFieldProps} from '@sentry/scraps/form/field/inputField';
import {MaskedField} from '@sentry/scraps/form/field/maskedField';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {passwordManagerIgnoreProps} from '../../input/passwordManagerIgnoreProps';

type SecretFieldProps = DistributedOmit<InputFieldProps, 'type' | 'autoComplete'>;

/**
 * A credential for another service, such as an API key or client secret. For
 * the password people sign in with, use `PasswordField`.
 */
export function SecretField(props: SecretFieldProps) {
  const {t} = useTranslation();

  return (
    <MaskedField
      {...props}
      {...passwordManagerIgnoreProps}
      // Browsers ignore the opt-out above and often ignore `off`. This
      // discourages them from filling in a saved sign-in password.
      autoComplete="new-password"
      showLabel={t('Show secret')}
      hideLabel={t('Hide secret')}
    />
  );
}
