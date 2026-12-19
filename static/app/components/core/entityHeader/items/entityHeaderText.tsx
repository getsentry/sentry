import type {DistributedPick} from 'type-fest';

import {InfoText} from '@sentry/scraps/info';
import type {LinkDestination} from '@sentry/scraps/link';
import {ExternalLink, Link} from '@sentry/scraps/link';
import type {TextProps} from '@sentry/scraps/text';
import {Text} from '@sentry/scraps/text';
import {Tooltip} from '@sentry/scraps/tooltip';
import {useTranslation} from '@sentry/scraps/translation/useTranslation';

/**
 * Narrower than `ContentVariant`, because a tooltipped value also colours its
 * underline and `Tooltip` takes a smaller set. `muted` stands in for
 * `secondary`; left out are `accent`, which would read as a link, and
 * `promotion`.
 */
export type EntityHeaderTextVariant =
  | 'primary'
  | 'muted'
  | 'danger'
  | 'success'
  | 'warning';

/**
 * The typography header text takes from the item it belongs to, as `Text`
 * props. Typography constants should `satisfies` this, so a prop the text
 * would not apply fails to type-check rather than being dropped.
 */
export type EntityHeaderTextTypography = DistributedPick<
  TextProps<'span'>,
  'bold' | 'density' | 'ellipsis' | 'size' | 'tabular' | 'wrap'
>;

/**
 * How a run of header text behaves: whether it navigates, and whether it
 * explains. Only text takes a colour, since a link is always accent, so its
 * colour says it navigates. Only a link takes a name of its own.
 */
export type EntityHeaderTextBehavior = {
  /**
   * Attaches to the link itself rather than wrapping it in `InfoText`, which
   * would put a second tab stop inside the anchor.
   */
  tooltip?: React.ReactNode;
} & (
  | {type: 'text'; variant?: EntityHeaderTextVariant}
  | ({
      type: 'link';
      'aria-label'?: string;
      onClick?: React.MouseEventHandler<HTMLAnchorElement>;
    } & LinkDestination)
);

/**
 * Takes the destination from something that carries one among other fields,
 * so a title, stat half or metadata item hands over where it leads and
 * nothing else.
 */
export function toLinkDestination(source: LinkDestination): LinkDestination {
  return source.externalHref === undefined
    ? {to: source.to}
    : {externalHref: source.externalHref};
}

interface EntityHeaderDestinationLinkProps {
  children: React.ReactNode;
  destination: LinkDestination;
  'aria-label'?: string;
  className?: string;
  onClick?: React.MouseEventHandler<HTMLAnchorElement>;
}

/**
 * One link for every destination the header takes: `to` routes inside the
 * product, `externalHref` opens outside it in a new tab. The two draw the
 * same, so the choice is about where the destination lives, not how it looks.
 */
export function EntityHeaderDestinationLink({
  destination,
  ...props
}: EntityHeaderDestinationLinkProps) {
  return destination.externalHref === undefined ? (
    <Link to={destination.to} {...props} />
  ) : (
    <ExternalLink href={destination.externalHref} {...props} />
  );
}

type EntityHeaderTextProps = EntityHeaderTextTypography & {
  behavior: EntityHeaderTextBehavior;
  children: React.ReactNode;
};

/**
 * A run of header text that may navigate and may explain. A link is accent,
 * a tooltip adds an underline, and one that does both is both.
 */
export function EntityHeaderText({
  behavior,
  children,
  ...typography
}: EntityHeaderTextProps) {
  const {t} = useTranslation();
  if (behavior.type === 'link') {
    return (
      <Text {...typography} variant="accent">
        {textProps => {
          const link = (
            <EntityHeaderDestinationLink
              destination={toLinkDestination(behavior)}
              aria-label={behavior['aria-label']}
              onClick={behavior.onClick}
              {...textProps}
            >
              {children}
            </EntityHeaderDestinationLink>
          );
          return behavior.tooltip ? (
            <Tooltip
              aria-label={typeof children === 'string' ? children : t('Item details')}
              title={behavior.tooltip}
              skipWrapper
              showUnderline
            >
              {link}
            </Tooltip>
          ) : (
            link
          );
        }}
      </Text>
    );
  }

  if (behavior.tooltip) {
    return (
      <InfoText
        {...typography}
        aria-label={typeof children === 'string' ? children : t('Item details')}
        title={behavior.tooltip}
        variant={behavior.variant}
      >
        {children}
      </InfoText>
    );
  }

  return (
    <Text {...typography} variant={behavior.variant}>
      {children}
    </Text>
  );
}
