import {normalizeRoot} from './normalization';
import type {PathMappingValue} from './type';

export type PathMappingWarning =
  | {sourceRoot: string; stackRoot: string; type: 'catchAll'}
  | {type: 'codeOwner'}
  | {sourceRoot: string; stackRoot: string; type: 'exactInForm'};

type NormalizedRow = {hasCodeOwner: boolean; sourceRoot: string; stackRoot: string};

function deriveWarning(
  row: NormalizedRow,
  index: number,
  rows: NormalizedRow[]
): PathMappingWarning | undefined {
  const {stackRoot, sourceRoot, hasCodeOwner} = row;

  const inFormDuplicate = rows.find(
    (other, i) =>
      i !== index && other.stackRoot === stackRoot && other.sourceRoot === sourceRoot
  );
  if (inFormDuplicate) {
    return {sourceRoot: inFormDuplicate.sourceRoot, stackRoot, type: 'exactInForm'};
  }

  if (hasCodeOwner) {
    return {type: 'codeOwner'};
  }

  if (stackRoot === '' || sourceRoot === '') {
    return {type: 'catchAll', stackRoot, sourceRoot};
  }

  return undefined;
}

export function isExactWarning(
  warning: PathMappingWarning | undefined
): warning is Extract<PathMappingWarning, {type: 'exactInForm'}> {
  return warning?.type === 'exactInForm';
}

export function getPathMappingWarnings(
  values: PathMappingValue[]
): Array<PathMappingWarning | undefined> {
  const rows = values.map(v => ({
    stackRoot: normalizeRoot(v.stackRoot),
    sourceRoot: normalizeRoot(v.sourceRoot),
    hasCodeOwner: v.hasCodeOwner ?? false,
  }));

  return rows.map((row, index) => deriveWarning(row, index, rows));
}

export function hasExactDuplicate(mappings: PathMappingValue[]): boolean {
  return getPathMappingWarnings(mappings).some(isExactWarning);
}
