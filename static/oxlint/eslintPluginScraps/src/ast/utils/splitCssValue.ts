/**
 * Split a CSS value into its top-level components, such as the four lengths of
 * `margin: 4px 8px 4px 8px` or the color in `box-shadow: 0 1px rgba(0, 0, 0, 0.1)`.
 *
 * Function arguments and `${}` interpolations stay inside one component.
 */
export function splitCssValue(value: string): Array<{index: number; text: string}> {
  const components: Array<{index: number; text: string}> = [];
  let depth = 0;
  let start = -1;
  for (let index = 0; index <= value.length; index++) {
    if (depth === 0 && value.startsWith('/*', index)) {
      if (start !== -1) {
        components.push({index: start, text: value.slice(start, index)});
        start = -1;
      }
      const end = value.indexOf('*/', index + 2);
      index = end === -1 ? value.length : end + 1;
      continue;
    }
    const char = value[index];
    if (char === undefined || (depth === 0 && /[\s,/]/.test(char))) {
      if (start !== -1) {
        components.push({index: start, text: value.slice(start, index)});
        start = -1;
      }
      continue;
    }
    if (start === -1) {
      start = index;
    }
    if (char === '(' || char === '{') {
      depth++;
    } else if ((char === ')' || char === '}') && depth > 0) {
      depth--;
    }
  }
  return components;
}
