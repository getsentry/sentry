import type * as React from 'react';
import {VisuallyHidden} from '@react-aria/visually-hidden';
import {IconWarning} from '@sentry/icons/warning';

import {useFieldContext} from '@sentry/scraps/form/formContext';
import {RequiredIndicator} from '@sentry/scraps/form/icons';
import {DisabledTip, InfoText} from '@sentry/scraps/info';
import {Container, Flex} from '@sentry/scraps/layout';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

import {useErrorId, useFieldId, useHintTextId, useLabelId} from './fieldIds';
import {useGroupContext} from './groupContext';

function HintText(props: {children: React.ReactNode}) {
  const id = useHintTextId();

  return (
    <Container width="fit-content">
      {containerProps => (
        <Text {...containerProps} size="sm" variant="muted" id={id}>
          {props.children}
        </Text>
      )}
    </Container>
  );
}

function Label(props: {
  children: React.ReactNode;
  description?: React.ReactNode;
  required?: boolean;
}) {
  const fieldId = useFieldId();
  const hintTextId = useHintTextId();
  const labelId = useLabelId();
  const isGroup = useGroupContext();
  const {t} = useTranslation();

  const labelContent = props.description ? (
    <InfoText title={props.description} aria-label={t('Field description')}>
      {props.children}
    </InfoText>
  ) : (
    props.children
  );

  const labelProps = isGroup
    ? {as: 'span' as const, cursor: 'default' as const, id: labelId}
    : {as: 'label' as const, htmlFor: fieldId, id: labelId};

  return (
    <Container width="fit-content">
      {containerProps => (
        <Flex gap="xs">
          <Text {...containerProps} {...labelProps} bold={false}>
            {labelContent}
          </Text>
          {props.required ? <RequiredIndicator /> : null}
          {/* Visually hidden text maintains aria-describedby linkage */}
          {props.description ? (
            <VisuallyHidden id={hintTextId}>{props.description}</VisuallyHidden>
          ) : null}
        </Flex>
      )}
    </Container>
  );
}

function FieldStatus({disabled, error}: {disabled?: boolean | string; error?: string}) {
  const field = useFieldContext();
  const errorId = useErrorId();

  const errorMessage =
    error ??
    (field.state.meta.isValid
      ? undefined
      : field.state.meta.errors.map((e: Error | undefined) => e?.message).join(','));

  if (errorMessage) {
    return (
      <Flex flexShrink={0}>
        <Tooltip
          id={errorId}
          position="bottom"
          title={errorMessage}
          forceVisible
          skipWrapper
        >
          <IconWarning variant="danger" size="sm" />
        </Tooltip>
      </Flex>
    );
  }

  const disabledReason = typeof disabled === 'string' ? disabled : undefined;

  if (disabledReason) {
    return <DisabledTip title={disabledReason} size="sm" />;
  }

  return null;
}

export function FieldMeta() {
  return null;
}

FieldMeta.Label = Label;
FieldMeta.HintText = HintText;
FieldMeta.Status = FieldStatus;
