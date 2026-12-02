export type UserSelectValues = {
  MozUserSelect: string | null | undefined;
  msUserSelect: string | null | undefined;
  userSelect: string | null;
  webkitUserSelect: string | null;
};

export const setBodyUserSelect = (nextValues: UserSelectValues): UserSelectValues => {
  // NOTE: Vendor prefixes other than `ms` should begin with a capital letter.
  // ref: https://reactjs.org/docs/dom-elements.html#style

  const style: CSSStyleDeclaration & {MozUserSelect?: string; msUserSelect?: string} =
    document.body.style;

  const previousValues = {
    userSelect: style.userSelect,
    MozUserSelect: style.MozUserSelect,
    msUserSelect: style.msUserSelect,
    webkitUserSelect: style.webkitUserSelect,
  };

  style.userSelect = nextValues.userSelect || '';
  style.MozUserSelect = nextValues.MozUserSelect || '';
  style.msUserSelect = nextValues.msUserSelect || '';
  style.webkitUserSelect = nextValues.webkitUserSelect || '';

  return previousValues;
};
