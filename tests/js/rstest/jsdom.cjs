// Install on each worker's jsdom before Rstest creates the per-file VM.
// setWindowLocation needs the real JSDOM instance to change origins.
const {JSDOM} = require('jsdom');
const getContext = JSDOM.prototype.getInternalVMContext;
JSDOM.prototype.getInternalVMContext = function () {
  this.window.jsdom = this;
  return getContext.call(this);
};
