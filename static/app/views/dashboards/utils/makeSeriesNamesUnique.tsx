/**
 * Charts key legend selection, colors, and tooltips by series name, so every
 * series in a widget needs its own. A widget can still produce the same name
 * twice, such as when the "Other" series and a group without group-by values
 * both fall back to the y-axis. Keep the first name and number later repeats.
 */
export function makeSeriesNamesUnique(names: readonly string[]): string[] {
  const takenNames = new Set(names);
  const seenNames = new Set<string>();

  return names.map(name => {
    if (!seenNames.has(name)) {
      seenNames.add(name);
      return name;
    }

    let count = 2;
    while (takenNames.has(`${name} (${count})`)) {
      count++;
    }
    const uniqueName = `${name} (${count})`;
    takenNames.add(uniqueName);
    return uniqueName;
  });
}
