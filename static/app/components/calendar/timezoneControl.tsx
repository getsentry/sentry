import {useId} from 'react';
import styled from '@emotion/styled';

import {formatTimezone, useTimezone} from '@sentry/scraps/dateTime';
import {Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';

import {t} from 'sentry/locale';

import {selectableStyles} from './selectableStyles';

interface TimezoneControlProps {
  /**
   * The moment to name the user's timezone for, since it can depend on daylight saving.
   */
  date: Date;
  onChange: (utc: boolean) => void;
  utc: boolean;
}

/**
 * Switches a picker between the user's timezone and UTC, which are named like in the
 * `RelativeTime` card. Show the same moment in the other timezone when it changes.
 */
export function TimezoneControl({date, utc, onChange}: TimezoneControlProps) {
  const name = useId();
  const timezone = useTimezone();
  const abbreviation = formatTimezone(date.getTime(), timezone);

  if (abbreviation === 'UTC') {
    return <Text size="sm">UTC</Text>;
  }

  return (
    <Flex role="radiogroup" aria-label={t('Timezone')} gap="2xs">
      <Option isSelected={!utc} title={timezone}>
        <Radio type="radio" name={name} checked={!utc} onChange={() => onChange(false)} />
        {abbreviation}
      </Option>
      <Option isSelected={utc}>
        <Radio type="radio" name={name} checked={utc} onChange={() => onChange(true)} />
        UTC
      </Option>
    </Flex>
  );
}

const Option = styled('label')<{isSelected: boolean}>`
  ${selectableStyles}
  position: relative;
  display: flex;
  align-items: center;
  height: ${p => p.theme.form.xs.height};
  margin: 0;
  padding: 0 ${p => p.theme.space.md};
  font-size: ${p => p.theme.form.xs.fontSize};
`;

/**
 * Covers the option, so that assistive technology can find it by touch.
 */
const Radio = styled('input')`
  position: absolute;
  inset: 0;
  appearance: none;
  cursor: inherit;

  && {
    margin: 0;
  }

  &:focus {
    outline: none;
  }
`;
