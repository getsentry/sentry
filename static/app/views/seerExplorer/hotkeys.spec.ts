import {matchesKeyboardEvent, resolveHotkeys} from '@sentry/scraps/hotkey';

import {SEER_EXPLORER_HOTKEY} from './hotkeys';

function togglesSeerExplorer(
  init: KeyboardEventInit,
  platform: 'mac' | 'windows'
): boolean {
  const event = new KeyboardEvent('keydown', init);
  return resolveHotkeys(SEER_EXPLORER_HOTKEY, platform).some(hotkey =>
    matchesKeyboardEvent(event, hotkey, platform)
  );
}

describe('SEER_EXPLORER_HOTKEY', () => {
  it.each([
    ['US', {key: '/', code: 'Slash', ctrlKey: true}],
    [
      'German QWERTZ and Spanish',
      {key: '/', code: 'Digit7', ctrlKey: true, shiftKey: true},
    ],
    ['French AZERTY', {key: '/', code: 'Period', ctrlKey: true, shiftKey: true}],
  ])('toggles on %s Ctrl and the key that types /', (_, init) => {
    expect(togglesSeerExplorer(init, 'windows')).toBe(true);
  });

  // With Cmd held, macOS browsers may report the key's base character.
  it.each([
    ['US', {key: '/', code: 'Slash', metaKey: true}],
    [
      'German QWERTZ and Spanish',
      {key: '7', code: 'Digit7', metaKey: true, shiftKey: true},
    ],
    ['French AZERTY', {key: '/', code: 'Period', metaKey: true, shiftKey: true}],
  ])('toggles on %s Cmd and the key that types /', (_, init) => {
    expect(togglesSeerExplorer(init, 'mac')).toBe(true);
  });

  it.each([
    [
      'Dvorak paste without formatting',
      {key: 'V', code: 'Period', ctrlKey: true, shiftKey: true},
      'windows',
    ],
    [
      'Dvorak paste without formatting',
      {key: 'v', code: 'Period', metaKey: true, shiftKey: true},
      'mac',
    ],
    ['Spanish zoom out', {key: '-', code: 'Slash', ctrlKey: true}, 'windows'],
    [
      'US Ctrl+:',
      {key: ':', code: 'Semicolon', ctrlKey: true, shiftKey: true},
      'windows',
    ],
    ['US Ctrl+_', {key: '_', code: 'Minus', ctrlKey: true, shiftKey: true}, 'windows'],
    ['US Ctrl+&', {key: '&', code: 'Digit7', ctrlKey: true, shiftKey: true}, 'windows'],
    [
      'German Ctrl+:',
      {key: ':', code: 'Period', ctrlKey: true, shiftKey: true},
      'windows',
    ],
  ] as const)('leaves %s alone', (_, init, platform) => {
    expect(togglesSeerExplorer(init, platform)).toBe(false);
  });
});
