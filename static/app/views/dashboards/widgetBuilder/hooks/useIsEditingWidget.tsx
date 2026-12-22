import {useParams} from 'react-router';

export function useIsEditingWidget() {
  const {widgetIndex} = useParams();
  return widgetIndex !== undefined;
}
