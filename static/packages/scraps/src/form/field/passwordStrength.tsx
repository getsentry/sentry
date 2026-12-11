import {css, useTheme, type Theme} from '@emotion/react';
import zxcvbn from 'zxcvbn';

import {ProgressRing} from '@sentry/scraps/progressRing';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

/**
 * zxcvbn scores range from 0 to 4. The ring fills one extra step so that even
 * the weakest password shows some progress.
 */
const MAX_PASSWORD_STRENGTH = 5;

export function PasswordStrengthRing({value}: {value: string}) {
  const theme = useTheme();
  const {t} = useTranslation();
  const strength = getPasswordStrength(value, theme);

  const labels = [
    t('Very Weak'),
    t('Very Weak'),
    t('Weak'),
    t('Strong'),
    t('Very Strong'),
  ] as const;

  return (
    <ProgressRing
      role="progressbar"
      aria-label={t('Password strength')}
      aria-valuenow={strength ? strength.score + 1 : 0}
      aria-valuemin={0}
      aria-valuemax={MAX_PASSWORD_STRENGTH}
      aria-valuetext={strength ? labels[strength.score] : t('No password entered')}
      value={strength ? strength.score + 1 : 0}
      maxValue={MAX_PASSWORD_STRENGTH}
      progressColor={strength?.color}
      text={strength?.grade}
      // oxlint-disable-next-line react/todo
      textCss={() => css`
        font-family: ${theme.font.family.mono};
        font-size: 9px;
        font-weight: 700;
      `}
      size={18}
      animate
    />
  );
}

function getPasswordStrength(value: string, theme: Theme) {
  if (!value) {
    return null;
  }

  const {score} = zxcvbn(value);
  const colors = [
    theme.colors.red400,
    theme.colors.red400,
    theme.colors.yellow400,
    theme.colors.green400,
    theme.colors.green400,
  ] as const;
  const grades = ['F', 'D', 'C', 'B', 'A'] as const;

  return {score, color: colors[score], grade: grades[score]};
}
