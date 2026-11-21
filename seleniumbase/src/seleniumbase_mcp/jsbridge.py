"""JavaScript injected into every page.

The bridge provides everything Selenium's WebDriver API does not expose
directly: ARIA snapshots with stable refs, console/network capture, request
mocking, storage helpers, the action recorder and the visual overlays used by
the devtools tools. It deliberately avoids Playwright so the same code works in
Chrome, Edge, Firefox and Safari.
"""

from __future__ import annotations

import json
from typing import Any

BRIDGE_JS = r"""
(() => {
  if (window.__sbMcp && window.__sbMcp.v === 3) {
    try { window.__sbMcpApplyConfig(window.__sbMcpCfg || {}); } catch (e) {}
    return;
  }
  const CFG = __SB_MCP_CONFIG__;
  const S = window.__sbMcp = {
    v: 3,
    navId: String((performance && performance.timeOrigin) || Date.now()) + ':' + Math.random().toString(36).slice(2, 8),
    seq: 0,
    console: [],
    network: [],
    routes: [],
    recorded: [],
    recording: false,
    recordingStartedAt: 0,
    showActions: null,
    offline: false,
    refCounter: 0,
    highlights: {},
    pendingFileChooser: null,
    annotations: [],
    annotating: false,
    webmcp: [],
    webmcpRefs: {},
    seen: {},
    cfg: CFG || {}
  };
  window.__sbMcpCfg = S.cfg;

  // ---------------------------------------------------------------- helpers
  const trunc = (value, n) => {
    value = value == null ? '' : String(value);
    return value.length > n ? value.slice(0, n) + '…' : value;
  };
  const norm = value => String(value == null ? '' : value).replace(/\s+/g, ' ').trim();
  const absUrl = value => {
    try { return new URL(value, location.href).href; } catch (e) { return String(value || ''); }
  };
  const headersToObject = headers => {
    const out = {};
    if (!headers) return out;
    try {
      if (typeof headers.forEach === 'function' && !Array.isArray(headers)) {
        headers.forEach((value, key) => { out[key] = value; });
      } else if (Array.isArray(headers)) {
        headers.forEach(pair => { if (pair && pair.length >= 2) out[pair[0]] = pair[1]; });
      } else if (typeof headers === 'object') {
        Object.keys(headers).forEach(key => { out[key] = headers[key]; });
      }
    } catch (e) {}
    return out;
  };
  const parseRawHeaders = raw => {
    const out = {};
    String(raw || '').split(/\r?\n/).forEach(line => {
      const idx = line.indexOf(':');
      if (idx > 0) out[line.slice(0, idx).trim().toLowerCase()] = line.slice(idx + 1).trim();
    });
    return out;
  };
  const describe = value => {
    if (value === undefined) return 'undefined';
    if (value === null) return 'null';
    if (typeof value === 'string') return value;
    if (typeof value === 'number' || typeof value === 'boolean' || typeof value === 'bigint') return String(value);
    if (value instanceof Error) return value.stack || (value.name + ': ' + value.message);
    try { return JSON.stringify(value); } catch (e) { return String(value); }
  };

  // ------------------------------------------------------------ console log
  const pushConsole = (type, args, locationText) => {
    try {
      const text = Array.prototype.map.call(args || [], describe).join(' ');
      S.console.push({
        seq: ++S.seq, type: type, text: trunc(text, 20000),
        location: locationText || '', ts: Date.now()
      });
      if (S.console.length > 3000) S.console.splice(0, S.console.length - 3000);
    } catch (e) {}
  };
  ['log', 'info', 'warn', 'error', 'debug'].forEach(level => {
    const original = console[level];
    if (typeof original !== 'function') return;
    console[level] = function () {
      pushConsole(level === 'warn' ? 'warning' : level, arguments, '');
      try { return original.apply(console, arguments); } catch (e) {}
    };
  });
  try {
    window.addEventListener('error', event => {
      const where = event.filename ? (event.filename + ':' + (event.lineno || 0) + ':' + (event.colno || 0)) : '';
      pushConsole('error', [event.message || 'Script error'], where);
    }, true);
    window.addEventListener('unhandledrejection', event => {
      pushConsole('error', ['Unhandled promise rejection: ' + describe(event.reason)], '');
    }, true);
  } catch (e) {}

  // --------------------------------------------------------------- network
  const recordRequest = rec => {
    rec.seq = ++S.seq;
    rec.ts = Date.now();
    rec.navId = S.navId;
    rec.requestHeaders = rec.requestHeaders || {};
    rec.responseHeaders = rec.responseHeaders || {};
    S.network.push(rec);
    if (S.network.length > 5000) S.network.splice(0, S.network.length - 5000);
    return rec;
  };
  const originOf = url => {
    try { return new URL(url, location.href).origin; } catch (e) { return ''; }
  };
  const patternToRegExp = pattern => {
    let glob = String(pattern || '');
    if (!glob) return /^$/;
    if (!/[*?]/.test(glob) && !glob.startsWith('http')) glob = '**' + glob;
    let re = '';
    for (let i = 0; i < glob.length; i++) {
      const ch = glob[i];
      if (ch === '*') {
        if (glob[i + 1] === '*') { re += '.*'; i++; } else re += '[^/]*';
      } else if (ch === '?') {
        re += '.';
      } else if (ch === '{') {
        const end = glob.indexOf('}', i);
        if (end > 0) {
          const options = glob.slice(i + 1, end).split(',');
          re += '(?:' + options.map(escapeRe).join('|') + ')';
          i = end;
        } else { re += '\\{'; }
      } else {
        re += escapeRe(ch);
      }
    }
    try { return new RegExp('^' + re + '$'); } catch (e) { return /^$/; }
  };
  const escapeRe = ch => /[.+^${}()|[\]\\]/.test(ch) ? ('\\' + ch) : ch;
  const originMatches = (origin, pattern) => {
    if (!origin) return false;
    const raw = String(pattern || '').trim();
    if (!raw) return false;
    if (raw === '*') return true;
    if (raw.includes('*')) {
      let re = '';
      for (const ch of raw) {
        if (ch === '*') re += '.*';
        else if (ch === '?') re += '.';
        else re += escapeRe(ch);
      }
      try { return new RegExp('^' + re + '$', 'i').test(origin); } catch (e) { return false; }
    }
    return origin.toLowerCase() === raw.toLowerCase();
  };
  const isBlocked = url => {
    const origin = originOf(url);
    if (!origin || origin === 'null') return false;
    if (S.offline) return true;
    const blocked = S.cfg.blockedOrigins || [];
    for (const pattern of blocked) if (originMatches(origin, pattern)) return true;
    const allowed = S.cfg.allowedOrigins || [];
    if (allowed.length && !allowed.some(pattern => originMatches(origin, pattern))) return true;
    return false;
  };
  const matchRoute = url => {
    for (const route of S.routes) {
      if (route._re === undefined) {
        route._re = patternToRegExp(route.pattern).source;
        route._flags = patternToRegExp(route.pattern).flags;
      }
      let re;
      try { re = new RegExp(route._re, route._flags); } catch (e) { continue; }
      if (re.test(url)) return route;
    }
    return null;
  };
  window.__sbMcpRoute = route => {
    S.routes = S.routes.filter(item => item.pattern !== route.pattern);
    S.routes.push(route);
    return S.routes.length;
  };
  window.__sbMcpUnroute = pattern => {
    if (!pattern) { S.routes = []; return 0; }
    S.routes = S.routes.filter(item => !patternToRegExp(pattern).test(item.pattern) && item.pattern !== pattern);
    return S.routes.length;
  };
  window.__sbMcpRouteList = () => S.routes.map(({ pattern, status, contentType, body, headers, removeHeaders, mock }) => ({
    pattern, status: status == null ? 200 : status, hasBody: !!mock,
    contentType: contentType || '', headers: headers || [], removeHeaders: removeHeaders || ''
  }));

  const globalObject = typeof window !== 'undefined' ? window : self;
  const originalFetch = globalObject.fetch;
  if (typeof originalFetch === 'function') {
    globalObject.fetch = function (input, init) {
      let url = typeof input === 'string' ? input : (input && input.url) || String(input);
      url = absUrl(url);
      init = init || {};
      const method = String(init.method || (input && input.method) || 'GET').toUpperCase();
      const requestHeaders = headersToObject(init.headers || (input && input.headers));
      const route = matchRoute(url);
      const rec = recordRequest({
        url, method, resourceType: 'fetch', status: null, static: false,
        failure: null, requestHeaders,
        requestBody: init.body && typeof init.body === 'string' ? trunc(init.body, 200000) : null,
        responseHeaders: {}, responseBody: null
      });
      if (isBlocked(url)) {
        rec.failure = 'blocked';
        rec.status = 0;
        return Promise.reject(new TypeError('Failed to fetch (blocked by seleniumbase-mcp)'));
      }
      let fetchInput = input;
      let fetchInit = init;
      if (route && route.removeHeaders) {
        const remove = String(route.removeHeaders).split(',').map(item => item.trim().toLowerCase()).filter(Boolean);
        for (const name of Object.keys(requestHeaders)) {
          if (remove.includes(name.toLowerCase())) delete requestHeaders[name];
        }
        if (!route.mock) {
          try {
            const merged = new Headers(init.headers || (input && input.headers) || {});
            for (const name of remove) merged.delete(name);
            fetchInit = Object.assign({}, init, { headers: merged });
            if (typeof Request !== 'undefined' && input instanceof Request)
              fetchInput = new Request(input, { headers: merged });
          } catch (e) {}
        }
      }
      if (route && route.mock) {
        const status = route.status == null ? 200 : Number(route.status);
        const responseHeaders = headersToObject(route.headers);
        if (route.contentType) responseHeaders['content-type'] = route.contentType;
        rec.status = status;
        rec.responseHeaders = responseHeaders;
        rec.responseBody = trunc(route.body, 200000);
        rec.static = false;
        try {
          return Promise.resolve(new Response(route.body, { status, headers: responseHeaders }));
        } catch (e) {
          return Promise.resolve(new Response(route.body, { status }));
        }
      }
      const promise = originalFetch.call(this, fetchInput, fetchInit);
      return promise.then(response => {
        rec.status = response.status;
        rec.statusText = response.statusText;
        rec.responseHeaders = headersToObject(response.headers);
        const contentType = String(response.headers.get('content-type') || '').toLowerCase();
        if (!/^(image|audio|video|font)\//.test(contentType)) {
          try {
            response.clone().text().then(text => {
              rec.responseBody = trunc(text, 200000);
              if (text.length > 200000) rec.bodyTruncated = true;
            }).catch(() => {});
          } catch (e) {}
        }
        return response;
      }).catch(error => {
        rec.failure = String((error && error.message) || error);
        if (rec.status == null) rec.status = 0;
        throw error;
      });
    };
  }

  const XHR = globalObject.XMLHttpRequest;
  if (XHR && XHR.prototype) {
    const originalOpen = XHR.prototype.open;
    const originalSend = XHR.prototype.send;
    const originalSetHeader = XHR.prototype.setRequestHeader;
    XHR.prototype.open = function (method, url) {
      this.__sbMcpReq = { method: method || 'GET', url: absUrl(url), headers: {} };
      return originalOpen.apply(this, arguments);
    };
    XHR.prototype.setRequestHeader = function (name, value) {
      try {
        if (this.__sbMcpReq) {
          const route = matchRoute(this.__sbMcpReq.url);
          if (route && route.removeHeaders) {
            const remove = String(route.removeHeaders).split(',').map(item => item.trim().toLowerCase()).filter(Boolean);
            if (remove.includes(String(name).toLowerCase())) return;
          }
          this.__sbMcpReq.headers[name] = value;
        }
      } catch (e) {}
      return originalSetHeader.apply(this, arguments);
    };
    XHR.prototype.send = function (body) {
      const info = this.__sbMcpReq || { method: 'GET', url: location.href, headers: {} };
      const rec = recordRequest({
        url: info.url, method: String(info.method || 'GET').toUpperCase(),
        resourceType: 'xhr', status: null, static: false, failure: null,
        requestHeaders: info.headers,
        requestBody: typeof body === 'string' ? trunc(body, 200000) : null,
        responseHeaders: {}, responseBody: null
      });
      if (isBlocked(info.url)) {
        rec.failure = 'blocked';
        rec.status = 0;
        const self = this;
        setTimeout(() => {
          try {
            Object.defineProperty(self, 'readyState', { value: 4, configurable: true });
            Object.defineProperty(self, 'status', { value: 0, configurable: true });
            self.dispatchEvent(new Event('error'));
            self.dispatchEvent(new Event('loadend'));
          } catch (e) {}
        }, 0);
        return;
      }
      const route = matchRoute(info.url);
      if (route && route.mock) {
        const self = this;
        const status = route.status == null ? 200 : Number(route.status);
        const responseHeaders = headersToObject(route.headers);
        if (route.contentType) responseHeaders['content-type'] = route.contentType;
        rec.status = status;
        rec.responseHeaders = responseHeaders;
        rec.responseBody = trunc(route.body, 200000);
        setTimeout(() => {
          try {
            Object.defineProperty(self, 'readyState', { value: 4, configurable: true });
            Object.defineProperty(self, 'status', { value: status, configurable: true });
            Object.defineProperty(self, 'statusText', { value: '', configurable: true });
            Object.defineProperty(self, 'responseURL', { value: info.url, configurable: true });
            Object.defineProperty(self, 'responseText', { value: String(route.body), configurable: true });
            Object.defineProperty(self, 'response', { value: String(route.body), configurable: true });
            self.getAllResponseHeaders = () => Object.keys(responseHeaders).map(k => k + ': ' + responseHeaders[k]).join('\r\n');
            self.dispatchEvent(new Event('readystatechange'));
            self.dispatchEvent(new Event('load'));
            self.dispatchEvent(new Event('loadend'));
          } catch (e) {}
        }, 0);
        return;
      }
      this.addEventListener('load', () => {
        rec.status = this.status;
        rec.responseHeaders = parseRawHeaders(this.getAllResponseHeaders && this.getAllResponseHeaders());
        try {
          if (!this.responseType || this.responseType === 'text') {
            rec.responseBody = trunc(this.responseText || '', 200000);
          } else if (this.responseType === 'json') {
            rec.responseBody = trunc(JSON.stringify(this.response), 200000);
          }
        } catch (e) {}
      });
      this.addEventListener('error', () => { rec.failure = 'network error'; rec.status = 0; });
      return originalSend.apply(this, arguments);
    };
  }

  try {
    const seen = new Set();
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        try {
          if (!entry.name) continue;
          if (entry.initiatorType === 'fetch' || entry.initiatorType === 'xmlhttprequest') continue;
          const key = entry.name + '|' + (entry.initiatorType || '');
          if (seen.has(key)) continue;
          seen.add(key);
          recordRequest({
            url: absUrl(entry.name), method: 'GET',
            resourceType: entry.initiatorType || 'other',
            status: (typeof entry.responseStatus === 'number' && entry.responseStatus > 0) ? entry.responseStatus : null,
            static: true, failure: null, requestHeaders: {}, responseHeaders: {},
            responseBody: null, duration: Math.round(entry.duration || 0),
            transferSize: entry.transferSize || 0
          });
        } catch (e) {}
      }
    }).observe({ type: 'resource', buffered: true });
  } catch (e) {}
  setTimeout(() => {
    let navigationStatus = null;
    try {
      const nav = performance.getEntriesByType('navigation')[0];
      if (nav && typeof nav.responseStatus === 'number' && nav.responseStatus > 0)
        navigationStatus = nav.responseStatus;
    } catch (e) {}
    recordRequest({
      url: location.href, method: 'GET', resourceType: 'document', status: navigationStatus,
      static: true, failure: null, requestHeaders: {}, responseHeaders: {},
      responseBody: null, navigation: true
    });
  }, 0);

  // --------------------------------------------------------------- recorder
  const cssPath = element => {
    if (!element || element.nodeType !== 1) return '';
    if (element.id) {
      const selector = '#' + CSS.escape(element.id);
      try { if (document.querySelectorAll(selector).length === 1) return selector; } catch (e) {}
    }
    const testId = window.__sbMcpCfg && window.__sbMcpCfg.testIdAttribute;
    if (testId) {
      const value = element.getAttribute(testId);
      if (value) {
        const selector = '[' + testId + '="' + String(value).replace(/"/g, '\\"') + '"]';
        try { if (document.querySelectorAll(selector).length === 1) return selector; } catch (e) {}
      }
    }
    const parts = [];
    let node = element;
    while (node && node.nodeType === 1 && node !== document.documentElement) {
      if (node.id) {
        parts.unshift('#' + CSS.escape(node.id));
        const candidate = parts.join(' > ');
        try { if (document.querySelectorAll(candidate).length === 1) return candidate; } catch (e) {}
        break;
      }
      let part = node.tagName.toLowerCase();
      const parent = node.parentElement;
      if (parent) {
        const siblings = Array.prototype.filter.call(parent.children, child => child.tagName === node.tagName);
        if (siblings.length > 1) part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
      }
      parts.unshift(part);
      const candidate = parts.join(' > ');
      try { if (document.querySelectorAll(candidate).length === 1) return candidate; } catch (e) {}
      node = parent;
    }
    return parts.join(' > ');
  };
  const xpathPath = element => {
    if (!element || element.nodeType !== 1) return '';
    const parts = [];
    let node = element;
    while (node && node.nodeType === 1) {
      let index = 1;
      let sibling = node.previousElementSibling;
      while (sibling) { if (sibling.tagName === node.tagName) index++; sibling = sibling.previousElementSibling; }
      parts.unshift(node.tagName.toLowerCase() + '[' + index + ']');
      node = node.parentElement;
    }
    return '/' + parts.join('/');
  };
  window.__sbMcpCssPath = cssPath;
  window.__sbMcpXPath = xpathPath;

  const record = entry => {
    entry.seq = ++S.seq;
    entry.ts = Date.now();
    S.recorded.push(entry);
  };
  const pendingInputs = {};
  const inputValue = element => {
    try { return String(element.value == null ? (element.innerText || '') : element.value); }
    catch (e) { return ''; }
  };
  window.__sbMcpFlushRecording = () => {
    for (const key of Object.keys(pendingInputs)) {
      record(pendingInputs[key]);
      delete pendingInputs[key];
    }
    return true;
  };
  const elementLabel = element => {
    if (!element) return '';
    return norm(element.getAttribute('aria-label') || element.innerText || element.value || element.name || '').slice(0, 120);
  };
  document.addEventListener('click', event => {
    const fileInput = event.target && event.target.closest && event.target.closest('input[type="file"]');
    if (fileInput) {
      event.preventDefault();
      S.pendingFileChooser = fileInput;
    }
    if (!S.recording) return;
    let element = event.target;
    if (element && element.closest) {
      element = element.closest('a,button,input,select,textarea,[role="button"],[role="link"],[onclick]') || element;
    }
    record({ kind: 'click', selector: cssPath(element), label: elementLabel(element), tag: element && element.tagName ? element.tagName.toLowerCase() : '' });
    if (fileInput) record({ kind: 'file', selector: cssPath(fileInput) });
  }, true);
  document.addEventListener('input', event => {
    if (!S.recording) return;
    const element = event.target;
    if (!element || !element.tagName) return;
    const tag = element.tagName.toLowerCase();
    const type = (element.type || '').toLowerCase();
    const textLike = (tag === 'input' && !['checkbox', 'radio', 'range', 'file', 'color', 'button', 'submit', 'reset', 'image'].includes(type))
      || tag === 'textarea' || element.isContentEditable;
    if (!textLike) return;
    const selector = cssPath(element);
    pendingInputs[selector] = { kind: 'fill', selector: selector, value: inputValue(element) };
  }, true);
  document.addEventListener('change', event => {
    if (!S.recording) return;
    const element = event.target;
    if (!element || !element.tagName) return;
    const tag = element.tagName.toLowerCase();
    if (tag === 'input' && (element.type === 'checkbox' || element.type === 'radio')) {
      record({ kind: element.checked ? 'check' : 'uncheck', selector: cssPath(element), value: element.checked });
    } else if (tag === 'select') {
      record({ kind: 'select', selector: cssPath(element), value: elementLabel(element) });
    } else if (tag === 'input' || tag === 'textarea' || element.isContentEditable) {
      const selector = cssPath(element);
      if (pendingInputs[selector]) {
        record(pendingInputs[selector]);
        delete pendingInputs[selector];
      } else {
        record({ kind: 'fill', selector: selector, value: inputValue(element) });
      }
    }
  }, true);
  document.addEventListener('keydown', event => {
    if (!S.recording) return;
    if (!['Enter', 'Tab', 'Escape'].includes(event.key)) return;
    const active = document.activeElement;
    record({ kind: 'press', selector: cssPath(active), value: event.key });
  }, true);

  // ---------------------------------------------------------------- storage
  window.__sbMcpStorage = (kind, op, key, value) => {
    try {
      const store = kind === 'session' ? sessionStorage : localStorage;
      if (op === 'list') {
        const out = {};
        for (let i = 0; i < store.length; i++) {
          const k = store.key(i);
          out[k] = store.getItem(k);
        }
        return out;
      }
      if (op === 'get') return store.getItem(key);
      if (op === 'set') { store.setItem(key, value); return true; }
      if (op === 'delete') { store.removeItem(key); return true; }
      if (op === 'clear') { store.clear(); return true; }
    } catch (e) { return { error: String(e) }; }
    return null;
  };

  // ---------------------------------------------------------------- finders
  const roots = root => {
    const out = [];
    const visit = current => {
      if (!current) return;
      out.push(current);
      let elements = [];
      try { elements = current.querySelectorAll('*'); } catch (e) {}
      for (const element of elements) {
        if (element.shadowRoot) visit(element.shadowRoot);
      }
    };
    visit(root || document);
    return out;
  };
  const byRef = ref => {
    for (const root of roots(document)) {
      try {
        const found = root.querySelector('[data-sb-mcp-ref="' + ref.replace(/"/g, '\\"') + '"]');
        if (found) return found;
      } catch (e) {}
    }
    return null;
  };
  window.__sbMcpByRef = byRef;
  const byXPath = expression => {
    try {
      const result = document.evaluate(expression, document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null);
      return result.singleNodeValue;
    } catch (e) { return null; }
  };
  const byText = text => {
    const needle = norm(text).toLowerCase();
    if (!needle) return null;
    let best = null;
    let bestLength = Infinity;
    const candidates = document.querySelectorAll('a,button,label,option,summary,[role="button"],[role="link"],[role="tab"],[role="menuitem"],input[type="submit"],input[type="button"]');
    for (const element of candidates) {
      const value = norm(element.innerText || element.value || element.getAttribute('aria-label') || '').toLowerCase();
      if (value === needle && value.length < bestLength) { best = element; bestLength = value.length; }
    }
    if (best) return best;
    for (const element of candidates) {
      const value = norm(element.innerText || element.value || element.getAttribute('aria-label') || '').toLowerCase();
      if (value.includes(needle) && value.length < bestLength) { best = element; bestLength = value.length; }
    }
    if (best) return best;
    const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = walker.nextNode())) {
      if (norm(node.nodeValue).toLowerCase().includes(needle)) {
        const parent = node.parentElement;
        if (parent) return parent;
      }
    }
    return null;
  };
  const byRole = spec => {
    const match = String(spec || '').match(/^([a-zA-Z]+)(?:\[name=["']?(.*?)["']?\])?$/);
    if (!match) return null;
    const role = match[1];
    const name = match[2] ? norm(match[2]).toLowerCase() : '';
    const selector = role === 'textbox' ? 'input,textarea,[contenteditable="true"]' : ('[role="' + role + '"],' + role);
    let elements = [];
    try { elements = document.querySelectorAll(selector); } catch (e) {}
    for (const element of elements) {
      if (!name) return element;
      const label = norm(element.getAttribute('aria-label') || element.innerText || element.value || '').toLowerCase();
      if (label === name || label.includes(name)) return element;
    }
    return null;
  };
  window.__sbMcpFind = target => {
    if (!target) return null;
    const value = String(target).trim();
    let match = value.match(/^\[?ref=(e\d+)\]?$/i) || value.match(/^(e\d+)$/i);
    if (match) return byRef(match[1]);
    if (value.startsWith('css=')) { try { return document.querySelector(value.slice(4)); } catch (e) { return null; } }
    if (value.startsWith('xpath=')) return byXPath(value.slice(6));
    if (value.startsWith('text=')) return byText(value.slice(5));
    if (value.startsWith('role=')) return byRole(value.slice(5));
    if (value.startsWith('id=')) return document.getElementById(value.slice(3));
    if (value.startsWith('//') || value.startsWith('(')) return byXPath(value);
    try { const found = document.querySelector(value); if (found) return found; } catch (e) {}
    try { const found = byXPath(value); if (found) return found; } catch (e) {}
    return byText(value);
  };
  window.__sbMcpFindAll = selector => {
    const out = [];
    for (const root of roots(document)) {
      try { out.push.apply(out, Array.prototype.slice.call(root.querySelectorAll(selector))); } catch (e) {}
    }
    return out;
  };
  window.__sbMcpHasText = text => {
    const needle = norm(text);
    if (!needle) return false;
    const haystack = norm((document.body && document.body.innerText) || '');
    return haystack.includes(needle);
  };
  window.__sbMcpBodyText = () => norm((document.body && document.body.innerText) || '');

  // --------------------------------------------------------------- snapshot
  const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'NOSCRIPT', 'TEMPLATE', 'HEAD', 'META', 'LINK', 'TITLE', 'BASE', 'OPTION', 'OPTGROUP']);
  const TEXT_ROLES = new Set(['button', 'link', 'heading', 'option', 'tab', 'menuitem', 'menuitemcheckbox', 'menuitemradio', 'treeitem', 'checkbox', 'radio', 'switch', 'paragraph', 'caption', 'code', 'blockquote', 'status', 'tooltip', 'cell', 'columnheader', 'rowheader', 'listitem']);
  const isVisible = element => {
    try {
      if (!element || !element.getClientRects) return false;
      const tag = element.tagName;
      if (tag === 'BODY' || tag === 'HTML') return true;
      if (element.hidden) return false;
      const style = getComputedStyle(element);
      if (style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse') return false;
      if (style.opacity === '0' && style.position !== 'fixed') return false;
      const rects = element.getClientRects();
      if (!rects || rects.length === 0) return false;
      let total = 0;
      for (const rect of rects) total += rect.width * rect.height;
      return total > 0;
    } catch (e) { return false; }
  };
  const roleOf = element => {
    const explicit = norm(element.getAttribute('role') || '').split(/\s+/)[0];
    if (explicit) return explicit;
    const tag = element.tagName.toLowerCase();
    if (tag === 'input') {
      const type = (element.getAttribute('type') || 'text').toLowerCase();
      if (type === 'hidden') return 'none';
      if (type === 'checkbox') return 'checkbox';
      if (type === 'radio') return 'radio';
      if (type === 'range') return 'slider';
      if (type === 'number') return 'spinbutton';
      if (type === 'search') return 'searchbox';
      if (type === 'submit' || type === 'button' || type === 'reset' || type === 'image') return 'button';
      if (type === 'file' || type === 'color') return 'button';
      return 'textbox';
    }
    if (tag === 'textarea') return 'textbox';
    if (tag === 'select') return element.multiple ? 'listbox' : 'combobox';
    if (tag === 'button' || tag === 'summary') return 'button';
    if (tag === 'a') return element.hasAttribute('href') ? 'link' : 'generic';
    if (/^h[1-6]$/.test(tag)) return 'heading';
    if (tag === 'img') return element.getAttribute('alt') === '' ? 'presentation' : 'img';
    if (tag === 'ul' || tag === 'ol' || tag === 'menu') return 'list';
    if (tag === 'li') return 'listitem';
    if (tag === 'table') return 'table';
    if (tag === 'caption') return 'caption';
    if (tag === 'thead' || tag === 'tbody' || tag === 'tfoot') return 'rowgroup';
    if (tag === 'tr') return 'row';
    if (tag === 'td') return 'cell';
    if (tag === 'th') return 'columnheader';
    if (tag === 'nav') return 'navigation';
    if (tag === 'main') return 'main';
    if (tag === 'header') return 'banner';
    if (tag === 'footer') return 'contentinfo';
    if (tag === 'aside') return 'complementary';
    if (tag === 'article') return 'article';
    if (tag === 'section') return element.hasAttribute('aria-label') || element.hasAttribute('aria-labelledby') ? 'region' : 'generic';
    if (tag === 'form') return 'form';
    if (tag === 'dialog') return 'dialog';
    if (tag === 'details') return 'group';
    if (tag === 'fieldset') return 'group';
    if (tag === 'legend') return 'text';
    if (tag === 'figure') return 'figure';
    if (tag === 'figcaption') return 'caption';
    if (tag === 'blockquote') return 'blockquote';
    if (tag === 'pre') return 'code';
    if (tag === 'code') return 'code';
    if (tag === 'p') return 'paragraph';
    if (tag === 'hr') return 'separator';
    if (tag === 'progress') return 'progressbar';
    if (tag === 'meter') return 'meter';
    if (tag === 'output') return 'status';
    if (tag === 'iframe') return 'iframe';
    if (tag === 'body') return 'generic';
    if (tag === 'canvas' || tag === 'svg') {
      return element.hasAttribute('aria-label') || element.getAttribute('role') === 'img' ? 'img' : 'generic';
    }
    if (element.isContentEditable) return 'textbox';
    return 'generic';
  };
  const labelText = element => {
    try {
      if (element.labels && element.labels.length) {
        return norm(Array.prototype.map.call(element.labels, label => label.innerText || label.textContent || '').join(' '));
      }
    } catch (e) {}
    const labelledBy = element.getAttribute('aria-labelledby');
    if (labelledBy) {
      const text = labelledBy.split(/\s+/).map(id => {
        const node = document.getElementById(id);
        return node ? (node.innerText || node.textContent || '') : '';
      }).join(' ');
      if (norm(text)) return norm(text);
    }
    return '';
  };
  const accName = (element, role) => {
    const aria = norm(element.getAttribute('aria-label') || '');
    if (aria) return aria;
    const label = labelText(element);
    if (label) return label;
    if (element.tagName === 'IMG') return norm(element.getAttribute('alt') || '');
    if (element.tagName === 'INPUT') {
      const type = (element.getAttribute('type') || 'text').toLowerCase();
      if (type === 'submit' || type === 'button' || type === 'reset') return norm(element.value || type);
      const placeholder = norm(element.getAttribute('placeholder') || '');
      if (placeholder) return placeholder;
    }
    const title = norm(element.getAttribute('title') || '');
    if (title) return title;
    if (TEXT_ROLES.has(role)) {
      return norm(element.innerText || element.textContent || '').slice(0, 200);
    }
    return '';
  };
  const valueOf = (element, role) => {
    if (role === 'combobox' || role === 'listbox') {
      try {
        if (element.selectedOptions && element.selectedOptions.length) {
          return norm(Array.prototype.map.call(element.selectedOptions, option => option.textContent || '').join(', '));
        }
      } catch (e) {}
      return '';
    }
    if (role === 'textbox' || role === 'searchbox' || role === 'spinbutton' || role === 'slider') {
      if (element.isContentEditable) return norm(element.innerText || '');
      return norm(element.value == null ? '' : element.value);
    }
    return '';
  };
  const isInteresting = (element, role) => {
    if (element === document.body) return true;
    if (role && role !== 'generic' && role !== 'none' && role !== 'presentation') return true;
    if (element.hasAttribute('aria-label') || element.hasAttribute('aria-labelledby') || element.hasAttribute('role')) return true;
    if (element.hasAttribute('tabindex') || element.isContentEditable) return true;
    return ['P', 'BLOCKQUOTE', 'PRE', 'CODE', 'FIGCAPTION', 'DT', 'DD', 'OUTPUT'].includes(element.tagName);
  };
  const refFor = element => {
    let ref = element.getAttribute('data-sb-mcp-ref');
    if (ref) return ref;
    do { S.refCounter += 1; ref = 'e' + S.refCounter; } while (byRef(ref));
    try { element.setAttribute('data-sb-mcp-ref', ref); } catch (e) {}
    return ref;
  };
  const boxOf = element => {
    try {
      const rect = element.getBoundingClientRect();
      return ' [box=' + Math.round(rect.left) + ',' + Math.round(rect.top) + ',' + Math.round(rect.width) + ',' + Math.round(rect.height) + ']';
    } catch (e) { return ''; }
  };
  const snapshot = opts => {
    opts = opts || {};
    const maxDepth = opts.depth && opts.depth > 0 ? Number(opts.depth) : 0;
    const withBoxes = !!opts.boxes;
    const lines = [];
    const MAX_LINES = 5000;
    const root = opts.rootEl || document.body || document.documentElement;
    if (!root) return '(empty page)';
    const render = (element, level, parentRole) => {
      if (!element || lines.length >= MAX_LINES) return;
      if (element.nodeType === 3) {
        const text = norm(element.nodeValue);
        if (text) lines.push('  '.repeat(level) + '- text: ' + trunc(text, 400));
        return;
      }
      if (element.nodeType !== 1) return;
      if (SKIP_TAGS.has(element.tagName)) return;
      if (maxDepth && level >= maxDepth && element !== root) {
        // Still show a shallow node at the limit, but do not descend.
      }
      if (!isVisible(element)) return;
      if (element !== root) {
        try {
          const hiddenAncestor = element.parentElement && element.parentElement.closest('[aria-hidden="true"]');
          if (hiddenAncestor) return;
        } catch (e) {}
      }
      const role = roleOf(element);
      if (role === 'none' || role === 'presentation') {
        for (const child of childElements(element)) render(child, level, parentRole);
        return;
      }
      if (element.tagName === 'LABEL') {
        // A label's text is already used as the accessible name of its
        // control. Render the control (and any nested content) but do not
        // emit the label itself, otherwise wrapped checkboxes/radios vanish.
        let hasControl = false;
        try {
          hasControl = !!element.querySelector(
            'input,select,textarea,button,[contenteditable="true"],[role="checkbox"],[role="radio"]'
          );
        } catch (e) {}
        if (hasControl) {
          for (const child of childElements(element)) render(child, level, parentRole);
          return;
        }
      }
      const interesting = isInteresting(element, role);
      let directText = '';
      try {
        directText = norm(Array.prototype.filter.call(element.childNodes, node => node.nodeType === 3).map(node => node.textContent).join(' '));
      } catch (e) {}
      if (!interesting) {
        if (directText) lines.push('  '.repeat(level) + '- text: ' + trunc(directText, 400));
        for (const child of childElements(element)) {
          if (child.nodeType === 1 || child.nodeType === 3) render(child, level, parentRole);
        }
        return;
      }
      if (maxDepth && element !== root && level >= maxDepth) {
        const nameOnly = accName(element, role);
        let line = '- ' + role + (nameOnly ? ' "' + escapeText(nameOnly) + '"' : '') + ' [ref=' + refFor(element) + ']';
        lines.push('  '.repeat(level) + line);
        return;
      }
      const name = accName(element, role);
      const value = valueOf(element, role);
      const states = [];
      const disabled = element.disabled || element.getAttribute('aria-disabled') === 'true';
      if (disabled) states.push('disabled');
      if (role === 'checkbox' || role === 'radio' || role === 'switch') {
        if (element.indeterminate) states.push('checked=mixed');
        else if (element.checked || element.getAttribute('aria-checked') === 'true') states.push('checked');
      }
      const expanded = element.getAttribute('aria-expanded');
      if (expanded === 'true' || expanded === 'false') states.push('expanded=' + expanded);
      if (element.getAttribute('aria-selected') === 'true' || (role === 'option' && element.selected)) states.push('selected');
      const pressed = element.getAttribute('aria-pressed');
      if (pressed === 'true' || pressed === 'mixed') states.push('pressed=' + pressed);
      if (element.required || element.getAttribute('aria-required') === 'true') states.push('required');
      if (element.readOnly) states.push('readonly');
      if (role === 'heading') {
        const levelMatch = /^h([1-6])$/.exec(element.tagName.toLowerCase());
        states.push('level=' + (element.getAttribute('aria-level') || (levelMatch ? levelMatch[1] : '2')));
      }
      if (role === 'listbox' && element.multiple) states.push('multiselectable');
      let line = '- ' + role;
      if (name) line += ' "' + escapeText(name) + '"';
      if (states.length) line += ' [' + states.join('][') + ']';
      line += ' [ref=' + refFor(element) + ']';
      if (withBoxes) line += boxOf(element);
      const inlineText = (directText && !name) ? directText : '';
      if (inlineText) line += ': ' + trunc(inlineText, 400);
      else if (value && !name) line += ': ' + trunc(value, 400);
      else if (value && value !== name && TEXT_ROLES.has(role)) line += ': ' + trunc(value, 400);
      lines.push('  '.repeat(level) + line);
      if (maxDepth && level + 1 >= maxDepth) return;
      if (element.tagName === 'A' && element.getAttribute('href')) {
        lines.push('  '.repeat(level + 1) + '/url: ' + trunc(absUrl(element.getAttribute('href')), 500));
      }
      if (element.tagName === 'INPUT' && element.getAttribute('placeholder')) {
        lines.push('  '.repeat(level + 1) + '/placeholder: ' + trunc(norm(element.getAttribute('placeholder')), 200));
      }
      if (value && name && value !== name && role !== 'textbox' && role !== 'searchbox' && role !== 'spinbutton' && role !== 'slider' && role !== 'combobox') {
        lines.push('  '.repeat(level + 1) + '- text: ' + trunc(value, 400));
      }
      let children = childElements(element);
      if (element.tagName === 'IFRAME') {
        try {
          if (element.contentDocument && element.contentDocument.body) children = [element.contentDocument.body];
        } catch (e) {}
      }
      for (const child of children) {
        if (child.nodeType !== 1 && child.nodeType !== 3) continue;
        if (child.nodeType === 1) {
          const childRole = roleOf(child);
          if (TEXT_ROLES.has(role) && childRole === 'generic' && !child.hasAttribute('data-sb-mcp-ref')) {
            const childText = norm(child.innerText || child.textContent || '');
            if (childText && (name.includes(childText) || childText.includes(name))) continue;
          }
        }
        render(child, level + 1, role);
      }
    };
    render(root, 0, '');
    if (lines.length === 0) return '(empty page)';
    if (lines.length >= MAX_LINES) lines.push('- … snapshot truncated at ' + MAX_LINES + ' lines');
    return lines.join('\n');
  };
  const childElements = element => {
    const out = [];
    try {
      for (const child of element.children || []) out.push(child);
      if (element.shadowRoot) for (const child of element.shadowRoot.children || []) out.push(child);
    } catch (e) {}
    return out;
  };
  const escapeText = value => String(value).replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r?\n/g, ' ');
  window.__sbMcpSnapshot = (opts, rootEl) => {
    opts = Object.assign({}, opts || {});
    if (rootEl) opts.rootEl = rootEl;
    return snapshot(opts);
  };

  // --------------------------------------------------------------- overlays
  window.__sbMcpHighlight = (key, target, style) => {
    const element = target ? window.__sbMcpFind(target) : null;
    if (!element) return false;
    const rect = element.getBoundingClientRect();
    let overlay = document.getElementById('__sb-mcp-hl-' + key);
    if (!overlay) {
      overlay = document.createElement('div');
      overlay.id = '__sb-mcp-hl-' + key;
      overlay.style.position = 'fixed';
      overlay.style.zIndex = '2147483646';
      overlay.style.pointerEvents = 'none';
      overlay.style.borderRadius = '2px';
      (document.body || document.documentElement).appendChild(overlay);
    }
    overlay.style.left = rect.left + 'px';
    overlay.style.top = rect.top + 'px';
    overlay.style.width = rect.width + 'px';
    overlay.style.height = rect.height + 'px';
    overlay.style.outline = '2px solid #e11d48';
    overlay.style.outlineOffset = '1px';
    overlay.style.background = 'rgba(225, 29, 72, 0.12)';
    if (style) overlay.style.cssText += ';' + style;
    S.highlights[key] = true;
    return true;
  };
  window.__sbMcpHideHighlight = key => {
    if (!key) {
      Object.keys(S.highlights).forEach(item => { const node = document.getElementById('__sb-mcp-hl-' + item); if (node) node.remove(); });
      S.highlights = {};
      return true;
    }
    const node = document.getElementById('__sb-mcp-hl-' + key);
    if (node) node.remove();
    delete S.highlights[key];
    return true;
  };
  window.__sbMcpActionOverlay = (label, opts) => {
    opts = opts || {};
    if (!S.showActions && !opts.force) return false;
    const id = '__sb-mcp-action';
    let box = document.getElementById(id);
    if (!box) {
      box = document.createElement('div');
      box.id = id;
      box.style.position = 'fixed';
      box.style.zIndex = '2147483647';
      box.style.padding = '8px 12px';
      box.style.borderRadius = '8px';
      box.style.background = 'rgba(15, 23, 42, 0.88)';
      box.style.color = '#fff';
      box.style.font = '13px/1.4 -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
      box.style.boxShadow = '0 4px 18px rgba(0,0,0,.25)';
      box.style.pointerEvents = 'none';
      (document.body || document.documentElement).appendChild(box);
    }
    box.textContent = label;
    const position = String(opts.position || 'top-right');
    box.style.top = position.startsWith('top') ? '12px' : '';
    box.style.bottom = position.startsWith('bottom') ? '12px' : '';
    box.style.left = position.endsWith('left') ? '12px' : '';
    box.style.right = position.endsWith('right') ? '12px' : '';
    if (opts.style && typeof opts.style === 'object') {
      for (const key of Object.keys(opts.style)) {
        try { box.style[key] = opts.style[key]; } catch (e) {}
      }
    }
    clearTimeout(box.__sbTimer);
    const duration = opts.duration == null ? 900 : Number(opts.duration);
    box.__sbTimer = setTimeout(() => { try { box.remove(); } catch (e) {} }, duration);
    if (S.showActions && S.showActions.cursor !== 'none') {
      const dot = document.createElement('div');
      dot.style.position = 'fixed';
      dot.style.width = '18px'; dot.style.height = '18px';
      dot.style.borderRadius = '50%';
      dot.style.background = 'rgba(225, 29, 72, .85)';
      dot.style.zIndex = '2147483647';
      dot.style.pointerEvents = 'none';
      dot.style.transition = 'all .25s ease-out';
      (document.body || document.documentElement).appendChild(dot);
      const rect = opts.rect;
      dot.style.left = ((rect ? rect.x : (opts.x || 20)) - 9) + 'px';
      dot.style.top = ((rect ? rect.y : (opts.y || 20)) - 9) + 'px';
      setTimeout(() => { try { dot.remove(); } catch (e) {} }, Math.max(duration, 700));
    }
    return true;
  };
  window.__sbMcpChapter = (title, description, duration) => {
    const id = '__sb-mcp-chapter';
    const old = document.getElementById(id);
    if (old) old.remove();
    const card = document.createElement('div');
    card.id = id;
    card.style.position = 'fixed';
    card.style.inset = '0';
    card.style.zIndex = '2147483647';
    card.style.display = 'flex';
    card.style.alignItems = 'center';
    card.style.justifyContent = 'center';
    card.style.flexDirection = 'column';
    card.style.background = 'rgba(15, 23, 42, .72)';
    card.style.backdropFilter = 'blur(6px)';
    card.style.color = '#fff';
    card.style.font = '600 42px/1.2 -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
    card.style.pointerEvents = 'none';
    const titleNode = document.createElement('div');
    titleNode.textContent = title;
    card.appendChild(titleNode);
    if (description) {
      const desc = document.createElement('div');
      desc.textContent = description;
      desc.style.font = '400 20px/1.4 -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif';
      desc.style.opacity = '.8';
      desc.style.marginTop = '10px';
      card.appendChild(desc);
    }
    (document.body || document.documentElement).appendChild(card);
    setTimeout(() => { try { card.remove(); } catch (e) {} }, Math.max(200, Number(duration || 2000)));
    return true;
  };

  // ------------------------------------------------------------- annotation
  window.__sbMcpAnnotateStart = () => {
    if (document.getElementById('__sb-mcp-annotate')) return true;
    const canvas = document.createElement('canvas');
    canvas.id = '__sb-mcp-annotate';
    canvas.width = window.innerWidth;
    canvas.height = window.innerHeight;
    canvas.style.position = 'fixed';
    canvas.style.inset = '0';
    canvas.style.zIndex = '2147483645';
    canvas.style.cursor = 'crosshair';
    canvas.style.background = 'rgba(0,0,0,0.05)';
    const toolbar = document.createElement('div');
    toolbar.style.position = 'fixed';
    toolbar.style.top = '12px';
    toolbar.style.left = '50%';
    toolbar.style.transform = 'translateX(-50%)';
    toolbar.style.zIndex = '2147483647';
    toolbar.style.display = 'flex';
    toolbar.style.gap = '8px';
    toolbar.style.padding = '8px';
    toolbar.style.borderRadius = '8px';
    toolbar.style.background = '#0f172a';
    toolbar.style.color = '#fff';
    toolbar.style.font = '13px system-ui, sans-serif';
    const hint = document.createElement('span');
    hint.textContent = 'Draw on the page, then click Done';
    const done = document.createElement('button');
    done.textContent = 'Done';
    done.style.cssText = 'background:#e11d48;color:#fff;border:0;border-radius:6px;padding:5px 12px;cursor:pointer';
    toolbar.appendChild(hint);
    toolbar.appendChild(done);
    document.documentElement.appendChild(canvas);
    document.documentElement.appendChild(toolbar);
    const ctx = canvas.getContext('2d');
    ctx.strokeStyle = '#e11d48';
    ctx.lineWidth = 3;
    ctx.lineCap = 'round';
    ctx.lineJoin = 'round';
    S.annotations = [];
    let drawing = false;
    let current = null;
    const point = event => ({ x: event.clientX, y: event.clientY });
    canvas.addEventListener('pointerdown', event => {
      drawing = true;
      current = [point(event)];
      ctx.beginPath();
      ctx.moveTo(event.clientX, event.clientY);
    });
    canvas.addEventListener('pointermove', event => {
      if (!drawing || !current) return;
      current.push(point(event));
      ctx.lineTo(event.clientX, event.clientY);
      ctx.stroke();
    });
    canvas.addEventListener('pointerup', () => {
      if (current && current.length > 1) S.annotations.push(current);
      drawing = false;
      current = null;
    });
    done.addEventListener('click', () => {
      S.annotating = false;
      S.annotationDone = true;
    });
    S.annotating = true;
    S.annotationDone = false;
    return true;
  };
  window.__sbMcpAnnotateStatus = () => ({ done: !!S.annotationDone, annotating: !!S.annotating, annotations: S.annotations });
  window.__sbMcpAnnotateStop = () => {
    const canvas = document.getElementById('__sb-mcp-annotate');
    if (canvas) canvas.remove();
    const toolbars = document.querySelectorAll('button');
    for (const button of toolbars) {
      if (button.textContent === 'Done' && button.parentElement && button.parentElement.style.zIndex === '2147483647') {
        button.parentElement.remove();
      }
    }
    S.annotating = false;
    const result = S.annotations.slice();
    return result;
  };

  // ---------------------------------------------------------------- webmcp
  try {
    const mc = navigator.modelContext;
    if (mc) {
      const originalRegister = mc.registerTool && mc.registerTool.bind(mc);
      if (originalRegister) {
        mc.registerTool = tool => {
          try {
            S.webmcp.push({ name: tool.name, description: tool.description || '', inputSchema: tool.inputSchema || null });
            S.webmcpRefs[tool.name] = tool;
          } catch (e) {}
          return originalRegister(tool);
        };
      }
      const originalProvide = mc.provideContext && mc.provideContext.bind(mc);
      if (originalProvide) {
        mc.provideContext = context => {
          try {
            for (const tool of (context && context.tools) || []) {
              S.webmcp.push({ name: tool.name, description: tool.description || '', inputSchema: tool.inputSchema || null });
              S.webmcpRefs[tool.name] = tool;
            }
          } catch (e) {}
          return originalProvide(context);
        };
      }
    }
  } catch (e) {}

  // ------------------------------------------------------------------ misc
  window.__sbMcpApplyConfig = cfg => {
    if (!cfg) return;
    S.cfg = cfg;
    window.__sbMcpCfg = cfg;
    S.offline = !!cfg.offline;
  };
  window.__sbMcpSetOffline = value => { S.offline = !!value; return S.offline; };
  window.__sbMcpDrain = () => ({
    navId: S.navId,
    console: S.console.slice(-1000),
    network: S.network.slice(-1000),
    recorded: S.recording ? S.recorded.slice() : [],
    recording: S.recording,
    pendingFileChooser: !!S.pendingFileChooser,
    annotating: !!S.annotating,
    actionConfig: S.showActions,
    webmcp: S.webmcp
  });
  window.__sbMcpPendingFileChooser = () => S.pendingFileChooser || document.querySelector('input[type="file"]');
  window.__sbMcpClearPendingFileChooser = () => { S.pendingFileChooser = null; return true; };
  window.__sbMcpReducedMotion = true;
  window.__sbMcpVersion = 3;
})();
"""


def bridge_source(cfg: Any) -> str:
    """Return the bridge script with the static configuration embedded."""
    payload = {
        "allowedOrigins": list(getattr(cfg, "allowed_origins", []) or []),
        "blockedOrigins": list(getattr(cfg, "blocked_origins", []) or []),
        "testIdAttribute": getattr(cfg, "test_id_attribute", "data-testid"),
        "offline": False,
    }
    return BRIDGE_JS.replace("__SB_MCP_CONFIG__", json.dumps(payload))
