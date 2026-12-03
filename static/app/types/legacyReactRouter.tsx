/**
 * These are vendored from react-router v3
 *
 * Remove these legacy route types after callers migrate to native router matches.
 */
interface IndexRouteProps<Props = any> {
  component?: React.ComponentType<any> | undefined;
  props?: Props | undefined;
}

interface RouteProps<Props = any> extends IndexRouteProps<Props> {
  children?: React.ReactNode;
  path?: string | undefined;
}

export interface PlainRoute<Props = any> extends RouteProps<Props> {
  childRoutes?: PlainRoute[] | undefined;
  indexRoute?: PlainRoute | undefined;
}
