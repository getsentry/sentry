import {
  getHotkeyManager,
  matchesKeyboardEvent,
  parseHotkey,
  type HotkeyChord,
  type HotkeyOptions,
  type HotkeyRegistrationHandle,
  type RegisterableHotkey,
  type UseHotkeyCommonOptions,
  type UseHotkeyDefinition,
} from '@tanstack/react-hotkeys';

type Target = NonNullable<HotkeyOptions['target']>;
type ResolvedOptions = Omit<UseHotkeyCommonOptions, 'target'> & {target?: Target};

interface Registration {
  handle: HotkeyRegistrationHandle;
  hotkey: UseHotkeyDefinition['hotkey'];
  options: ResolvedOptions;
}

/**
 * A ref target that is still empty skips registration, and no target means the
 * document, as in TanStack's own React adapter.
 */
function resolveOptions(options: UseHotkeyCommonOptions): ResolvedOptions | null {
  const {target, ...rest} = options;
  if (target === undefined) {
    return rest;
  }
  const resolved = target !== null && 'current' in target ? target.current : target;
  return resolved ? {...rest, target: resolved} : null;
}

function isSameOptions(a: ResolvedOptions, b: ResolvedOptions) {
  const keys = Object.keys(a) as Array<keyof ResolvedOptions>;
  return (
    keys.length === Object.keys(b).length && keys.every(key => Object.is(a[key], b[key]))
  );
}

function isSameHotkey(
  a: UseHotkeyDefinition['hotkey'],
  b: UseHotkeyDefinition['hotkey']
) {
  return a === b || JSON.stringify(a) === JSON.stringify(b);
}

/**
 * Keeps one hook's hotkeys registered with TanStack's hotkey manager. A
 * registration is reused while its hotkey and options are unchanged, so only
 * its callback is swapped on re-render.
 */
export function createHotkeyBindings() {
  let registrations: Array<Registration | null> = [];

  return {
    update(
      definitions: readonly UseHotkeyDefinition[],
      commonOptions: UseHotkeyCommonOptions
    ) {
      const next = definitions.map((definition, index) => {
        const previous = registrations[index] ?? null;
        const options = resolveOptions({...commonOptions, ...definition.options});
        const isEmptySequence =
          Array.isArray(definition.hotkey) && definition.hotkey.length === 0;

        if (!options || isEmptySequence) {
          previous?.handle.unregister();
          return null;
        }
        if (
          previous?.handle.isActive &&
          isSameHotkey(previous.hotkey, definition.hotkey) &&
          isSameOptions(previous.options, options)
        ) {
          previous.handle.callback = definition.callback;
          return previous;
        }
        previous?.handle.unregister();
        return {
          hotkey: definition.hotkey,
          options,
          handle: getHotkeyManager().register(
            definition.hotkey as RegisterableHotkey,
            definition.callback,
            options
          ),
        };
      });

      for (const stale of registrations.slice(definitions.length)) {
        stale?.handle.unregister();
      }
      registrations = next;
    },
    destroy() {
      for (const registration of registrations) {
        registration?.handle.unregister();
      }
      registrations = [];
    },
  };
}

function isTextInput(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable || target.matches('input, textarea, select'))
  );
}

/**
 * Runs the hotkeys matching a key press that arrived before the manager had
 * loaded. The press has already been dispatched, so it cannot be cancelled.
 */
export function replayKeyDown(
  event: KeyboardEvent,
  definitions: readonly UseHotkeyDefinition[],
  commonOptions: UseHotkeyCommonOptions
) {
  for (const definition of definitions) {
    const options = {...commonOptions, ...definition.options};
    const {hotkey} = definition;
    if (
      typeof hotkey !== 'string' ||
      options.enabled === false ||
      options.eventType === 'keyup' ||
      options.target !== undefined ||
      (options.ignoreInputs !== false && isTextInput(event.target))
    ) {
      continue;
    }
    const chord = hotkey as HotkeyChord;
    if (matchesKeyboardEvent(event, chord)) {
      definition.callback(event, {
        kind: 'chord',
        hotkey: chord,
        parsedChord: parseHotkey(chord),
      });
    }
  }
}
