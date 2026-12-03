type RelocationState = {localityName: string; orgSlugs: string; promoCode: string};

export type MaybeUpdateRelocationState = {
  localityName?: string;
  orgSlugs?: string;
  promoCode?: string;
};

export type StepProps = {
  existingRelocationUUID: string;
  onComplete: (uuid?: string) => void;
  onUpdateRelocationState: (state: MaybeUpdateRelocationState) => void;
  publicKeys: Map<string, string>;
  relocationState: RelocationState;
};

export type StepDescriptor = {
  Component: React.ComponentType<StepProps>;
  cornerVariant: 'top-right' | 'top-left';
  id: string;
  title: string;
};
