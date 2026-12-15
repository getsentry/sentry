export function a(value = 0) {
  return value;
}

export function withOptions({value = 5}: {value?: number}) {
  return value;
}

export function Component({value = 5}: {value?: number}) {
  return value;
}

function defaulted(value = 10) {
  return value;
}

// oxlint-disable-next-line eslint-js/no-restricted-syntax -- Exercise default resolution through a local export specifier.
export {defaulted as default};
