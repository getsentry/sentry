import type {ListItemProps} from './menu';

/** A choice displayed by Scraps Select. */
export interface SelectValue<T> extends ListItemProps {
  value: T;
  /** Overrides the test ID derived from the option value. */
  'data-test-id'?: string;
  /**
   * Plain text for searching and for labels that contain React elements.
   */
  textValue?: string;
}
