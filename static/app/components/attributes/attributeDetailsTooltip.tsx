import {InfoText} from '@sentry/scraps/info';
import {ExternalLink} from '@sentry/scraps/link';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {
  DEFAULT_TAG_DESCRIPTION,
  getFieldDefinition,
  type GetFieldDefinitionType,
  isTypedTagKey,
} from 'sentry/utils/fields';
import {getAttributeVisibility} from 'sentry/utils/fields/getAttributeVisibility';
import {FieldValueType} from 'sentry/utils/fields/types';
import {useUser} from 'sentry/utils/useUser';

import {AttributeDetails} from './attributeDetails';

export interface AttributeDetailsTooltipProps {
  /**
   * The attribute's canonical key, as the field definition registry names it.
   */
  attributeKey: string;
  /**
   * The registry `attributeKey` is looked up in. An attribute found there is one
   * Sentry defines, so the tooltip credits Sentry for it.
   */
  fieldDefinitionType: GetFieldDefinitionType;
  /**
   * The text rendered inline, when only part of the name belongs there, e.g. one
   * segment of a key the surrounding table already nests.
   */
  children?: React.ReactNode;
  /**
   * The type shown when no field definition supplies one. A definition types an
   * attribute more precisely than its storage does, so it is never overridden.
   */
  defaultValueType?: FieldValueType;
  href?: string;
  isScrubbed?: boolean;
  /**
   * What the attribute is called, when that reads better than its canonical key,
   * e.g. with a `sentry.` prefix or a `tags[…]` wrapper taken off.
   */
  name?: string;
}

/**
 * Renders an attribute's name as the hover target for its details, so the
 * underline marks the name as something to hover rather than just text.
 */
export function AttributeDetailsTooltip({
  attributeKey,
  defaultValueType,
  fieldDefinitionType,
  children,
  href,
  isScrubbed,
  name,
}: AttributeDetailsTooltipProps) {
  const user = useUser();
  // A typed tag key (e.g. `tags[message,string]`) is never looked up by its
  // unwrapped name: a user attribute colliding with a Sentry alias comes back
  // wrapped and must not borrow that alias's definition. Other names fall back to
  // `name` for keys that only differ by a prefix, e.g. `sentry.logger.name`.
  const fieldDefinition =
    getFieldDefinition(attributeKey, fieldDefinitionType) ??
    (name === undefined || isTypedTagKey(attributeKey)
      ? null
      : getFieldDefinition(name, fieldDefinitionType));
  const attributeName = name ?? attributeKey;

  const title = (
    <AttributeDetails
      description={fieldDefinition?.desc ?? DEFAULT_TAG_DESCRIPTION}
      isAddedBySentry={Boolean(fieldDefinition)}
      isInternal={
        user.isStaff && getAttributeVisibility(attributeKey, attributeName) === 'internal'
      }
      isScrubbed={isScrubbed}
      name={attributeName}
      valueType={fieldDefinition?.valueType ?? defaultValueType ?? FieldValueType.STRING}
    />
  );
  const label = children ?? attributeName;

  if (href) {
    // Not InfoText, which would put a second tab stop inside the link.
    return (
      <Text monospace variant="muted">
        {styleProps => (
          <Tooltip
            aria-label={t('Attribute details')}
            title={title}
            skipWrapper
            showUnderline
            underlineColor="muted"
          >
            <ExternalLink href={href} aria-label={attributeName} {...styleProps}>
              {label}
            </ExternalLink>
          </Tooltip>
        )}
      </Text>
    );
  }

  return (
    <InfoText monospace variant="muted" aria-label={t('Attribute details')} title={title}>
      {label}
    </InfoText>
  );
}
