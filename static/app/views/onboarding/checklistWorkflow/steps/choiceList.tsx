import {useId, type ReactNode} from 'react';

import {Tag} from '@sentry/scraps/badge';
import {Container, Flex} from '@sentry/scraps/layout';
import {Radio} from '@sentry/scraps/radio';
import {Text} from '@sentry/scraps/text';

export interface Choice {
  label: string;
  value: string;
  /**
   * A short marker beside the label, like a count.
   */
  badge?: ReactNode;
  /**
   * Secondary detail at the end of the row.
   */
  detail?: ReactNode;
}

interface ChoiceListProps {
  choices: Choice[];
  label: string;
  onChange: (value: string) => void;
  value: string | null;
}

/**
 * A bordered list of radio rows. Native radios keep arrow-key movement and the
 * group semantics without extra code.
 */
export function ChoiceList({choices, label, onChange, value}: ChoiceListProps) {
  const name = useId();

  return (
    <Container
      role="radiogroup"
      aria-label={label}
      borderColor="primary"
      radius="md"
      overflow="hidden"
    >
      {choices.map((choice, index) => (
        <Container
          key={choice.value}
          borderTopColor={index === 0 ? undefined : 'primary'}
        >
          <Flex as="label" align="center" gap="md" padding="lg xl">
            <Radio
              name={name}
              value={choice.value}
              checked={choice.value === value}
              onChange={() => onChange(choice.value)}
            />
            <Flex align="center" gap="sm" flexGrow={1}>
              {/* Rows are labels, which are bold by default. */}
              <Text size="lg" bold={false}>
                {choice.label}
              </Text>
              {choice.badge ? <Tag variant="muted">{choice.badge}</Tag> : null}
            </Flex>
            {choice.detail ? <Text variant="muted">{choice.detail}</Text> : null}
          </Flex>
        </Container>
      ))}
    </Container>
  );
}
