import {css} from '@emotion/react';

export const widgetViewerModalCss = css`
  width: 100%;
  height: 100%;

  /* Override the modal's top margin at every container width. */
  && {
    margin-top: 0;
  }

  [data-modal-content] {
    height: 100%;
    display: grid;
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: auto minmax(0, 1fr) auto;
  }
`;
