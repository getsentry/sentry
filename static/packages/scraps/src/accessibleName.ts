export type AccessibleName =
  | {
      /** An accessible name for the control. */
      'aria-label': string;
      'aria-labelledby'?: string;
    }
  | {
      /** IDs of the elements that name the control. */
      'aria-labelledby': string;
      'aria-label'?: string;
    };
