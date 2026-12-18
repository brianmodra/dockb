import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WordNote } from "../src/renderer/api/types";
import { AppLayout } from "../src/renderer/layout/layout";
import { WordNotesController, type WordNotesControllerOptions, type WordNotesFor } from "../src/renderer/layout/wordNotes";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";

const gerund: WordNote = { kind: "gerund", start: 0, end: 7, message: '"Running" is a gerund.' };

afterEach(() => {
  document.body.replaceChildren();
});

describe("WordNotesController", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  function setup(initial: string[]) {
    const state = { texts: initial, language: "en-US", shown: (() => undefined) as WordNotesFor };
    const getWordNotes = vi.fn<WordNotesControllerOptions["api"]["getWordNotes"]>(async (paragraphs) => ({
      paragraphs: paragraphs.map((text) => (text.startsWith("Running") ? [gerund] : [])),
    }));
    const onMessage = vi.fn();
    const controller = new WordNotesController({
      api: { getWordNotes },
      target: {
        paragraphTexts: () => state.texts,
        setWordNotes: (notesFor) => {
          state.shown = notesFor;
        },
      },
      language: () => state.language,
      onMessage,
    });
    const settle = async (): Promise<void> => {
      controller.schedule();
      await vi.runAllTimersAsync();
    };
    return { state, getWordNotes, onMessage, controller, settle };
  }

  it("asks about the whole chapter once the writer pauses, and shows the answer", async () => {
    const { state, getWordNotes, controller } = setup(["Running was fun.", "", "He left."]);

    controller.schedule();
    await vi.advanceTimersByTimeAsync(100);
    controller.schedule();
    expect(getWordNotes).not.toHaveBeenCalled();
    await vi.runAllTimersAsync();

    expect(getWordNotes.mock.calls).toEqual([[["Running was fun.", "He left."], "en-US"]]);
    expect(state.shown("Running was fun.")).toEqual([gerund]);
    expect(state.shown("He left.")).toEqual([]);
  });

  it("asks only about the paragraphs that changed", async () => {
    const { state, getWordNotes, settle } = setup(["Running was fun.", "He left."]);
    await settle();

    state.texts = ["Running was fun.", "He left early."];
    await settle();
    await settle();

    expect(getWordNotes.mock.calls.map(([paragraphs]) => paragraphs)).toEqual([
      ["Running was fun.", "He left."],
      ["He left early."],
    ]);
    expect(state.shown("Running was fun.")).toEqual([gerund]);
  });

  it("asks again about everything when the language changes", async () => {
    const { state, getWordNotes, settle } = setup(["Running was fun."]);
    await settle();

    state.language = "de";
    await settle();

    expect(getWordNotes).toHaveBeenLastCalledWith(["Running was fun."], "de");
  });

  it("asks about text typed while an answer was on its way once that answer arrives", async () => {
    const { state, getWordNotes, controller, settle } = setup(["Running was fun."]);
    let answer!: (value: { paragraphs: WordNote[][] }) => void;
    getWordNotes.mockImplementationOnce(() => new Promise((resolve) => (answer = resolve)));
    controller.schedule();
    await vi.runAllTimersAsync();

    state.texts = ["Running was fun.", "Running hurts."];
    await settle();
    expect(getWordNotes).toHaveBeenCalledTimes(1);

    answer({ paragraphs: [[gerund]] });
    await vi.runAllTimersAsync();

    expect(getWordNotes).toHaveBeenLastCalledWith(["Running hurts."], "en-US");
    expect(state.shown("Running hurts.")).toEqual([gerund]);
  });

  it("reports a failure once, not at every pause", async () => {
    const { getWordNotes, onMessage, settle } = setup(["Running was fun."]);
    getWordNotes.mockRejectedValue(new Error("down"));

    await settle();
    await settle();

    expect(getWordNotes).toHaveBeenCalledTimes(2);
    expect(onMessage).toHaveBeenCalledTimes(1);
  });
});

describe("WysiwygView word notes", () => {
  function mounted(onHoverNote?: (message: string | null) => void) {
    const onChange = vi.fn();
    const view = new WysiwygView({ onHoverNote, onChange });
    document.body.append(view.element);
    view.setContent("He left.\n\nRunning was fun.");
    const before = view.content();
    view.setWordNotes((text) => (text.startsWith("Running") ? [gerund] : undefined));
    return { view, onChange, before };
  }
  const marks = (view: WysiwygView): HTMLElement[] => Array.from(view.element.querySelectorAll<HTMLElement>(".word-note"));

  it("marks the noted words without changing the text", () => {
    const { view, onChange, before } = mounted();

    expect(view.paragraphTexts()).toEqual(["He left.", "Running was fun."]);
    expect(marks(view).map((mark) => mark.textContent)).toEqual(["Running"]);
    expect(view.content()).toBe(before);
    expect(onChange).not.toHaveBeenCalled();
  });

  it("keeps a mark on its word while the writer types before it", () => {
    const { view } = mounted();

    view.view.dispatch(view.view.state.tr.insertText("Today ", 1));

    expect(marks(view).map((mark) => mark.textContent)).toEqual(["Running"]);
  });

  it("drops a mark as soon as its word is edited", () => {
    const { view } = mounted();
    const start = view.view.posAtDOM(marks(view)[0].firstChild!, 0);

    view.view.dispatch(view.view.state.tr.insertText("x", start + 3));

    expect(marks(view)).toEqual([]);
  });

  it("marks the right word after a hard line break", () => {
    const view = new WysiwygView({});
    document.body.append(view.element);
    view.setContent("He left.\\\nRunning was fun.");

    expect(view.paragraphTexts()).toEqual(["He left.\nRunning was fun."]);
    view.setWordNotes(() => [{ ...gerund, start: 9, end: 16 }]);

    expect(marks(view).map((mark) => mark.textContent)).toEqual(["Running"]);
  });

  it("names the note under the pointer, and null once the pointer leaves it", () => {
    const heard: Array<string | null> = [];
    const { view } = mounted((message) => heard.push(message));
    const mark = marks(view)[0];

    mark.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    mark.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    mark.parentElement!.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    mark.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    view.element.dispatchEvent(new MouseEvent("mouseleave"));

    expect(heard).toEqual([gerund.message, null, gerund.message, null]);
  });

  it("drops the note under the pointer when another text replaces it", () => {
    const heard: Array<string | null> = [];
    const { view } = mounted((message) => heard.push(message));
    marks(view)[0].dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));

    view.setContent("Other text.");

    expect(heard).toEqual([gerund.message, null]);
  });
});

describe("hover notes in the response area", () => {
  const strip = (layout: AppLayout): HTMLElement =>
    layout.element.querySelector<HTMLElement>('[data-testid="panel-response"]')!;

  it("shows in an empty strip and leaves it empty", () => {
    const layout = new AppLayout({});

    layout.showHoverNote("A gerund.");
    expect(strip(layout).hidden).toBe(false);
    expect(strip(layout).textContent).toBe("A gerund.");

    layout.clearHoverNote();
    expect(strip(layout).hidden).toBe(true);
    expect(strip(layout).textContent).toBe("");
  });

  it("stands in for a reply and gives it back with its buttons working", () => {
    const run = vi.fn();
    const layout = new AppLayout({ responseFunctions: { go: run } });
    layout.showResponse([{ text: "A reply" }, { button: { label: "Go", function: "go" } }]);

    layout.showHoverNote("A gerund.");
    layout.showHoverNote("Another gerund.");
    expect(strip(layout).textContent).toBe("Another gerund.");
    layout.clearHoverNote();

    expect(strip(layout).textContent).toBe("A replyGo");
    strip(layout).querySelector("button")!.click();
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("keeps the lines of several notes apart", () => {
    const layout = new AppLayout({});

    layout.showHoverNote("Head hop: He cannot know.\nA gerund.");

    expect(Array.from(strip(layout).children, (line) => line.textContent)).toEqual(["Head hop: He cannot know.", "A gerund."]);
    layout.clearHoverNote();
    expect(strip(layout).hidden).toBe(true);
  });

  it("never covers a menu or the spinner", () => {
    const layout = new AppLayout({});
    layout.showMenu([{ text: "Choose" }]);
    layout.showHoverNote("A gerund.");
    expect(strip(layout).textContent).toBe("Choose");

    layout.beginResponse();
    layout.showHoverNote("A gerund.");
    expect(strip(layout).textContent).not.toContain("gerund");
  });

  it("gives way to what is shown next, and does not bring the old text back", () => {
    const layout = new AppLayout({});
    layout.showResponse([{ text: "Old reply" }]);
    layout.showHoverNote("A gerund.");

    layout.showResponse([{ text: "New reply" }]);
    layout.clearHoverNote();

    expect(strip(layout).textContent).toBe("New reply");
  });

  it("lets a click on the noted word show who speaks there", () => {
    const layout = new AppLayout({});
    layout.showHoverNote("A gerund.");

    layout.showCaretNote([{ text: "Spoken by Mary" }]);

    expect(strip(layout).textContent).toBe("Spoken by Mary");
  });
});
