import {useTheme} from '@emotion/react';

import {darkThemes, lightTheme} from './theme';

export const useInvertedTheme = () => {
  const theme = useTheme();
  return theme.type === 'light' ? darkThemes[theme.themeDark ?? 'default'] : lightTheme;
};
