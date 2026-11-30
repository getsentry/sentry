// Jest workers otherwise keep running their current test file after Jest is killed.
if (process.send) {
  process.once('disconnect', () => process.exit(1));
}
