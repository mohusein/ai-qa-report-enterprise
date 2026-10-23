const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const ts = require('../frontend/node_modules/typescript');

function load(name, imports = {}, globals = {}) {
  const source = fs.readFileSync(`frontend/src/${name}.ts`, 'utf8');
  const code = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText;
  const context = { exports: {}, require: name => imports[name], ...globals };
  vm.runInNewContext(code, context);
  return context.exports;
}

class Element {
  constructor(tag = 'button', attributes = {}, text = '') {
    this.tagName = tag.toUpperCase(); this.attributes = { ...attributes }; this.textContent = text;
    this.nodeType = 1; this.style = {}; this.hidden = false; this.isConnected = true; this.childNodes = []; this.children = [];
  }
  getAttribute(name) { return this.attributes[name] ?? null; }
  setAttribute(name, value) { this.attributes[name] = value; }
  removeAttribute(name) { delete this.attributes[name]; }
  matches(selector) {
    if (selector === ':disabled') return !!this.disabled;
    if (selector.startsWith('.')) return (this.attributes.class || '').split(' ').includes(selector.slice(1));
    if (selector === '[data-help]') return this.getAttribute('data-help') !== null;
    if (selector === "[data-help='off']") return this.getAttribute('data-help') === 'off';
    if (selector === "[role='tab']") return this.getAttribute('role') === 'tab';
    if (selector === 'a[href]') return this.tagName === 'A' && this.getAttribute('href') !== null;
    return this.tagName.toLowerCase() === selector;
  }
  closest(selector) {
    if (selector.split(',').some(part => this.matches(part.trim()))) return this;
    return this.parent?.closest(selector) || null;
  }
  contains(node) { return !!node && (node === this || this.children.some(child => child.contains(node))); }
  appendChild(node) { this.children.push(node); this.childNodes.push(node); node.parent = this; }
  remove() { this.isConnected = false; this.parent.children = this.parent.children.filter(child => child !== this); }
  getBoundingClientRect() { return this.rect || { left: 100, top: 100, bottom: 140, width: 100, height: 40 }; }
}

const help = load('tooltipHelp', {}, { HTMLElement: Element });

function harness() {
  const listeners = new Map(), windowListeners = new Map(), timers = new Map(); let sequence = 0, mutation;
  const add = map => (name, callback) => { if (!map.has(name)) map.set(name, new Set()); map.get(name).add(callback); };
  const remove = map => (name, callback) => map.get(name)?.delete(callback);
  const doc = {
    body: new Element('body'),
    createElement: tag => new Element(tag),
    getElementById: id => doc.body.children.find(element => element.id === id),
    addEventListener: add(listeners), removeEventListener: remove(listeners),
    defaultView: {
      Element, HTMLElement: Element, innerWidth: 800, innerHeight: 600,
      setTimeout(callback) { timers.set(++sequence, callback); return sequence; }, clearTimeout(id) { timers.delete(id); },
      addEventListener: add(windowListeners), removeEventListener: remove(windowListeners),
      MutationObserver: class { constructor(callback) { mutation = callback; } observe() {} disconnect() { mutation = null; } },
    },
  };
  const controller = load('tooltipController', { './tooltipHelp': help });
  const cleanup = controller.installTooltips(doc);
  const popup = doc.body.children[0];
  const control = (tag, attributes, text) => { const node = new Element(tag, attributes, text); node.ownerDocument = doc; doc.body.appendChild(node); return node; };
  const fire = (name, target, extra = {}) => { for (const callback of listeners.get(name) || []) callback({ target, ...extra }); };
  const flush = () => { const pending = [...timers.values()]; timers.clear(); pending.forEach(callback => callback()); };
  return { doc, popup, control, fire, flush, cleanup, timers, listeners, windowListeners, removed() { mutation?.(); } };
}

test('navigation and controls on each page have useful help, including paid actions', () => {
  for (const label of ['Overview', 'Call evaluations', 'Failed Calls', 'Performance & Insights', 'Reports', 'Transfer QA', 'Dialer intake', 'Settings', 'Timestamp regrading', 'View criterion results', 'Refresh results', 'Date from', 'Revised overall score (%)', 'Ask QA Assistant']) {
    assert.ok(help.helpForLabel(label).length > 30, label);
  }
  assert.match(help.helpForLabel('Regrade call'), /API credits/);
  assert.match(help.helpForLabel('Yes — pull and queue'), /displayed cost/);
  assert.match(help.helpForLabel('Account balance · USD'), /does not charge/);
});

test('keyboard focus associates help without losing existing validation descriptions', () => {
  const h = harness(), input = h.control('input', { 'aria-label': 'Date from', 'aria-describedby': 'date-hint date-error' });
  h.fire('focusin', input);
  assert.equal(h.popup.hidden, false); assert.match(h.popup.textContent, /start date/);
  assert.equal(input.getAttribute('aria-describedby'), `date-hint date-error ${h.popup.id}`);
  h.fire('keydown', input, { key: 'Escape' });
  assert.equal(h.popup.hidden, true); assert.equal(input.getAttribute('aria-describedby'), 'date-hint date-error');
  h.cleanup();
});

test('hover is delayed, disabled controls are explained, and tooltips are hoverable', () => {
  const h = harness(), button = h.control('button', {}, 'Regrade call'); button.disabled = true;
  h.fire('pointerover', button); assert.equal(h.popup.hidden, true); h.flush();
  assert.match(h.popup.textContent, /currently unavailable/);
  h.fire('pointerout', button, { relatedTarget: null });
  h.fire('pointerover', h.popup); h.flush(); assert.equal(h.popup.hidden, false);
  h.fire('pointerout', h.popup, { relatedTarget: null }); h.flush(); assert.equal(h.popup.hidden, true);
  h.cleanup();
});

test('click and Escape dismiss help until a new interaction without intercepting actions', () => {
  const h = harness(), button = h.control('button', {}, 'Regrade call');
  h.fire('focusin', button); h.fire('click', button);
  assert.equal(h.popup.hidden, true); h.fire('pointerover', button); h.flush(); assert.equal(h.popup.hidden, true);
  h.fire('pointerout', button, { relatedTarget: null }); h.flush();
  h.fire('pointerover', button); h.flush(); assert.equal(h.popup.hidden, false);
  h.fire('keydown', button, { key: 'Escape' }); assert.equal(h.popup.hidden, true);
  h.cleanup();
});

test('native titles are restored, dynamic controls work, and unmount cleans listeners and timers', () => {
  const h = harness(), button = h.control('button', { title: 'Overview', 'aria-label': 'Overview' });
  h.fire('pointerover', button); assert.equal(button.getAttribute('title'), null);
  h.fire('pointerover', button); h.flush(); assert.equal(h.popup.hidden, false);
  h.fire('focusout', button, { relatedTarget: null }); assert.equal(button.getAttribute('title'), 'Overview');
  const later = h.control('button', {}, 'Open evaluation 123'); h.fire('focusin', later);
  assert.match(h.popup.textContent, /saved evaluation/);
  later.isConnected = false; h.removed(); assert.equal(h.popup.hidden, true);
  h.fire('pointerover', button); h.cleanup(); h.flush();
  assert.equal(h.doc.body.children.includes(h.popup), false);
  assert.equal([...h.listeners.values(), ...h.windowListeners.values()].reduce((count, set) => count + set.size, 0), 0);
  assert.equal(button.getAttribute('title'), 'Overview');
});

test('existing regrade hints are not duplicated and private input values are never read', () => {
  const h = harness(), wrapper = h.control('div', { class: 'regrade-hint' });
  const button = h.control('button', {}, 'Stop'); wrapper.appendChild(button);
  h.fire('focusin', button); assert.equal(h.popup.hidden, true);
  const password = h.control('input', { 'aria-label': 'Password' });
  Object.defineProperty(password, 'value', { get() { throw Error('Must not read private values'); } });
  h.fire('focusin', password); assert.match(h.popup.textContent, /QA account password/);
  const label = h.control('label'); label.childNodes = [{ nodeType: 3, textContent: 'Agent' }];
  const field = h.control('select'); field.labels = [label];
  h.fire('focusin', field); assert.match(h.popup.textContent, /selected agent/);
  h.cleanup();
});

test('positioning stays inside viewport edges and flips above a low control', () => {
  const { tooltipPosition } = load('tooltipController', { './tooltipHelp': help });
  const left = tooltipPosition({ left: 0, top: 20, bottom: 50, width: 20 }, 280, 80, 400, 300);
  assert.equal(left.left, 12); assert.equal(left.top, 58);
  const right = tooltipPosition({ left: 380, top: 280, bottom: 300, width: 20 }, 280, 80, 400, 300);
  assert.equal(right.left, 108); assert.equal(right.top, 192);
});

test('hovering an SVG icon still finds its enclosing action button', () => {
  const h = harness(), button = h.control('button', { 'aria-label': 'Open QA Assistant' });
  const icon = new Element('svg'); button.appendChild(icon);
  h.doc.defaultView.HTMLElement = class OtherHTMLElement {};
  h.fire('pointerover', icon); h.flush();
  assert.equal(h.popup.hidden, false); assert.match(h.popup.textContent, /current page and filters/);
  h.cleanup();
});


test('insight tabs explain their contents on keyboard focus and hover', () => {
 for (const [label, expected] of [['Quality & outcomes', /scorecard/], ['People', /agent and team/], ['Campaigns & clients', /campaigns, clients, and dialers/], ['Calibrations', /partial, fail/]]) {
  const h = harness(), tab = h.control('button', {role:'tab', 'data-help':help.helpForLabel(label, 'tab')}, label);
  h.fire('focusin', tab); assert.equal(h.popup.hidden, false); assert.match(h.popup.textContent, expected);
  h.fire('focusout', tab, {relatedTarget:null});h.flush();
  h.fire('pointerover', tab); h.flush(); assert.equal(h.popup.hidden, false); assert.match(h.popup.textContent, expected);
  h.cleanup();
 }
});


test('intake queue tooltips distinguish pipeline counts from QA outcomes',()=>{
 for(const [label,expected] of [['Processing',/independent/],['Downloaded',/waiting/],['Needs retry',/not the number/],['Stale',/recovery/]]){
  const h=harness(),card=h.control('article',{'data-help':help.helpForLabel(label)},label);
  h.fire('focusin',card);assert.equal(h.popup.hidden,false);assert.match(h.popup.textContent,expected);h.cleanup();
 }
});
