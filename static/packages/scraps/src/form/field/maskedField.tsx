import {Fragment, useState} from 'react';
import {IconHide} from '@sentry/icons/hide';
import {IconShow} from '@sentry/icons/show';
import type {DistributedOmit} from 'type-fest';

import {Button} from '@sentry/scraps/button';
import {InputField, type InputFieldProps} from '@sentry/scraps/form/field/inputField';

type MaskedFieldProps = DistributedOmit<InputFieldProps, 'type'> & {
  hideLabel: string;
  showLabel: string;
  allowShowHide?: boolean;
};

/** Shared by `PasswordField` and `SecretField`. */
export function MaskedField({
  allowShowHide = true,
  hideLabel,
  showLabel,
  trailingItems,
  ...props
}: MaskedFieldProps) {
  const [isVisible, setIsVisible] = useState(false);

  return (
    <InputField
      {...props}
      type={allowShowHide && isVisible ? 'text' : 'password'}
      trailingItems={
        <Fragment>
          {trailingItems}
          {allowShowHide && (
            <Button
              size="xs"
              variant="transparent"
              icon={isVisible ? <IconShow size="xs" /> : <IconHide size="xs" />}
              aria-label={isVisible ? hideLabel : showLabel}
              onClick={() => setIsVisible(v => !v)}
            />
          )}
        </Fragment>
      }
    />
  );
}
