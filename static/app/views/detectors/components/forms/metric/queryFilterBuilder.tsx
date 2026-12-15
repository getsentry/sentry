import {useMemo} from 'react';

import {Container, Stack} from '@sentry/scraps/layout';
import {Tooltip} from '@sentry/scraps/tooltip';

import {t} from 'sentry/locale';
import {
  SectionLabel,
  SectionLabelSecondary,
} from 'sentry/views/detectors/components/forms/sectionLabel';
import {getDatasetConfig} from 'sentry/views/detectors/datasetConfig/getDatasetConfig';
import {DetectorDataset} from 'sentry/views/detectors/datasetConfig/types';

import {useMetricDetectorForm, useMetricDetectorFormField} from './metricFormFields';

export function DetectorQueryFilterBuilder() {
  const form = useMetricDetectorForm();
  const dataset = useMetricDetectorFormField('dataset');
  const projectId = useMetricDetectorFormField('projectId');
  const environment = useMetricDetectorFormField('environment');
  const datasetConfig = getDatasetConfig(dataset);
  const SearchBar = datasetConfig.SearchBar;
  const projectIds = useMemo(() => (projectId ? [Number(projectId)] : []), [projectId]);

  return (
    <form.AppField name="query">
      {field => (
        <Stack gap="xs" flex={1} paddingBottom="md">
          <Container>
            <Tooltip
              title={t(
                'Filter down your search here. You can add multiple queries to compare data for each overlay.'
              )}
              showUnderline
            >
              <SectionLabel>{t('Filter')}</SectionLabel>
            </Tooltip>{' '}
            <SectionLabelSecondary>({t('optional')})</SectionLabelSecondary>
          </Container>
          <field.Base<HTMLDivElement> disabled={dataset === DetectorDataset.TRANSACTIONS}>
            {({disabled, name, ...fieldProps}) => (
              <Container {...fieldProps} flex={1} minWidth={0} tabIndex={-1}>
                <SearchBar
                  initialQuery={field.state.value}
                  projectIds={projectIds}
                  onClose={field.handleChange}
                  onSearch={field.handleChange}
                  dataset={datasetConfig.getDiscoverDataset()}
                  environment={environment}
                  disabled={disabled}
                />
              </Container>
            )}
          </field.Base>
        </Stack>
      )}
    </form.AppField>
  );
}
