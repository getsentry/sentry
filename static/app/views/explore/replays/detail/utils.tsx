export function operationName(op: string) {
  return op.split('.')?.[1] ?? op;
}
