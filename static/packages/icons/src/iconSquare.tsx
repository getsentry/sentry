import type {SVGIconProps} from './svgIcon';
import {SvgIcon} from './svgIcon';

/** @tmpUnused */
export function IconSquare(props: SVGIconProps) {
  return (
    <SvgIcon {...props}>
      <path d="M13.25 1C14.2165 1 15 1.7835 15 2.75V13.25C15 14.2165 14.2165 15 13.25 15H2.75C1.7835 15 1 14.2165 1 13.25V2.75C1 1.7835 1.7835 1 2.75 1H13.25ZM2.75 2.5C2.61193 2.5 2.5 2.61193 2.5 2.75V13.25C2.5 13.3881 2.61193 13.5 2.75 13.5H13.25C13.3881 13.5 13.5 13.3881 13.5 13.25V2.75C13.5 2.61193 13.3881 2.5 13.25 2.5H2.75Z" />
    </SvgIcon>
  );
}
