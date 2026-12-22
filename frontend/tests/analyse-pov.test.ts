import { TextSelection } from "prosemirror-state";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/renderer/api/http";
import type { PovAnalysisResponse, PovProblem } from "../src/renderer/api/types";
import { analyseCaretParagraph } from "../src/renderer/layout/analysePov";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";

const headHop: PovProblem = { start: 8, end: 22, problem: "Head hop", explanation: "He cannot know.", ignored: false };
const headHopLine = {
  text: "Head hop: He cannot know.",
  button: expect.objectContaining({ label: "Ignore in this sentence" }) as unknown,
};
const CONTENT = "Ed woke.\n\nHe ran. She hated him.\n\nShe hid.\n";

beforeEach(() => {
  vi.spyOn(console, "error").mockImplementation(() => {});
});
afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

async function setup(content = CONTENT) {
  const editPanel = new EditPanel({
    api: {
      getChapterDocument: async () => ({ content, summary: null }),
      saveChapterDocument: async (_id: string, saved: string) => ({ content: saved, summary: null }),
    },
  });
  document.body.append(editPanel.element);
  await editPanel.load("ch-1");
  const analysePov = vi.fn(async (): Promise<PovAnalysisResponse> => ({ paragraphs: [[headHop]] }));
  const layout = { beginResponse: vi.fn(), cancelResponse: vi.fn(), showResponse: vi.fn(), pushMessage: vi.fn() };
  const run = (): Promise<void> => analyseCaretParagraph({ api: { analysePov }, editPanel, layout });
  return { editPanel, analysePov, layout, run };
}

function view(panel: EditPanel): WysiwygView {
  return (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
}

function putCaretIn(panel: EditPanel, words: string): void {
  const paragraph = Array.from(panel.element.querySelectorAll(".ProseMirror p")).find((p) => p.textContent?.includes(words))!;
  const inner = view(panel).view;
  const position = inner.posAtDOM(paragraph, 0);
  inner.dispatch(inner.state.tr.setSelection(TextSelection.create(inner.state.doc, position + 2)));
}

const marked = (panel: EditPanel): Array<string | null> =>
  Array.from(panel.element.querySelectorAll(".pov-problem"), (mark) => mark.textContent);

describe("/analyse-pov", () => {
  it("sends the caret's paragraph with the one before it, marks the problems and lists them", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");

    await run();

    expect(analysePov).toHaveBeenCalledWith("ch-1", ["He ran. She hated him."], "Ed woke.", []);
    expect(marked(editPanel)).toEqual(["She hated him."]);
    expect(layout.beginResponse.mock.invocationCallOrder[0]).toBeLessThan(layout.showResponse.mock.invocationCallOrder[0]);
    expect(layout.showResponse).toHaveBeenCalledWith([headHopLine]);
  });

  it("sends nothing before the first paragraph", async () => {
    const { editPanel, analysePov, run } = await setup();
    putCaretIn(editPanel, "Ed woke.");

    await run();

    expect(analysePov).toHaveBeenCalledWith("ch-1", ["Ed woke."], "", []);
  });

  it("says when a scene break stands between the paragraph and the one before it", async () => {
    const { editPanel, analysePov, run } = await setup(CONTENT.replace("\n\n", "\n\n---\n\n"));
    putCaretIn(editPanel, "He ran.");

    await run();

    expect(analysePov).toHaveBeenCalledWith("ch-1", ["He ran. She hated him."], "Ed woke.", [0]);
  });

  it("says so when there is no problem, and clears the paragraph's old marks", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");
    await run();
    analysePov.mockResolvedValue({ paragraphs: [[]] });

    await run();

    expect(marked(editPanel)).toEqual([]);
    expect(layout.showResponse).toHaveBeenLastCalledWith([{ text: "No point-of-view problems found in this paragraph." }]);
  });

  it("sends unsaved text", async () => {
    const { editPanel, analysePov, run } = await setup();
    putCaretIn(editPanel, "She hid.");
    const inner = view(editPanel).view;
    inner.dispatch(inner.state.tr.insertText("!", inner.state.selection.$head.end()));

    await run();

    expect(analysePov).toHaveBeenCalledWith("ch-1", ["She hid.!"], "He ran. She hated him.", []);
  });

  it("marks nothing in a paragraph edited while the model was reading it, and says why", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");
    analysePov.mockImplementation(async () => {
      const inner = view(editPanel).view;
      inner.dispatch(inner.state.tr.insertText("x", inner.state.selection.from));
      return { paragraphs: [[headHop]] };
    });

    await run();

    expect(marked(editPanel)).toEqual([]);
    expect(layout.showResponse).toHaveBeenCalledWith([
      { text: "The paragraph was edited while it was being analysed, so nothing is marked." },
      headHopLine,
    ]);
  });

  it("drops the answer when another chapter has been opened meanwhile", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");
    analysePov.mockImplementation(async () => {
      await editPanel.load("ch-2");
      return { paragraphs: [[headHop]] };
    });

    await run();

    expect(marked(editPanel)).toEqual([]);
    expect(layout.showResponse).not.toHaveBeenCalled();
    expect(layout.cancelResponse).toHaveBeenCalled();
  });

  it("asks for a perspective when the document has none", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");
    analysePov.mockRejectedValue(new ApiError(409, "no_narrative_perspective: none"));

    await run();

    expect(layout.cancelResponse).toHaveBeenCalled();
    expect(layout.pushMessage).toHaveBeenCalledWith(expect.stringContaining("Choose a narrative perspective"));
  });

  it("gives the chat box back and reports any other failure", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    putCaretIn(editPanel, "He ran.");
    analysePov.mockRejectedValue(new ApiError(502, "ai_unavailable: boom"));

    await run();

    expect(layout.cancelResponse).toHaveBeenCalled();
    expect(layout.pushMessage).toHaveBeenCalledWith("Analyse point of view: ai_unavailable: boom");
  });

  it("asks for the WYSIWYG view in raw mode", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    editPanel.setMode("raw");

    await run();

    expect(analysePov).not.toHaveBeenCalled();
    expect(layout.pushMessage).toHaveBeenCalledWith(expect.stringContaining("WYSIWYG"));
  });

  it("asks for a chapter when none is open", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    editPanel.clear();

    await run();

    expect(analysePov).not.toHaveBeenCalled();
    expect(layout.pushMessage).toHaveBeenCalledWith("Open a chapter to analyse it.");
  });

  it("asks for a paragraph with text when the caret's is empty", async () => {
    const { editPanel, analysePov, layout, run } = await setup();
    editPanel.setContent("");

    await run();

    expect(analysePov).not.toHaveBeenCalled();
    expect(layout.pushMessage).toHaveBeenCalledWith("Put the cursor in a paragraph to analyse it.");
  });
});
