import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChapterListRow, CharacterVoice } from "../src/renderer/api/types";
import { LeftPanel, type LeftPanelApi } from "../src/renderer/layout/leftPanel";
import { voiceFilterLines } from "../src/renderer/layout/voiceFilter";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";

const NOW = Date.parse("2026-12-31T12:00:00+00:00");
const NOTE = "More slangy than Jael almost ever is.";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

function voice(changes: Partial<CharacterVoice> = {}): CharacterVoice {
  const line = { utterance_id: "u-1", chapter_id: "b", paragraph_id: "p-1", text: "Go now,", note: NOTE };
  return {
    character_id: "jael",
    title: "Jael",
    description: "Jael is plain.",
    analysed_at: "2026-12-30T12:00:00+00:00",
    unscored_lines: 0,
    wavering: [line],
    ...changes,
  };
}

describe("voiceFilterLines", () => {
  it("counts the lines and chapters where the voice wavers", () => {
    const [line] = voice().wavering;
    const wavering = [line, { ...line, utterance_id: "u-2" }, { ...line, utterance_id: "u-3", chapter_id: "c" }];
    expect(voiceFilterLines([voice({ wavering })], "Jael", NOW)).toEqual([
      "The voice of Jael wavers in 3 lines of 2 chapters. Point at a marked line to read how.",
    ]);
  });

  it("explains that a voice has not been analysed", () => {
    expect(voiceFilterLines([], "Jael", NOW)).toEqual([
      "The voice of Jael has not been analysed yet. Right-click their chapter and choose Analyse voice, or type /analyse-voice Jael.",
    ]);
    expect(voiceFilterLines([], null, NOW)[0]).toContain("No character's voice has been analysed yet.");
  });

  it("warns from a week after the analysis, and says whether any line has changed", () => {
    const week = "2026-12-24T12:00:00+00:00";
    const lines = (analysed_at: string, unscored_lines: number): string[] =>
      voiceFilterLines([voice({ analysed_at, unscored_lines })], "Jael", NOW);

    expect(lines("2026-12-24T12:00:01+00:00", 4)).toHaveLength(1);
    expect(lines(week, 0)[0]).toBe(
      "Warning: the voice of Jael was last analysed 7 days ago. None of their lines have changed since.",
    );
    expect(lines(week, 1)[0]).toContain("1 line is new or changed since.");
    expect(lines(week, 2)[0]).toContain("2 lines are new or changed since.");
  });

  it("says so when no line wavers", () => {
    expect(voiceFilterLines([voice({ wavering: [] })], "Jael", NOW)).toEqual(["The voice of Jael does not waver in any line."]);
    expect(voiceFilterLines([voice({ wavering: [] })], null, NOW)).toEqual(["No analysed voice wavers."]);
  });

  it("names only the voices that waver when it is about everybody", () => {
    const lines = voiceFilterLines([voice(), voice({ title: "Tobi", wavering: [] })], null, NOW);
    expect(lines).toHaveLength(1);
    expect(lines[0]).toContain("Jael");
  });
});

const CHAPTERS = ["a", "b", "jael"].map(
  (id) => ({ id, title: id, act: "", index: 0, category: id === "jael" ? "Character" : "Chapter" }) as ChapterListRow,
);

async function filteredPanel(voices: CharacterVoice[], name: string) {
  const api = {
    listChapters: vi.fn(async () => CHAPTERS),
    matchCharacter: vi.fn(async (_documentId: string, typed: string) =>
      typed.toLowerCase() === "jael" ? { id: "jael", title: "Jael" } : null,
    ),
    getVoices: vi.fn(async () => voices),
  };
  const onVoiceFilter = vi.fn();
  const onVoiceExplained = vi.fn();
  const onMessage = vi.fn();
  const panel = new LeftPanel({ api: api as unknown as LeftPanelApi, onVoiceFilter, onVoiceExplained, onMessage });
  document.body.append(panel.element);
  await panel.load("d1");
  onVoiceFilter.mockClear();
  choose("voice", name);
  await settle();
  return { panel, api, onVoiceFilter, onVoiceExplained, onMessage };
}

function choose(method: string, name: string): void {
  document.querySelector<HTMLSelectElement>("[data-testid='chapter-filter-method']")!.value = method;
  document.querySelector<HTMLInputElement>("[data-testid='chapter-filter-name']")!.value = name;
  document.querySelector<HTMLElement>("[data-testid='chapter-filter-apply']")!.click();
}

const settle = (): Promise<void> => new Promise((resolve) => setTimeout(resolve, 0));
const shown = (): string[] =>
  Array.from(document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']"), (row) => row.dataset.chapterId!);
const typedName = (): string => document.querySelector<HTMLInputElement>("[data-testid='chapter-filter-name']")!.value;

describe("the Voice filter", () => {
  it("lists the chapters where the voice wavers and marks the lines", async () => {
    const { api, onVoiceFilter, onVoiceExplained } = await filteredPanel([voice()], " jael ");

    expect(api.getVoices).toHaveBeenCalledWith("d1", "jael");
    expect(shown()).toEqual(["b"]);
    expect(typedName()).toBe("Jael");
    expect(onVoiceFilter).toHaveBeenLastCalledWith(new Map([["u-1", NOTE]]));
    expect(onVoiceExplained.mock.lastCall![0]).toHaveLength(1);
  });

  it("shows nothing and explains when the voice has not been analysed", async () => {
    const { onVoiceFilter, onVoiceExplained } = await filteredPanel([], "Jael");

    expect(shown()).toEqual([]);
    expect(onVoiceFilter).toHaveBeenLastCalledWith(new Map());
    expect(onVoiceExplained.mock.lastCall![0][0]).toContain("has not been analysed yet");
  });

  it("asks for everybody's voice when no name is typed", async () => {
    const { api } = await filteredPanel([voice()], "  ");

    expect(api.matchCharacter).not.toHaveBeenCalled();
    expect(api.getVoices).toHaveBeenCalledWith("d1", null);
    expect(shown()).toEqual(["b"]);
  });

  it("lists every chapter and says so when nobody has the name", async () => {
    const { api, onVoiceExplained } = await filteredPanel([voice()], "Nobody");

    expect(api.getVoices).not.toHaveBeenCalled();
    expect(shown()).toEqual(["a", "b", "jael"]);
    expect(onVoiceExplained).toHaveBeenLastCalledWith(["No character is called “Nobody”."]);
  });

  it("takes the marks away when the filter is cleared or replaced", async () => {
    const { onVoiceFilter } = await filteredPanel([voice()], "Jael");
    choose("spoken", "Jael");
    await settle();
    expect(onVoiceFilter).toHaveBeenLastCalledWith(null);

    choose("voice", "Jael");
    await settle();
    document.querySelector<HTMLElement>("[data-testid='chapter-filter-clear']")!.click();
    expect(onVoiceFilter).toHaveBeenLastCalledWith(null);
    expect(shown()).toEqual(["a", "b", "jael"]);
  });

  it("puts the introduction above its own explanation", async () => {
    const { panel, api, onVoiceExplained } = await filteredPanel([voice()], "Jael");
    api.matchCharacter.mockClear();

    panel.filterByVoice({ id: "jael", title: "Jael" }, ["Jael is plain."]);
    await settle();

    expect(api.matchCharacter).not.toHaveBeenCalled();
    expect(onVoiceExplained.mock.lastCall![0][0]).toBe("Jael is plain.");
    expect(onVoiceExplained.mock.lastCall![0]).toHaveLength(2);
  });

  it("reports a failure", async () => {
    const { api, onMessage } = await filteredPanel([voice()], "Jael");
    vi.spyOn(console, "error").mockImplementation(() => {});
    api.getVoices.mockRejectedValue(new Error("down"));

    choose("voice", "Jael");
    await settle();

    expect(onMessage).toHaveBeenCalled();
  });
});

describe("wavering lines in the text", () => {
  const buffer = [
    '<span data-par-id="p-1">',
    '“<span speaker="Jael" utterance="u-1">Go now,</span>” said Jael. “<span speaker="Tobi" utterance="u-2">Why?</span>”',
    "</span>",
  ].join("\n");

  function open(): WysiwygView {
    const view = new WysiwygView();
    document.body.append(view.element);
    return view;
  }
  const marked = (): string[] => Array.from(document.querySelectorAll(".wavering-line"), (node) => node.textContent ?? "");

  it("marks the line, in chapters loaded later too, and says how it wavers when it is pointed at", () => {
    const view = open();
    view.markWaveringLines(new Map([["u-1", NOTE]]));
    view.setContent(buffer);
    expect(marked()).toEqual(["Go now,"]);
    view.setContent(buffer);
    expect(marked()).toEqual(["Go now,"]);

    document.querySelector(".wavering-line")!.dispatchEvent(new MouseEvent("mouseover", { bubbles: true }));
    expect(document.querySelector(".note-tooltip:not([hidden])")?.textContent).toBe(NOTE);

    view.markWaveringLines(null);
    expect(marked()).toEqual([]);
  });

  it("drops the mark of a line that is edited and keeps it when other text is", () => {
    const view = open();
    view.setContent(buffer);
    view.markWaveringLines(new Map([["u-1", NOTE]]));

    view.view.dispatch(view.view.state.tr.insertText("Then ", 1));
    expect(marked()).toEqual(["Go now,"]);

    view.view.dispatch(view.view.state.tr.insertText("x", 10));
    expect(marked()).toEqual([]);
  });

  it("leaves the marks out of what is saved", () => {
    const view = open();
    view.setContent(buffer);
    const before = view.content();
    view.markWaveringLines(new Map([["u-1", NOTE]]));
    expect(view.content()).toBe(before);
  });
});
