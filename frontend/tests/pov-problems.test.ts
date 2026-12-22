import { TextSelection } from "prosemirror-state";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DocumentContentResponse, PovProblem } from "../src/renderer/api/types";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";

const TEXT = "He ran. Running was fun. She hated him.";
const gerundSentence: PovProblem = { start: 8, end: 24, problem: "Telling", explanation: "It sums up.", ignored: false };
const headHop: PovProblem = { start: 25, end: 39, problem: "Head hop", explanation: "He cannot know.", ignored: false };

const marked = (element: HTMLElement): string[] =>
  Array.from(element.querySelectorAll<HTMLElement>(".pov-problem"), (mark) => mark.textContent ?? "");
const hover = (element: Element): boolean => element.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));

afterEach(() => {
  document.body.replaceChildren();
});

describe("WysiwygView point-of-view problems", () => {
  function mounted(content = `He left.\n\n${TEXT}`) {
    const heard: Array<string | null> = [];
    const onChange = vi.fn();
    const view = new WysiwygView({ onChange, onHoverNote: (message) => heard.push(message) });
    document.body.append(view.element);
    view.setContent(content);
    return { view, heard, onChange };
  }
  const show = (view: WysiwygView, ...problems: PovProblem[]): void =>
    view.setPovProblems((text) => (text === TEXT ? problems : undefined));

  it("marks the sentences at fault without changing the text", () => {
    const { view, onChange } = mounted();
    const before = view.content();

    show(view, headHop);

    expect(marked(view.element)).toEqual(["She hated him."]);
    expect(view.content()).toBe(before);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("explains the sentence under the pointer until the pointer leaves it", () => {
    const { view, heard } = mounted();
    show(view, headHop);

    hover(view.element.querySelector(".pov-problem")!);
    hover(view.element.querySelector("p")!);

    expect(heard).toEqual(["Head hop: He cannot know.", null]);
  });

  it("shows the explanation above the sentence under the pointer, and hides it when the pointer leaves", () => {
    const { view } = mounted();
    show(view, headHop, { ...headHop, problem: "Filter word", explanation: "It reports.", ignored: false });
    const mark = view.element.querySelector<HTMLElement>(".pov-problem")!;
    mark.getClientRects = () => [new DOMRect(40, 200, 120, 20)] as unknown as DOMRectList;
    const tooltip = (): HTMLElement | null => document.querySelector<HTMLElement>(".note-tooltip:not([hidden])");

    hover(mark);

    expect(tooltip()?.textContent).toBe("Head hop: He cannot know.\nFilter word: It reports.");
    expect([tooltip()?.style.left, tooltip()?.style.top]).toEqual(["40px", "200px"]);
    hover(view.element.querySelector("p")!);
    expect(tooltip()).toBeNull();
    hover(mark);
    view.element.dispatchEvent(new MouseEvent("mouseleave"));
    expect(tooltip()).toBeNull();
  });

  it("shows the explanation below the sentence when there is no room for it above", () => {
    const { view } = mounted();
    show(view, headHop);
    const mark = view.element.querySelector<HTMLElement>(".pov-problem")!;
    mark.getClientRects = () => [new DOMRect(40, 30, 120, 20), new DOMRect(10, 50, 60, 20)] as unknown as DOMRectList;
    const tooltip = document.querySelector<HTMLElement>(".note-tooltip")!;
    tooltip.getBoundingClientRect = () => new DOMRect(0, 0, 200, 40);

    hover(mark);

    expect([tooltip.style.left, tooltip.style.top]).toEqual(["10px", "70px"]);
    expect(tooltip.classList.contains("note-tooltip--below")).toBe(true);

    mark.getClientRects = () => [new DOMRect(40, 300, 120, 20)] as unknown as DOMRectList;
    hover(view.element.querySelector("p")!);
    hover(mark);

    expect([tooltip.style.left, tooltip.style.top]).toEqual(["40px", "300px"]);
    expect(tooltip.classList.contains("note-tooltip--below")).toBe(false);
  });

  it("shows a gerund's explanation above it", () => {
    const { view } = mounted();
    view.setWordNotes((text) => (text === TEXT ? [{ kind: "gerund", start: 8, end: 15, message: "A gerund." }] : undefined));

    hover(view.element.querySelector(".word-note")!);

    expect(document.querySelector(".note-tooltip:not([hidden])")?.textContent).toBe("A gerund.");
  });

  it("explains every problem of one sentence", () => {
    const { view, heard } = mounted();
    show(view, headHop, { ...headHop, problem: "Filter word", explanation: "It reports.", ignored: false });

    hover(view.element.querySelector(".pov-problem")!);

    expect(heard).toEqual(["Head hop: He cannot know.\nFilter word: It reports."]);
  });

  it("explains a gerund inside a marked sentence together with the sentence", () => {
    const { view, heard } = mounted();
    show(view, gerundSentence);
    view.setWordNotes((text) => (text === TEXT ? [{ kind: "gerund", start: 8, end: 15, message: "A gerund." }] : undefined));

    hover(view.element.querySelector(".word-note")!);

    expect(heard).toEqual(["Telling: It sums up.\nA gerund."]);
  });

  it("tells what every mark at the caret says, from just before the text to just after it", () => {
    const { view } = mounted(TEXT);
    show(view, gerundSentence);
    view.setWordNotes(() => [{ kind: "gerund", start: 8, end: 15, message: "A gerund." }]);
    const told = (offset: number): string[] => {
      view.view.dispatch(view.view.state.tr.setSelection(TextSelection.create(view.view.state.doc, 1 + offset)));
      return view.notesAtCaret();
    };

    expect(told(7)).toEqual([]);
    expect(told(8)).toEqual(["Telling: It sums up.", "A gerund."]);
    expect(told(15)).toEqual(["Telling: It sums up.", "A gerund."]);
    expect(told(16)).toEqual(["Telling: It sums up."]);
    expect(told(24)).toEqual(["Telling: It sums up."]);
    expect(told(25)).toEqual([]);
  });

  it("leaves an ignored sentence unmarked", () => {
    const { view } = mounted();

    show(view, { ...gerundSentence, ignored: true }, headHop);

    expect(marked(view.element)).toEqual(["She hated him."]);
  });

  it("drops only the mark of the sentence that is edited", () => {
    const { view } = mounted(TEXT);
    show(view, gerundSentence, headHop);

    view.view.dispatch(view.view.state.tr.insertText("x", 30));

    expect(marked(view.element)).toEqual(["Running was fun."]);
  });

  it("clears a paragraph judged again without problems, and leaves the others", () => {
    const { view } = mounted(`He left.\n\n${TEXT}`);
    view.setPovProblems((text) => (text === TEXT ? [headHop] : [{ ...headHop, start: 0, end: 8 }]));

    show(view);

    expect(marked(view.element)).toEqual(["He left."]);
  });

  it("keeps the marks when the same text is loaded again, and loses those of changed text", () => {
    const { view } = mounted();
    show(view, headHop);

    view.setContent(`New first paragraph.\n\n${TEXT}`);
    expect(marked(view.element)).toEqual(["She hated him."]);

    view.setContent("He left.");
    expect(marked(view.element)).toEqual([]);
  });

  it("clears them all", () => {
    const { view } = mounted();
    show(view, headHop);

    view.clearPovProblems();

    expect(marked(view.element)).toEqual([]);
  });
});

describe("EditPanel point-of-view problems", () => {
  async function opened() {
    const panel = new EditPanel({
      api: {
        getChapterDocument: async (): Promise<DocumentContentResponse> => ({ content: `${TEXT}\n`, summary: null }),
        saveChapterDocument: async (_id: string, content: string): Promise<DocumentContentResponse> => ({ content, summary: null }),
      },
    });
    document.body.append(panel.element);
    await panel.load("ch-1");
    panel.setPovProblems(() => [headHop]);
    return panel;
  }

  it("keeps the marks over a save and a visit to the raw view", async () => {
    const panel = await opened();

    await panel.save();
    panel.setMode("raw");
    panel.setMode("wysiwyg");

    expect(marked(panel.element)).toEqual(["She hated him."]);
  });

  it("never carries a mark into another chapter, even onto the same words", async () => {
    const panel = await opened();

    await panel.load("ch-2");

    expect(marked(panel.element)).toEqual([]);
  });
});

describe("right-clicking a point-of-view problem", () => {
  async function openPanel() {
    const onPovProblem = vi.fn();
    const onDiagnostic = vi.fn();
    const panel = new EditPanel({
      api: {
        getChapterDocument: async () => ({ content: TEXT, summary: null }),
        saveChapterDocument: async (_id: string, saved: string) => ({ content: saved, summary: null }),
      },
      onPovProblem,
      onDiagnostic,
    });
    document.body.append(panel.element);
    await panel.load("ch-1");
    const wysiwyg = (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
    panel.setPovProblems(() => [headHop, { ...headHop, problem: "Filter word", explanation: "It reports.", examples: ["She glared."] }]);
    return { panel, wysiwyg, onPovProblem, onDiagnostic };
  }
  const rightClick = (element: Element): boolean =>
    element.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

  it("hands over the sentence with everything said of it", async () => {
    const { panel, onPovProblem } = await openPanel();

    rightClick(panel.element.querySelector(".pov-problem")!);

    expect(onPovProblem.mock.calls).toEqual([
      [{ sentence: "She hated him.", problems: [
        { message: "Head hop: He cannot know.", examples: [] },
        { message: "Filter word: It reports.", examples: ["She glared."] },
      ] }],
    ]);
  });

  it("does nothing for unmarked text", async () => {
    const { panel, onPovProblem } = await openPanel();

    rightClick(panel.element.querySelector(".ProseMirror p")!);

    expect(onPovProblem).not.toHaveBeenCalled();
  });

  it("gives way to a spelling squiggle on the word clicked", async () => {
    const { panel, wysiwyg, onPovProblem, onDiagnostic } = await openPanel();
    vi.spyOn(wysiwyg, "diagnosticAtPoint").mockReturnValue({ word: "hated" } as never);

    rightClick(panel.element.querySelector(".pov-problem")!);

    expect(onDiagnostic).toHaveBeenCalled();
    expect(onPovProblem).not.toHaveBeenCalled();
  });
});
