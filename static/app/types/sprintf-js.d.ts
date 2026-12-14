declare module 'sprintf-js' {
  type Placeholder = Array<string | string[] | undefined>;

  export const sprintf: {
    (format: string, ...args: unknown[]): string;
    format(parseTree: Array<string | Placeholder>, argv: ArrayLike<unknown>): string;
    parse(format: string): Array<string | Placeholder>;
  };
}
