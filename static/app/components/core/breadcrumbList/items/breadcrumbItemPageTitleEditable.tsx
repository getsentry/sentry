import {Container, Flex} from '@sentry/scraps/layout';
import {Heading, Text} from '@sentry/scraps/text';

import {EditableText} from 'sentry/components/editableText';
import {ControlState} from 'sentry/components/forms/fieldGroup/controlState';

import {BreadcrumbLeadingSlot} from './breadcrumbLeadingSlot';

export interface BreadcrumbItemPageTitleEditableProps {
  /** Accessible name for the editable input. */
  'aria-label': string;
  onChange: (value: string) => void;
  value: string;
  /** When true, clearing + blurring cancels the edit instead of erroring. */
  allowEmpty?: boolean;
  autoSelect?: boolean;
  /** Form validation error shown beside the editable title. */
  error?: string | boolean;
  errorMessage?: React.ReactNode;
  isDisabled?: boolean;
  /**
   * Decorative 16×16 leading graphic — a `ProjectsBadge`, avatar, or icon.
   * Rendered aria-hidden inside a fixed-size slot; the label carries the meaning.
   */
  leadingGraphic?: React.ReactNode;
  maxLength?: number;
  placeholder?: string;
}

export function BreadcrumbItemPageTitleEditable({
  error,
  leadingGraphic,
  ...editableTextProps
}: BreadcrumbItemPageTitleEditableProps) {
  return (
    <Flex align="center" gap="sm" height="32px" minWidth="32px">
      {leadingGraphic && <BreadcrumbLeadingSlot>{leadingGraphic}</BreadcrumbLeadingSlot>}
      <Container minWidth={0}>
        <Text as="div" bold>
          <EditableText
            variant="compact"
            {...editableTextProps}
            renderLabel={label => (
              <Heading as="h1" variant="inherit">
                <Text as="span" bold variant="inherit">
                  {label}
                </Text>
              </Heading>
            )}
          />
        </Text>
      </Container>
      <ControlState error={error} />
    </Flex>
  );
}
