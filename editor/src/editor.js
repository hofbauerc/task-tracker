// Markdown live-preview editor for Task Tracker.
//
// Runs inside a QWebEngineView. Python talks to it through `window.editorApi`
// (runJavaScript) and it talks back through the QWebChannel object `bridge`.

import { EditorSelection, EditorState, StateEffect, StateField } from "@codemirror/state";
import {
  Decoration,
  drawSelection,
  dropCursor,
  EditorView,
  keymap,
  placeholder,
  ViewPlugin,
  WidgetType,
} from "@codemirror/view";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import { markdown, markdownKeymap, markdownLanguage } from "@codemirror/lang-markdown";
import { HighlightStyle, syntaxHighlighting } from "@codemirror/language";
import { autocompletion, completionKeymap } from "@codemirror/autocomplete";
import { highlightSelectionMatches, search, searchKeymap } from "@codemirror/search";
import { tags as t } from "@lezer/highlight";

// ------------------------------------------------------------------ state shared with Python

let bridge = null; // QWebChannel object, null when opened in a plain browser
let docId = 0;
let baseUrl = document.baseURI;
let titles = []; // [{title, kind}]
let titleSet = new Set(); // lower-case titles, for resolved/unresolved links

const refreshDecorations = StateEffect.define();

// ------------------------------------------------------------------ regexes

const IMG_RE = /!\[([^\]\n]*)\]\(\s*<?([^)\s>]+)>?(?:\s+"[^"]*")?\s*\)/g;
const WIKI_RE = /\[\[([^[\]|#\n]+)(?:[#|][^[\]\n]*)?\]\]/g;
const URL_RE = /\bhttps?:\/\/[^\s<>()\]]+/g;
const MDLINK_RE = /\[([^\]\n]*)\]\(\s*(https?:\/\/[^)\s]+)[^)]*\)/g;
const DATE_HEADING_RE = /^## \d{4}-\d{2}-\d{2}\s*$/;
const TASK_RE = /^(\s*(?:[-*+]|\d+[.)])\s+)\[([ xX])\]/;
// [name](relative/path/into/attachments) – not preceded by "!" (that's an embed)
const FILELINK_RE = /(^|[^!])\[([^\]\n]*)\]\(\s*<?([^)\s>]+)>?\s*\)/g;
const VIDEO_EXT_RE = /\.(webm|mp4|m4v|mov|mkv|ogv)$/i;

// ------------------------------------------------------------------ images (block widgets)

function resolveUrl(src) {
  try {
    return new URL(src.replace(/ /g, "%20"), baseUrl).href;
  } catch {
    return src;
  }
}

function parseImage(m) {
  const alt = m[1];
  const src = m[2];
  const sizeMatch = alt.match(/\|\s*(\d+)(?:\s*x\s*(\d+))?\s*$/);
  return {
    kind: VIDEO_EXT_RE.test(src) ? "video" : "image",
    alt: sizeMatch ? alt.slice(0, sizeMatch.index) : alt,
    width: sizeMatch ? parseInt(sizeMatch[1], 10) : null,
    url: resolveUrl(src),
  };
}

function isAttachmentLink(target) {
  return !/^[a-z]+:/i.test(target) && !target.startsWith("#") && /(^|\/)attachments\//.test(target);
}

function fileName(url) {
  try {
    return decodeURIComponent(url.split("/").pop());
  } catch {
    return url.split("/").pop();
  }
}

function fileBadge(name) {
  const m = name.match(/\.([a-z0-9]{1,5})$/i);
  return m ? m[1].toUpperCase() : "FILE";
}

function openExternally(url) {
  bridge?.openUrl(url);
}

function videoFallback(view, url) {
  const box = document.createElement("div");
  box.className = "cm-file-chip cm-video-fallback";
  box.innerHTML = '<span class="cm-file-badge">VIDEO</span><span class="cm-file-name"></span>' +
    '<span class="cm-file-hint">can\'t play here · click to open in your video player</span>';
  box.querySelector(".cm-file-name").textContent = fileName(url);
  box.addEventListener("click", (e) => {
    e.preventDefault();
    openExternally(url);
  });
  return box;
}

class ImagesWidget extends WidgetType {
  constructor(images) {
    super();
    this.images = images;
    this.key = JSON.stringify(images);
  }
  eq(other) {
    return other.key === this.key;
  }
  toDOM(view) {
    const wrap = document.createElement("div");
    wrap.className = "cm-images";
    for (const img of this.images) {
      if (img.kind === "video") {
        const v = document.createElement("video");
        v.src = img.url;
        v.controls = true;
        v.preload = "metadata";
        if (img.width) v.style.width = `min(${img.width}px, 100%)`;
        v.addEventListener("loadedmetadata", () => view.requestMeasure());
        v.addEventListener("error", () => {
          v.replaceWith(videoFallback(view, img.url));
          view.requestMeasure();
        });
        wrap.appendChild(v);
        continue;
      }
      const el = document.createElement("img");
      el.src = img.url;
      el.alt = img.alt;
      el.title = "Click to enlarge";
      if (img.width) el.style.width = `min(${img.width}px, 100%)`;
      el.addEventListener("load", () => view.requestMeasure());
      el.addEventListener("error", () => {
        const broken = document.createElement("div");
        broken.className = "cm-image-broken";
        broken.textContent = `Image not found: ${decodeURI(img.url)}`;
        el.replaceWith(broken);
        view.requestMeasure();
      });
      el.addEventListener("click", (e) => {
        e.preventDefault();
        showOverlay(img.url);
      });
      wrap.appendChild(el);
    }
    return wrap;
  }
  get estimatedHeight() {
    return 200;
  }
  ignoreEvent() {
    return true;
  }
}

class FilesWidget extends WidgetType {
  constructor(files) {
    super();
    this.files = files;
    this.key = JSON.stringify(files);
  }
  eq(other) {
    return other.key === this.key;
  }
  toDOM() {
    const wrap = document.createElement("div");
    wrap.className = "cm-files";
    for (const f of this.files) {
      const chip = document.createElement("div");
      chip.className = "cm-file-chip";
      chip.title = "Click to open with the default application";
      const badge = document.createElement("span");
      badge.className = "cm-file-badge";
      badge.textContent = fileBadge(f.name);
      const name = document.createElement("span");
      name.className = "cm-file-name";
      name.textContent = f.label || f.name;
      chip.append(badge, name);
      chip.addEventListener("click", (e) => {
        e.preventDefault();
        openExternally(f.url);
      });
      wrap.appendChild(chip);
    }
    return wrap;
  }
  get estimatedHeight() {
    return 44;
  }
  ignoreEvent() {
    return true;
  }
}

function buildImageDecorations(state) {
  const decos = [];
  for (let i = 1; i <= state.doc.lines; i++) {
    const line = state.doc.line(i);
    if (!line.text.includes("](")) continue;
    const images = [];
    IMG_RE.lastIndex = 0;
    let m;
    while ((m = IMG_RE.exec(line.text))) images.push(parseImage(m));
    const files = [];
    FILELINK_RE.lastIndex = 0;
    while ((m = FILELINK_RE.exec(line.text))) {
      if (isAttachmentLink(m[3])) {
        const url = resolveUrl(m[3]);
        files.push({ url, name: fileName(url), label: m[2] });
      }
    }
    if (images.length) {
      decos.push(
        Decoration.widget({ widget: new ImagesWidget(images), block: true, side: 1 }).range(line.to),
      );
    }
    if (files.length) {
      decos.push(
        Decoration.widget({ widget: new FilesWidget(files), block: true, side: 2 }).range(line.to),
      );
    }
  }
  return Decoration.set(decos, true);
}

const imageField = StateField.define({
  create: buildImageDecorations,
  update(value, tr) {
    if (tr.docChanged || tr.effects.some((e) => e.is(refreshDecorations))) {
      return buildImageDecorations(tr.state);
    }
    return value;
  },
  provide: (f) => EditorView.decorations.from(f),
});

// ------------------------------------------------------------------ inline decorations

function buildInlineDecorations(view) {
  const decos = [];
  for (const { from, to } of view.visibleRanges) {
    let pos = from;
    while (pos <= to) {
      const line = view.state.doc.lineAt(pos);
      const text = line.text;
      if (DATE_HEADING_RE.test(text)) {
        decos.push(Decoration.line({ class: "cm-date-heading" }).range(line.from));
      }
      WIKI_RE.lastIndex = 0;
      let m;
      while ((m = WIKI_RE.exec(text))) {
        const title = m[1].trim();
        const resolved = titleSet.has(title.toLowerCase());
        decos.push(
          Decoration.mark({
            class: resolved ? "cm-wikilink" : "cm-wikilink cm-unresolved",
            attributes: { title: resolved ? `Ctrl+Click to open “${title}”` : `“${title}” does not exist` },
          }).range(line.from + m.index, line.from + m.index + m[0].length),
        );
      }
      const task = text.match(TASK_RE);
      if (task) {
        const start = line.from + task[1].length;
        decos.push(
          Decoration.mark({ class: task[2] === " " ? "cm-task" : "cm-task cm-task-done" }).range(
            start,
            start + 3,
          ),
        );
      }
      pos = line.to + 1;
    }
  }
  return Decoration.set(decos, true);
}

const inlinePlugin = ViewPlugin.fromClass(
  class {
    constructor(view) {
      this.decorations = buildInlineDecorations(view);
    }
    update(u) {
      if (
        u.docChanged ||
        u.viewportChanged ||
        u.transactions.some((tr) => tr.effects.some((e) => e.is(refreshDecorations)))
      ) {
        this.decorations = buildInlineDecorations(u.view);
      }
    }
  },
  { decorations: (v) => v.decorations },
);

// ------------------------------------------------------------------ mouse: links & checkboxes

function findAt(re, text, offset) {
  re.lastIndex = 0;
  let m;
  while ((m = re.exec(text))) {
    if (offset >= m.index && offset <= m.index + m[0].length) return m;
  }
  return null;
}

const mouseHandlers = EditorView.domEventHandlers({
  mousedown(e, view) {
    if (e.button !== 0) return false;
    const pos = view.posAtCoords({ x: e.clientX, y: e.clientY });
    if (pos == null) return false;
    const line = view.state.doc.lineAt(pos);
    const offset = pos - line.from;

    if (e.ctrlKey || e.metaKey) {
      const wiki = findAt(WIKI_RE, line.text, offset);
      if (wiki) {
        e.preventDefault();
        bridge?.openLink(wiki[1].trim());
        return true;
      }
      const local = findAt(FILELINK_RE, line.text, offset);
      if (local && isAttachmentLink(local[3])) {
        e.preventDefault();
        openExternally(resolveUrl(local[3]));
        return true;
      }
      const md = findAt(MDLINK_RE, line.text, offset);
      const url = md ? md[2] : findAt(URL_RE, line.text, offset)?.[0];
      if (url) {
        e.preventDefault();
        bridge?.openUrl(url);
        return true;
      }
      return false;
    }

    const task = line.text.match(TASK_RE);
    if (task) {
      const start = task[1].length;
      if (offset >= start && offset <= start + 3) {
        const checked = task[2] !== " ";
        e.preventDefault();
        view.dispatch({
          changes: { from: line.from + start + 1, to: line.from + start + 2, insert: checked ? " " : "x" },
        });
        return true;
      }
    }
    return false;
  },
});

// ------------------------------------------------------------------ paste & drop

function insertImages(view, snippets) {
  if (!snippets.length) return;
  const { state } = view;
  const head = state.selection.main.head;
  const line = state.doc.lineAt(head);
  const before = state.sliceDoc(line.from, head);
  const after = state.sliceDoc(head, line.to);
  const insert = (before.trim() ? "\n" : "") + snippets.join("\n") + (after.trim() ? "\n" : "");
  const sel = state.selection.main;
  const end = sel.from + insert.length;
  view.dispatch({
    changes: { from: sel.from, to: sel.to, insert },
    selection: { anchor: end },
    scrollIntoView: true,
    userEvent: "input.paste",
  });
  view.focus();
}

function readAsBase64(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result).split(",", 2)[1] || "");
    r.onerror = () => reject(r.error);
    r.readAsDataURL(file);
  });
}

const IMAGE_NAME_RE = /\.(png|jpe?g|gif|webp|bmp|svg)$/i;

const transferHandlers = EditorView.domEventHandlers({
  paste(e, view) {
    if (!bridge) return false;
    e.preventDefault();
    bridge.handlePaste((raw) => {
      const res = JSON.parse(raw || "{}");
      if (res.snippets && res.snippets.length) {
        insertImages(view, res.snippets);
      } else if (res.text) {
        view.dispatch(view.state.replaceSelection(res.text), {
          scrollIntoView: true,
          userEvent: "input.paste",
        });
      }
    });
    return true;
  },
  drop(e, view) {
    // Local files from a file manager are intercepted on the Qt side; this handles
    // in-page drags such as an image dragged out of a browser.
    const files = [...(e.dataTransfer?.files || [])].filter(
      (f) => f.type.startsWith("image/") || IMAGE_NAME_RE.test(f.name),
    );
    if (!files.length || !bridge) return false;
    e.preventDefault();
    const pos = view.posAtCoords({ x: e.clientX, y: e.clientY }) ?? view.state.selection.main.head;
    view.dispatch({ selection: { anchor: pos } });
    Promise.all(
      files.map((f) =>
        readAsBase64(f).then((b64) => new Promise((res) => bridge.saveImageData(f.name, b64, res))),
      ),
    ).then((snippets) => insertImages(view, snippets.filter(Boolean)));
    return true;
  },
});

// ------------------------------------------------------------------ wikilink autocomplete

const KIND_LABEL = { task: "Task", daily: "Daily", page: "Note" };

function wikiCompletions(ctx) {
  const m = ctx.matchBefore(/\[\[[^[\]\n]*/);
  if (!m) return null;
  return {
    from: m.from + 2,
    validFor: /^[^[\]\n]*$/,
    options: titles.map((x) => ({
      label: x.title,
      detail: KIND_LABEL[x.kind] || x.kind,
      apply(view, completion, from, to) {
        const closing = view.state.sliceDoc(to, to + 2) === "]]";
        const insert = completion.label + (closing ? "" : "]]");
        view.dispatch({
          changes: { from, to, insert },
          selection: { anchor: from + completion.label.length + 2 },
        });
      },
    })),
  };
}

// ------------------------------------------------------------------ commands

function toggleWrap(mark) {
  return (view) => {
    view.dispatch(
      view.state.changeByRange((r) => {
        const text = view.state.sliceDoc(r.from, r.to);
        const n = mark.length;
        const outerBefore = view.state.sliceDoc(r.from - n, r.from);
        const outerAfter = view.state.sliceDoc(r.to, r.to + n);
        if (outerBefore === mark && outerAfter === mark) {
          return {
            changes: [
              { from: r.from - n, to: r.from },
              { from: r.to, to: r.to + n },
            ],
            range: EditorSelection.range(r.from - n, r.to - n),
          };
        }
        return {
          changes: [
            { from: r.from, insert: mark },
            { from: r.to, insert: mark },
          ],
          range: EditorSelection.range(r.from + n, r.to + n),
        };
      }),
    );
    return true;
  };
}

function insertTime(view) {
  const now = new Date();
  const hh = String(now.getHours()).padStart(2, "0");
  const mm = String(now.getMinutes()).padStart(2, "0");
  view.dispatch(view.state.replaceSelection(`${hh}:${mm} `), { scrollIntoView: true });
  return true;
}

// ------------------------------------------------------------------ theme

const highlight = HighlightStyle.define([
  { tag: t.heading1, fontSize: "1.75em", fontWeight: "750", letterSpacing: "-0.02em" },
  { tag: t.heading2, fontSize: "1.4em", fontWeight: "700", letterSpacing: "-0.01em" },
  { tag: t.heading3, fontSize: "1.18em", fontWeight: "650" },
  { tag: [t.heading4, t.heading5, t.heading6], fontWeight: "650" },
  { tag: t.strong, fontWeight: "700" },
  { tag: t.emphasis, fontStyle: "italic" },
  { tag: t.strikethrough, textDecoration: "line-through", color: "var(--muted)" },
  { tag: t.link, color: "var(--accent-text)" },
  { tag: t.url, color: "var(--faint)" },
  {
    tag: t.monospace,
    fontFamily: "var(--mono)",
    fontSize: "0.9em",
    color: "var(--code)",
    backgroundColor: "var(--hover)",
    borderRadius: "4px",
    padding: "1px 3px",
  },
  { tag: t.quote, color: "var(--muted)", fontStyle: "italic" },
  { tag: [t.processingInstruction, t.contentSeparator], color: "var(--faint)" },
]);

const baseTheme = EditorView.theme({
  "&": { height: "100%", color: "var(--text)", backgroundColor: "var(--base)" },
  "&.cm-focused": { outline: "none" },
  ".cm-scroller": {
    fontFamily: "var(--sans)",
    fontSize: "15px",
    lineHeight: "1.7",
    padding: "8px 0 40vh 0",
  },
  ".cm-content": { maxWidth: "820px", margin: "0 auto", padding: "0 28px", caretColor: "var(--accent)" },
  ".cm-cursor, .cm-dropCursor": { borderLeftColor: "var(--accent)", borderLeftWidth: "2px" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, ::selection":
    { backgroundColor: "var(--selection) !important" },
  ".cm-placeholder": { color: "var(--faint)" },
  ".cm-tooltip": {
    backgroundColor: "var(--elevated)",
    color: "var(--text)",
    border: "1px solid var(--border)",
    borderRadius: "10px",
    boxShadow: "0 8px 30px rgba(0,0,0,.18)",
    overflow: "hidden",
  },
  ".cm-tooltip-autocomplete > ul": { fontFamily: "var(--sans)", padding: "4px" },
  ".cm-tooltip-autocomplete > ul > li": { padding: "4px 10px !important", borderRadius: "6px" },
  ".cm-tooltip-autocomplete > ul > li[aria-selected]": {
    backgroundColor: "var(--accent)",
    color: "#ffffff",
  },
  ".cm-completionDetail": { opacity: "0.65", marginLeft: "1em", fontStyle: "normal", fontSize: "0.85em" },
  ".cm-panels": { backgroundColor: "var(--elevated)", color: "var(--text)", borderColor: "var(--border)" },
  ".cm-panels input, .cm-panels button": { fontFamily: "var(--sans)" },
  ".cm-searchMatch": { backgroundColor: "var(--search-hl)", borderRadius: "3px" },
  ".cm-selectionMatch": { backgroundColor: "var(--accent-soft)" },
});

// ------------------------------------------------------------------ editor setup

let sendTimer = null;
let pendingSend = false;

function flush() {
  if (!pendingSend || !bridge) return;
  clearTimeout(sendTimer);
  pendingSend = false;
  bridge.textChanged(docId, view.state.doc.toString());
}

const changeListener = EditorView.updateListener.of((u) => {
  if (!u.docChanged) return;
  pendingSend = true;
  clearTimeout(sendTimer);
  sendTimer = setTimeout(flush, 150);
});

function extensions() {
  return [
    history(),
    drawSelection(),
    dropCursor(),
    EditorView.lineWrapping,
    EditorState.allowMultipleSelections.of(true),
    markdown({ base: markdownLanguage }),
    syntaxHighlighting(highlight),
    highlightSelectionMatches(),
    search({ top: true }),
    autocompletion({ override: [wikiCompletions], icons: false }),
    placeholder("Start writing… (Ctrl+V pastes screenshots, [[ links to other items)"),
    imageField,
    inlinePlugin,
    mouseHandlers,
    transferHandlers,
    changeListener,
    baseTheme,
    keymap.of([
      { key: "Mod-b", run: toggleWrap("**") },
      { key: "Mod-i", run: toggleWrap("*") },
      { key: "Mod-Shift-t", run: insertTime },
      ...markdownKeymap,
      ...completionKeymap,
      ...searchKeymap,
      ...historyKeymap,
      ...defaultKeymap,
      indentWithTab,
    ]),
    EditorView.domEventHandlers({ blur: () => flush() }),
  ];
}

const view = new EditorView({
  state: EditorState.create({ doc: "", extensions: extensions() }),
  parent: document.getElementById("editor"),
});

// ------------------------------------------------------------------ image overlay

const overlay = document.getElementById("overlay");
const overlayImg = overlay.querySelector("img");

function showOverlay(url) {
  overlayImg.src = url;
  overlay.hidden = false;
}

function hideOverlay() {
  overlay.hidden = true;
  overlayImg.removeAttribute("src");
  view.focus();
}

overlay.addEventListener("click", hideOverlay);
document.addEventListener(
  "keydown",
  (e) => {
    if (!overlay.hidden && e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      hideOverlay();
    }
  },
  true,
);

// ------------------------------------------------------------------ API for Python

window.editorApi = {
  setDocument(id, text, base, cursor, focus) {
    flush();
    docId = id;
    baseUrl = base || document.baseURI;
    view.setState(EditorState.create({ doc: text, extensions: extensions() }));
    const pos = cursor == null ? 0 : Math.max(0, Math.min(cursor, text.length));
    view.dispatch({ selection: { anchor: pos }, scrollIntoView: cursor != null });
    if (cursor == null) view.scrollDOM.scrollTop = 0;
    if (focus) view.focus();
  },
  insertAt(x, y, snippets) {
    const pos = view.posAtCoords({ x, y }) ?? view.state.selection.main.head;
    view.dispatch({ selection: { anchor: pos } });
    insertImages(view, snippets);
  },
  replaceText(text, cursor) {
    // Replace content of the current document (e.g. "Add update"), keeping undo history.
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: text },
      selection: { anchor: Math.min(cursor ?? text.length, text.length) },
      scrollIntoView: true,
    });
    view.focus();
  },
  getText() {
    return view.state.doc.toString();
  },
  setTitles(list) {
    titles = list;
    titleSet = new Set(list.map((x) => x.title.toLowerCase()));
    view.dispatch({ effects: refreshDecorations.of(null) });
  },
  setTheme(dark, vars) {
    const root = document.documentElement;
    root.dataset.theme = dark ? "dark" : "light";
    root.style.colorScheme = dark ? "dark" : "light";
    for (const [k, v] of Object.entries(vars || {})) root.style.setProperty(k, v);
  },
  selectRange(from, length) {
    const max = view.state.doc.length;
    const a = Math.max(0, Math.min(from, max));
    const b = Math.max(0, Math.min(from + (length || 0), max));
    view.dispatch({
      selection: { anchor: a, head: b },
      effects: EditorView.scrollIntoView(a, { y: "center" }),
    });
    view.focus();
  },
  focus() {
    view.focus();
  },
  flush,
};

if (window.qt && window.QWebChannel) {
  new QWebChannel(qt.webChannelTransport, (channel) => {
    bridge = channel.objects.bridge;
    bridge.ready();
  });
}
