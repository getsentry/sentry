import styled from '@emotion/styled';
import {IconClock} from '@sentry/icons/clock';

import {Flex, Stack} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';

import {t} from 'sentry/locale';
import {formatDuration} from 'sentry/utils/duration/formatDuration';
import {EventType, type RecordingFrame} from 'sentry/utils/replays/types';

interface Props {
  frame: RecordingFrame;
  isChecked: boolean;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  radioName: string;
  startTimestampMs: number;
}

export function MutationOption({
  frame,
  startTimestampMs,
  isChecked,
  onChange,
  radioName,
}: Props) {
  const name = frame.type === EventType.FullSnapshot ? t('Full') : t('Incremental');

  const formattedDuration = formatDuration({
    duration: [frame.timestamp - startTimestampMs, 'ms'],
    precision: 'ms',
    style: 'hh:mm:ss.sss',
  });

  const id = `mutation-${formattedDuration}`;

  return (
    <Label htmlFor={id}>
      <Stack gap="xs" align="center">
        <Flex gap="sm" align="center">
          <IconClock variant="primary" size="sm" />
          <span>{formattedDuration}</span>
        </Flex>
        <span>{name}</span>
        <Radio
          id={id}
          aria-label={formattedDuration}
          checked={isChecked}
          name={radioName}
          value={frame.timestamp - startTimestampMs}
          onChange={onChange}
        />
      </Stack>
    </Label>
  );
}

const Label = styled('label')`
  cursor: pointer;
  padding: ${p => p.theme.space.md};
  font-weight: ${p => p.theme.font.weight.sans.regular};
  text-align: left;
`;
