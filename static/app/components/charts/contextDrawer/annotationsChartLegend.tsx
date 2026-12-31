import {ANNOTATION_CATEGORIES} from 'sentry/components/charts/annotations/kinds';
import type {AnnotationCategory} from 'sentry/components/charts/annotations/types';
import {ChartLegend} from 'sentry/components/charts/chartLegend';

import type {AnnotationCategoryColors} from './annotationCategoryColors';

interface AnnotationsChartLegendProps {
  categories: AnnotationCategory[];
  colors: AnnotationCategoryColors;
  onChange: (types: AnnotationCategory[] | null) => void;
  selectedTypes: AnnotationCategory[] | null;
}

export function AnnotationsChartLegend({
  categories,
  colors,
  selectedTypes,
  onChange,
}: AnnotationsChartLegendProps) {
  const selected = Object.fromEntries(
    categories.map(category => [
      category,
      !selectedTypes || selectedTypes.includes(category),
    ])
  );

  return (
    <ChartLegend
      items={categories.map(category => ({
        name: category,
        label: ANNOTATION_CATEGORIES[category].label,
        color: colors[category],
      }))}
      selected={selected}
      onSelectionChange={nextSelected => {
        const nextTypes = categories.filter(category => nextSelected[category]);
        onChange(nextTypes.length === categories.length ? null : nextTypes);
      }}
    />
  );
}
