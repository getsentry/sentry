import {IconGeneric} from '@sentry/icons/generic';
import {SvgIcon} from '@sentry/icons/svgIcon';

import type {IconSize} from '@sentry/scraps/theme';

import type {AvatarSentryApp} from 'sentry/types/integrations';

import {
  Avatar,
  type AvatarProps,
  type GravatarBaseAvatarProps,
  type LetterBaseAvatarProps,
  type UploadBaseAvatarProps,
} from './avatar';

interface SentryAppAvatarProps extends AvatarProps {
  sentryApp: AvatarSentryApp;
  isColor?: boolean;
}

export function SentryAppAvatar({
  sentryApp,
  isColor = true,
  ...props
}: SentryAppAvatarProps) {
  const avatarDetails = sentryApp?.avatars?.find(({color}) => color === isColor);

  // Render the default if there is no existing avatar, or it has been reverted to 'default'
  if (avatarDetails?.avatarType === 'default') {
    return <FallbackAvatar {...props} />;
  }

  const avatarProps = getSentryAppAvatarProps(sentryApp, isColor);

  if (!avatarProps) {
    return <FallbackAvatar {...props} />;
  }

  return <Avatar {...props} {...avatarProps} />;
}

function FallbackAvatar(props: Pick<AvatarProps, 'size' | 'className'>) {
  return (
    <IconGeneric
      size={props.size === undefined ? undefined : getNearestIconSize(props.size)}
      className={props.className}
      data-test-id="default-sentry-app-avatar"
    />
  );
}

function getNearestIconSize(pixels: number): IconSize {
  const distance = (size: IconSize) =>
    Math.abs(Number.parseFloat(SvgIcon.ICON_SIZES[size]) - pixels);
  return (Object.keys(SvgIcon.ICON_SIZES) as IconSize[]).reduce((nearest, size) =>
    distance(size) < distance(nearest) ? size : nearest
  );
}

function getSentryAppAvatarProps(
  sentryApp: AvatarSentryApp,
  isColor: boolean
): UploadBaseAvatarProps | LetterBaseAvatarProps | GravatarBaseAvatarProps | null {
  const identifier = sentryApp.slug;
  const name = sentryApp.name;

  const uploadUrl = sentryApp.avatars?.find(
    ({avatarType, color}) => avatarType === 'upload' && color === isColor
  )?.avatarUrl;

  // If there is no upload URL, return null and fall
  if (!uploadUrl) {
    return null;
  }

  return {type: 'upload', uploadUrl, identifier, name};
}
