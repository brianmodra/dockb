import { Prec, type Extension } from "@codemirror/state";
import { Decoration, MatchDecorator, ViewPlugin, type DecorationSet, type EditorView, type ViewUpdate } from "@codemirror/view";

const OPENING_TAG = /<\w+(?:\s+[\w-]+="[^"]*")+\s*>/g;
/** The space after an attribute goes with it. Left between two, it would start the next row whenever the first filled its own. */
const ATTRIBUTE = /[\w-]+="[^"]*"(?:\s*>|\s)?/g;

const unbroken = Decoration.mark({ class: "raw-attribute" });

const attributesInTags = new MatchDecorator({
  regexp: OPENING_TAG,
  decorate: (add, from, _to, tag) => {
    for (const attribute of tag[0].matchAll(ATTRIBUTE)) {
      const start = from + attribute.index;
      add(start, start + attribute[0].length, unbroken);
    }
  },
});

const attributeMarks = ViewPlugin.fromClass(
  class {
    decorations: DecorationSet;

    constructor(view: EditorView) {
      this.decorations = attributesInTags.createDeco(view);
    }

    update(update: ViewUpdate): void {
      this.decorations = attributesInTags.updateDeco(update, this.decorations);
    }
  },
  { decorations: (plugin) => plugin.decorations },
);

/**
 * Marks each attribute of a tag `raw-attribute`, which `styles.css` keeps on one row when it fits.
 * CodeMirror puts marks of the lowest precedence outermost; inside the syntax colours an attribute
 * would be cut into several elements, and a row could end between them.
 */
export const unbrokenAttributes: Extension = Prec.lowest(attributeMarks);
