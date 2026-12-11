import {Fragment, lazy, Suspense, useState} from 'react';
import {useTheme} from '@emotion/react';
import {IconHide} from '@sentry/icons/hide';
import {IconShow} from '@sentry/icons/show';
import {useDebouncedValue} from '@tanstack/react-pacer';
import {AnimatePresence, motion} from 'motion/react';
import type {DistributedOmit} from 'type-fest';

import {Button} from '@sentry/scraps/button';
import {InputField} from '@sentry/scraps/form/field/inputField';
import {Flex} from '@sentry/scraps/layout';
import {ProgressRing} from '@sentry/scraps/progressRing';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import type {InputFieldProps} from './inputField';

// zxcvbn ships a large dictionary, so load it only when a meter renders.
const PasswordStrengthRing = lazy(() =>
  import('./passwordStrength').then(module => ({default: module.PasswordStrengthRing}))
);

const MotionFlex = motion.create(Flex);

type PasswordFieldProps = DistributedOmit<InputFieldProps, 'type' | 'trailingItems'> & {
  /**
   * Shows a button that reveals the password as plain text.
   *
   * @default true
   */
  allowShowHide?: boolean;
  /**
   * Shows a password strength meter in the field once something is typed. Use
   * it where people choose a new password, such as sign up and password reset.
   */
  showStrength?: boolean;
};

export function PasswordField({
  allowShowHide = true,
  showStrength,
  ...props
}: PasswordFieldProps) {
  const [isFieldVisible, setisFieldVisible] = useState(false);
  const {t} = useTranslation();
  const theme = useTheme();

  return (
    <InputField
      {...props}
      type={allowShowHide && isFieldVisible ? 'text' : 'password'}
      trailingItems={
        <Fragment>
          <AnimatePresence initial={false}>
            {showStrength && props.value !== '' && (
              <MotionFlex
                key="strength"
                initial={{opacity: 0}}
                animate={{opacity: 1}}
                exit={{opacity: 0}}
                transition={theme.motion.framer.smooth.fast}
              >
                <PasswordStrengthIndicator value={props.value} />
              </MotionFlex>
            )}
          </AnimatePresence>
          {allowShowHide && (
            <Button
              size="xs"
              variant="transparent"
              icon={isFieldVisible ? <IconShow size="xs" /> : <IconHide size="xs" />}
              aria-label={isFieldVisible ? t('Hide password') : t('Show password')}
              onClick={() => setisFieldVisible(v => !v)}
            />
          )}
        </Fragment>
      }
    />
  );
}

function PasswordStrengthIndicator({value}: {value: string}) {
  const [debouncedValue] = useDebouncedValue(value, {wait: 100});
  const {t} = useTranslation();

  return (
    <Suspense
      fallback={
        <ProgressRing
          role="progressbar"
          aria-label={t('Password strength')}
          aria-valuenow={0}
          aria-valuemin={0}
          aria-valuemax={5}
          aria-valuetext={t('No password entered')}
          value={0}
          maxValue={5}
          size={18}
        />
      }
    >
      <PasswordStrengthRing value={debouncedValue} />
    </Suspense>
  );
}
