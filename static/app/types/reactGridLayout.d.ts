declare module 'react-grid-layout/build/utils' {
  import type {Layout} from 'react-grid-layout';

  export function compact<T extends Layout>(
    layout: T[],
    compactType: 'horizontal' | 'vertical' | null | undefined,
    cols: number,
    allowOverlap?: boolean | null
  ): Array<
    Omit<Pick<T, keyof T & keyof Layout>, 'x' | 'y' | 'moved' | 'static'> &
      Pick<Layout, 'x' | 'y' | 'moved' | 'static'>
  >;
}
