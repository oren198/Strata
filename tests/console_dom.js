// A page for the Console's own files, without a browser: enough of the DOM for React to draw into
// and for a test to click, focus, drag and read. It has no layout; a test gives the frame its size.
//
//   const page = require("./console_dom.js").open(uiFolder, { answer, size, prefs });
//
// `answer(path, options)` returns { status, body } for a request, or throws for a server that can't
// be reached. Used by test_console_graph_shell.py.

const fs = require("fs");
const path = require("path");
const vm = require("vm");

const HTML = "http://www.w3.org/1999/xhtml";

// One step of a selector: tag, .class, #id, [attr], [attr="value"], :focus-visible.
function fits(el, step) {
  const parts = step.match(/^[\w-]+|\.[\w-]+|#[\w-]+|\[[^\]]+\]|:[\w-]+/g) || [];
  return parts.length > 0 && parts.every((part) => {
    if (part[0] === ".") return (el.getAttribute("class") || "").split(/\s+/).includes(part.slice(1));
    if (part[0] === "#") return el.getAttribute("id") === part.slice(1);
    if (part[0] === ":") return part === ":focus-visible" && document.activeElement === el && document.byKeyboard;
    if (part[0] === "[") {
      const [, name, , value] = /^\[([\w-]+)(="(.*)")?\]$/.exec(part);
      return value === undefined ? el.hasAttribute(name) : el.getAttribute(name) === value;
    }
    return el.localName === part;
  });
}

function matches(el, selector) {
  return selector.split(",").some((one) => {
    const steps = one.trim().split(/\s+/);
    if (!fits(el, steps.pop())) return false;
    for (let up = el.parentNode; steps.length && up && up.nodeType === 1; up = up.parentNode) {
      if (fits(up, steps[steps.length - 1])) steps.pop();
    }
    return steps.length === 0;
  });
}

class Target {
  constructor() { this.listeners = []; }
  addEventListener(type, run, options) {
    const capture = options === true || !!(options && options.capture);
    this.listeners.push({ type, run, capture });
  }
  removeEventListener(type, run) {
    this.listeners = this.listeners.filter((l) => l.type !== type || l.run !== run);
  }
  dispatchEvent(event) {
    event.target = this;
    const up = [];
    for (let at = this; at; at = at.parentNode || (at.nodeType === 9 ? window : null)) up.push(at);
    const call = (at, capture) => {
      event.currentTarget = at;
      for (const l of at.listeners.slice()) {
        if (l.type === event.type && l.capture === capture && !event.stopped) l.run.call(at, event);
      }
    };
    up.slice().reverse().forEach((at) => call(at, true));
    (event.bubbles ? up : up.slice(0, 1)).forEach((at) => call(at, false));
    return !event.defaultPrevented;
  }
}

class PageEvent {
  constructor(type, init = {}) {
    Object.assign(this, { type, bubbles: true, cancelable: true, defaultPrevented: false, button: 0, timeStamp: Date.now() }, init);
  }
  preventDefault() { this.defaultPrevented = true; }
  stopPropagation() { this.stopped = true; }
}

class Node extends Target {
  constructor(nodeType) {
    super();
    Object.assign(this, { nodeType, childNodes: [], parentNode: null });
  }
  get ownerDocument() { return document; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get nextSibling() {
    const all = this.parentNode ? this.parentNode.childNodes : [];
    return all[all.indexOf(this) + 1] || null;
  }
  get textContent() { return this.childNodes.map((n) => n.textContent).join(""); }
  set textContent(text) {
    this.childNodes = [];
    if (text) this.appendChild(document.createTextNode(text));
  }
  contains(other) {
    for (let at = other; at; at = at.parentNode) if (at === this) return true;
    return false;
  }
  insertBefore(node, before) {
    if (node.parentNode) node.parentNode.removeChild(node);
    const at = before ? this.childNodes.indexOf(before) : this.childNodes.length;
    this.childNodes.splice(at, 0, node);
    node.parentNode = this;
    return node;
  }
  appendChild(node) { return this.insertBefore(node, null); }
  removeChild(node) {
    this.childNodes = this.childNodes.filter((n) => n !== node);
    node.parentNode = null;
    return node;
  }
}

class Text extends Node {
  constructor(text) { super(3); this.nodeValue = String(text); }
  get nodeName() { return "#text"; }
  get textContent() { return this.nodeValue; }
  set textContent(text) { this.nodeValue = text; }
}

class Element extends Node {
  constructor(name, namespaceURI) {
    super(1);
    this.localName = name;
    this.namespaceURI = namespaceURI;
    this.nodeName = this.tagName = namespaceURI === HTML ? name.toUpperCase() : name;
    this.attributes = new Map();
    this.style = { setProperty(key, value) { this[key] = value; } };
    this.innerHTML = "";
  }
  getAttribute(name) { return this.attributes.has(name) ? this.attributes.get(name) : null; }
  hasAttribute(name) { return this.attributes.has(name); }
  setAttribute(name, value) { this.attributes.set(name, String(value)); }
  removeAttribute(name) { this.attributes.delete(name); }
  get classList() {
    const names = new Set((this.getAttribute("class") || "").split(/\s+/).filter(Boolean));
    return {
      contains: (name) => names.has(name),
      toggle: (name, on) => { names[on ? "add" : "delete"](name); this.setAttribute("class", [...names].join(" ")); },
    };
  }
  get type() { return this.getAttribute("type"); }
  set type(value) { this.setAttribute("type", value); }
  matches(selector) { return matches(this, selector); }
  closest(selector) {
    for (let at = this; at && at.nodeType === 1; at = at.parentNode) if (matches(at, selector)) return at;
    return null;
  }
  querySelectorAll(selector) {
    return this.childNodes.filter((n) => n.nodeType === 1)
      .flatMap((n) => [...(matches(n, selector) ? [n] : []), ...n.querySelectorAll(selector)]);
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  getBoundingClientRect() { return { left: 0, top: 0 }; }
  get clientWidth() { return document.size.width; }
  get clientHeight() { return document.size.height; }
  scrollIntoView() { this.scrolledTo = true; }
  focus() {
    const was = document.activeElement;
    if (was === this) return;
    if (was) {
      document.activeElement = null;
      was.dispatchEvent(new PageEvent("blur", { bubbles: false, relatedTarget: this }));
      was.dispatchEvent(new PageEvent("focusout", { relatedTarget: this }));
    }
    document.activeElement = this;
    this.dispatchEvent(new PageEvent("focus", { bubbles: false }));
    this.dispatchEvent(new PageEvent("focusin"));
  }
  // <canvas>: a wide font, so that what fits here fits with any system font.
  getContext() {
    const wide = (c) => (/[iljtrf.,·'|! ]/.test(c) ? 0.45 : /[mwMW–…@%]/.test(c) ? 1.05 : /[A-Z]/.test(c) ? 0.82 : 0.72);
    return {
      font: "",
      measureText(text) {
        const size = Number(/([\d.]+)px/.exec(this.font)[1]);
        return { width: [...text].reduce((sum, c) => sum + wide(c), 0) * size };
      },
    };
  }
  get selectionStart() { return this.caret || 0; }
  get selectionEnd() { return this.caret || 0; }
  // <dialog>
  showModal() { this.open = true; }
  close() {
    this.open = false;
    this.dispatchEvent(new PageEvent("close", { bubbles: false }));
  }
}

const wait = (ms) => new Promise((done) => setTimeout(done, ms));

function open(ui, { answer, size = { width: 1398, height: 640 }, prefs = {}, calm = true, pollMs = 60000, meta = "" }) {
  const window = globalThis;
  const asked = [], stored = { "strata.ui.prefs": JSON.stringify(prefs) }, errors = [];
  const document = Object.assign(new Node(9), {
    activeElement: null,
    byKeyboard: false,
    oninput: null, // React looks for it, to know that the browser reports typing
    size,
    createElement: (name) => new Element(name, HTML),
    createElementNS: (space, name) => new Element(name, space),
    createTextNode: (text) => new Text(text),
  });
  const html = new Element("html", HTML), body = new Element("body", HTML), root = new Element("div", HTML);
  document.appendChild(html).appendChild(body).appendChild(root);
  root.setAttribute("id", "root");
  Object.assign(document, {
    documentElement: html, body, defaultView: window,
    getElementById: (id) => html.querySelector(`#${id}`),
    querySelector: (s) => (s.startsWith("meta") ? { getAttribute: () => meta } : html.querySelector(s)),
    querySelectorAll: (s) => html.querySelectorAll(s),
  });
  const pageTarget = new Target();
  const globals = {
    window, self: window, document, Node, Element,
    HTMLElement: Element, HTMLIFrameElement: class {},
    listeners: pageTarget.listeners,
    addEventListener(type, run, options) { Target.prototype.addEventListener.call(window, type, run, options); },
    removeEventListener(type, run) { Target.prototype.removeEventListener.call(window, type, run); },
    location: { origin: "http://127.0.0.1:8000", hash: "", pathname: "/", search: "", reload() { page.reloads += 1; } },
    history: { replaceState() {} },
    sessionStorage: { getItem: () => null, setItem() {} },
    localStorage: { getItem: (k) => stored[k] || null, setItem: (k, v) => { stored[k] = v; } },
    matchMedia: () => ({ matches: calm }),
    getComputedStyle: () => ({ fontFamily: "sans-serif" }),
    requestAnimationFrame: (run) => setTimeout(() => run(performance.now()), 10),
    cancelAnimationFrame: (id) => clearTimeout(id),
    ResizeObserver: class {
      constructor(run) { page.resized = run; }
      observe() {}
      disconnect() {}
    },
    confirm: () => true,
    fetch: async (url, options = {}) => {
      asked.push(url);
      const at = url.replace("http://127.0.0.1:8000", "");
      if (at === "ds-words.json") return { ok: true, status: 200, json: async () => JSON.parse(fs.readFileSync(path.join(ui, at), "utf8")) };
      const { status, body: said } = await answer(at, options);
      return { ok: status < 400, status, json: async () => JSON.parse(JSON.stringify(said)) };
    },
  };
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(globalThis, name, { value, writable: true, configurable: true });
  }
  // `node -e` has these as globals, and the vendored libraries would take them for a module system.
  for (const name of ["module", "exports", "require"]) globalThis[name] = undefined;
  console.error = (...said) => errors.push(said.map(String).join(" "));

  const page = {
    root, asked, stored, errors, wait,
    reloads: 0,
    all: (selector) => root.querySelectorAll(selector),
    one(selector) {
      const found = root.querySelector(selector);
      if (!found) throw new Error(`nothing on the page fits ${selector}`);
      return found;
    },
    text: (selector) => page.one(selector).textContent,
    button(label) {
      const found = root.querySelectorAll("button").find((b) => b.textContent.trim() === label || b.getAttribute("aria-label") === label);
      if (!found) throw new Error(`no button "${label}"`);
      return found;
    },
    async fire(el, type, init) {
      el.dispatchEvent(new PageEvent(type, init));
      await wait(5);
    },
    async click(el) {
      document.byKeyboard = false;
      await page.fire(el, "pointerdown", { pointerType: "mouse", clientX: 0, clientY: 0 });
      await page.fire(el, "pointerup", { pointerType: "mouse" });
      await page.fire(el, "click");
    },
    // The mouse moves from one element to the next.
    async hover(from, to) { await page.fire(from, "pointerout", { pointerType: "mouse", relatedTarget: to }); },
    async tabTo(el) {
      document.byKeyboard = true;
      el.focus();
      await wait(0);
    },
    // A change of an input, as the browser reports it.
    async set(el, value) {
      el.value = value;
      await page.fire(el, "input");
    },
    // Waits until `test()` is true, for up to ten seconds.
    async until(test, what) {
      for (let i = 0; i < 1000; i += 1) {
        if (test()) return;
        await wait(10);
      }
      throw new Error(`never happened: ${what || test}`);
    },
  };

  const Babel = require(path.join(ui, "vendor", "babel.min.js"));
  const scripts = fs.readFileSync(path.join(ui, "index.html"), "utf8").matchAll(/<script(?: type="(text\/babel)")? src="([^"]+)"/g);
  for (const [, jsx, file] of scripts) {
    if (file.endsWith("babel.min.js")) continue;
    let code = fs.readFileSync(path.join(ui, file), "utf8");
    if (jsx) code = Babel.transform(code, { presets: ["react"] }).code;
    vm.runInThisContext(code, { filename: file });
    if (file === "store.js") window.STRATA_STORE.REFRESH_INTERVAL_MS = pollMs;
  }
  return page;
}

module.exports = { open };
