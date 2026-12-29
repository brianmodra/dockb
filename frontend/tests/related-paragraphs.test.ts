import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { RelatedParagraphsResponse } from "../src/renderer/api/types";
import { RelatedParagraphs, type Place, type RelatedParagraphsOptions } from "../src/renderer/layout/relatedParagraphs";

const TITLES: Record<string, string> = { c1: "Debate 17", c2: "Debate 16", c3: "Setup 5" };

function answer(chapterId: string, overrides: Partial<RelatedParagraphsResponse> = {}): RelatedParagraphsResponse {
  return {
    indexed: true,
    passage_paragraph_ids: ["p1", "p2"],
    related: [{ chapter_id: chapterId, chapter_title: TITLES[chapterId], paragraph_id: `${chapterId}-far`, quote: "Oke sat down." }],
    ...overrides,
  };
}

function setUp() {
  const state = { documentId: "d1" as string | null, place: { chapterId: "c1", paragraphId: "p1" } as Place, online: true, arrives: true };
  const titles = { ...TITLES };
  const getRelatedParagraphs = vi.fn<RelatedParagraphsOptions["api"]["getRelatedParagraphs"]>(async () => answer("c2"));
  const goTo = vi.fn(async (place: Place) => {
    if (state.arrives) {
      state.place = place;
      related.chapterOpened();
    }
    return state.arrives;
  });
  const related = new RelatedParagraphs({
    api: { getRelatedParagraphs },
    documentId: () => state.documentId,
    place: () => state.place,
    titleOf: (chapterId) => titles[chapterId] ?? null,
    goTo,
    isOnline: () => state.online,
  });
  document.body.append(related.element);
  return { state, titles, related, getRelatedParagraphs, goTo };
}

const rows = () => Array.from(document.querySelectorAll<HTMLElement>("[data-testid='related-paragraph']"));
const backs = () => Array.from(document.querySelectorAll<HTMLElement>("[data-testid='related-back']"));
const settle = () => vi.advanceTimersByTimeAsync(1000);

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  document.body.replaceChildren();
});

describe("the list", () => {
  it("shows each related paragraph as its chapter and a quote", async () => {
    const { related, getRelatedParagraphs } = setUp();
    related.caretMoved();
    await settle();

    expect(getRelatedParagraphs).toHaveBeenCalledWith("d1", "c1", "p1");
    expect(rows().map((row) => Array.from(row.children, (part) => part.textContent))).toEqual([["Debate 16", "Oke sat down."]]);
    expect(related.element.hidden).toBe(false);
  });

  it("shows a quote as text and never as markup", async () => {
    const { related, getRelatedParagraphs } = setUp();
    const hostile = { ...answer("c2").related[0], quote: "<img src=x>", chapter_title: "<b>x</b>" };
    getRelatedParagraphs.mockResolvedValue(answer("c2", { related: [hostile] }));
    related.caretMoved();
    await settle();

    expect(related.element.querySelector("img, b")).toBeNull();
    expect(rows()[0].textContent).toContain("<img src=x>");
  });

  it("does not appear at all for a book without an index", async () => {
    const { related, getRelatedParagraphs } = setUp();
    expect(related.element.hidden).toBe(true);
    getRelatedParagraphs.mockResolvedValue({ indexed: false, passage_paragraph_ids: [], related: [] });
    related.caretMoved();
    await settle();

    expect(related.element.hidden).toBe(true);
  });

  it("says when an indexed book has nothing related", async () => {
    const { related, getRelatedParagraphs } = setUp();
    getRelatedParagraphs.mockResolvedValue(answer("c2", { related: [] }));
    related.caretMoved();
    await settle();

    expect(related.element.hidden).toBe(false);
    expect(related.element.textContent).toContain("No related paragraphs.");
  });

  it("asks once for a passage, and again when the cursor rests in another", async () => {
    const { state, related, getRelatedParagraphs } = setUp();
    related.caretMoved();
    await settle();
    state.place = { chapterId: "c1", paragraphId: "p2" };
    related.caretMoved();
    await settle();
    expect(getRelatedParagraphs).toHaveBeenCalledTimes(1);

    for (const paragraphId of ["p7", "p8", "p9"]) {
      state.place = { chapterId: "c1", paragraphId };
      related.caretMoved();
    }
    await settle();
    expect(getRelatedParagraphs.mock.calls.slice(1)).toEqual([["d1", "c1", "p9"]]);
  });

  it("asks once for a paragraph that no passage covers", async () => {
    const { related, getRelatedParagraphs } = setUp();
    getRelatedParagraphs.mockResolvedValue(answer("c2", { passage_paragraph_ids: [], related: [] }));
    related.caretMoved();
    await settle();
    related.caretMoved();
    await settle();

    expect(getRelatedParagraphs).toHaveBeenCalledTimes(1);
  });

  it("keeps the list in a new paragraph of the same chapter, and drops it in another chapter", async () => {
    const { state, related, getRelatedParagraphs } = setUp();
    related.caretMoved();
    await settle();
    state.place = { chapterId: "c1", paragraphId: null };
    related.caretMoved();
    await settle();
    expect(rows()).toHaveLength(1);

    state.place = { chapterId: "c3", paragraphId: null };
    related.caretMoved();
    await settle();
    expect(rows()).toHaveLength(0);
    expect(getRelatedParagraphs).toHaveBeenCalledTimes(1);
  });

  it("drops an answer that arrives after the cursor has moved on", async () => {
    const { state, related, getRelatedParagraphs } = setUp();
    let answerFirst: (value: RelatedParagraphsResponse) => void = () => {};
    getRelatedParagraphs.mockImplementationOnce(() => new Promise((resolve) => (answerFirst = resolve)));
    related.caretMoved();
    await settle();
    state.place = { chapterId: "c1", paragraphId: "p9" };
    getRelatedParagraphs.mockResolvedValueOnce(answer("c3", { passage_paragraph_ids: ["p9"] }));
    related.caretMoved();
    await settle();
    answerFirst(answer("c2"));
    await settle();

    expect(rows().map((row) => row.children[0].textContent)).toEqual(["Setup 5"]);
  });

  it("is hidden offline and after a failure, and asks again when the cursor next moves", async () => {
    const { state, related, getRelatedParagraphs } = setUp();
    related.caretMoved();
    await settle();
    state.online = false;
    related.caretMoved();
    await settle();
    expect(related.element.hidden).toBe(true);

    state.online = true;
    getRelatedParagraphs.mockRejectedValueOnce(new Error("down"));
    related.caretMoved();
    await settle();
    expect(related.element.hidden).toBe(true);
    related.caretMoved();
    await settle();
    expect(rows()).toHaveLength(1);
  });
});

describe("the way back", () => {
  async function followTo(harness: ReturnType<typeof setUp>, next: string): Promise<void> {
    rows()[0].click();
    harness.getRelatedParagraphs.mockResolvedValue(answer(next, { passage_paragraph_ids: [harness.state.place.paragraphId ?? ""] }));
    await settle();
    harness.related.caretMoved();
    await settle();
  }

  async function start(): Promise<ReturnType<typeof setUp>> {
    const harness = setUp();
    harness.related.caretMoved();
    await settle();
    return harness;
  }

  it("is one button that steps back through the places left", async () => {
    const harness = await start();
    expect(backs()).toHaveLength(0);

    await followTo(harness, "c3");
    expect(harness.goTo).toHaveBeenLastCalledWith({ chapterId: "c2", paragraphId: "c2-far" });
    expect(backs().map((back) => back.textContent)).toEqual(["Back to Debate 17"]);

    await followTo(harness, "c1");
    expect(backs().map((back) => back.textContent)).toEqual(["Back to Debate 16"]);

    backs()[0].click();
    await settle();
    expect(harness.goTo).toHaveBeenLastCalledWith({ chapterId: "c2", paragraphId: "c2-far" });
    expect(backs().map((back) => back.textContent)).toEqual(["Back to Debate 17"]);

    backs()[0].click();
    await settle();
    expect(harness.goTo).toHaveBeenLastCalledWith({ chapterId: "c1", paragraphId: "p1" });
    expect(backs()).toHaveLength(0);
  });

  it("stays while the cursor moves, even where there is no list", async () => {
    const harness = await start();
    await followTo(harness, "c3");
    harness.state.online = false;
    harness.state.place = { chapterId: "c2", paragraphId: "elsewhere" };
    harness.related.caretMoved();
    await settle();

    expect(rows()).toHaveLength(0);
    expect(backs()).toHaveLength(1);
    expect(harness.related.element.hidden).toBe(false);
  });

  it("goes when a chapter is opened another way, or another document is", async () => {
    const harness = await start();
    await followTo(harness, "c3");
    harness.related.chapterOpened();
    expect(backs()).toHaveLength(0);

    await followTo(harness, "c3");
    expect(backs()).toHaveLength(1);
    harness.state.documentId = "d2";
    harness.related.caretMoved();
    expect(backs()).toHaveLength(0);
    expect(rows()).toHaveLength(0);
  });

  it("does not change when the chapter could not be left", async () => {
    const harness = await start();
    harness.state.arrives = false;
    await followTo(harness, "c3");
    expect(backs()).toHaveLength(0);

    harness.state.arrives = true;
    await followTo(harness, "c3");
    harness.state.arrives = false;
    backs()[0].click();
    await settle();
    expect(backs().map((back) => back.textContent)).toEqual(["Back to Debate 17"]);
  });

  it("passes over a chapter that has been deleted", async () => {
    const harness = await start();
    await followTo(harness, "c3");
    await followTo(harness, "c1");
    delete harness.titles.c2;
    harness.state.place = { chapterId: "c3", paragraphId: "other" };
    harness.related.caretMoved();
    await settle();

    expect(backs().map((back) => back.textContent)).toEqual(["Back to Debate 17"]);
  });

  it("follows one click at a time", async () => {
    const harness = await start();
    const row = rows()[0];
    row.click();
    row.click();
    await settle();

    expect(harness.goTo).toHaveBeenCalledTimes(1);
  });
});
