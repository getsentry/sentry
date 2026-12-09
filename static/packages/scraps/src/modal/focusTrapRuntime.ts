export type FocusTrapModule = typeof import('./focusTrap');

// focus-trap is only needed once a modal opens, so it stays out of the initial bundle.
let focusTrapModule: FocusTrapModule | undefined;

/** The focus-trap module, once a modal has loaded it. */
export function getFocusTrap(): FocusTrapModule | undefined {
  return focusTrapModule;
}

export function loadFocusTrap(): Promise<FocusTrapModule> {
  return import('./focusTrap').then(module => {
    focusTrapModule = module;
    return module;
  });
}
