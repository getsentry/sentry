import {useId, type ComponentType} from 'react';
import {SvgIcon, type SVGIconProps} from '@sentry/icons/svgIcon';
import {useIconDefaults} from '@sentry/icons/useIconDefaults';

/** Icons draw in a 16×16 viewBox. */
const VIEWBOX_SIZE = 16;
/** Slash width, and the gap cut on each side of it, in rendered pixels. */
const SLASH_PX = 1.5;
const GAP_PX = 1.5;

interface CrossedOutIconProps extends SVGIconProps {
  icon: ComponentType<SVGIconProps>;
}

/**
 * Draws `icon` with a 45° slash across it, top left to bottom right, for
 * something that is turned off. The slash is cut out of the icon with a mask,
 * so the gap around it is transparent on any background.
 */
export function CrossedOutIcon({icon: Icon, ...props}: CrossedOutIconProps) {
  // Mask ids are document-wide, so each icon needs its own. useId's colons
  // aren't valid in every url(#…) reference.
  const maskId = `crossed-out-${useId().replace(/[^\w-]/g, '')}`;
  const {size = 'md', legacySize, variant} = useIconDefaults(props);

  // The slash and gap keep their pixel widths at every icon size.
  const unitsPerPx =
    VIEWBOX_SIZE / Number.parseFloat(legacySize ?? SvgIcon.ICON_SIZES[size]);
  const slashWidth = SLASH_PX * unitsPerPx;
  const gapWidth = slashWidth + 2 * GAP_PX * unitsPerPx;
  // Round ends, like the strokes in the icon set, inset so they stay in the box.
  const capRadius = slashWidth / 2;
  const slashLength = (VIEWBOX_SIZE - 2 * capRadius) * Math.SQRT2 + slashWidth;
  const center = VIEWBOX_SIZE / 2;
  const diagonal = `rotate(45 ${center} ${center})`;

  return (
    <SvgIcon {...props}>
      <defs>
        <mask
          id={maskId}
          maskUnits="userSpaceOnUse"
          x="0"
          y="0"
          width={VIEWBOX_SIZE}
          height={VIEWBOX_SIZE}
        >
          <rect width={VIEWBOX_SIZE} height={VIEWBOX_SIZE} fill="white" />
          <rect
            x={center - VIEWBOX_SIZE}
            y={center - gapWidth / 2}
            width={2 * VIEWBOX_SIZE}
            height={gapWidth}
            transform={diagonal}
            fill="black"
          />
        </mask>
      </defs>
      <g mask={`url(#${maskId})`}>
        {/* Sized in the outer icon's units, so it fills the same box. */}
        <Icon legacySize={String(VIEWBOX_SIZE)} variant={variant} role="presentation" />
      </g>
      {/* Filled rather than stroked, so it takes the icon's own fill and variant. */}
      <rect
        data-test-id="cross-out"
        x={center - slashLength / 2}
        y={center - slashWidth / 2}
        width={slashLength}
        height={slashWidth}
        rx={capRadius}
        transform={diagonal}
      />
    </SvgIcon>
  );
}
