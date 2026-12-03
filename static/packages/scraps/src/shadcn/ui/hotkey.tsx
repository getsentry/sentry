import type {ComponentProps} from 'react';

import {Hotkey, useHotkeys} from '@sentry/scraps/hotkey';

export {Hotkey, useHotkeys};
export type HotkeyProps = ComponentProps<typeof Hotkey>;
