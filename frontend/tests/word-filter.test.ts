import { afterEach, describe, expect, it, vi } from "vitest";
import type { ChapterListRow, MutationResponse } from "../src/renderer/api/types";
import { LeftPanel, type LeftPanelApi } from "../src/renderer/layout/leftPanel";
import { WysiwygView } from "../src/renderer/layout/wysiwyg";
import { wordRanges } from "../src/renderer/layout/wordMatch";

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

function matched(text: string, words: string): string[] {
  return wordRanges(text, words).map(({ from, to }) => text.slice(from, to));
}

describe("wordRanges", () => {
  it("finds a word ignoring case, as a whole word or the start of one", () => {
    expect(matched("Cat, the catalogue and a CAT.", "cat")).toEqual(["Cat", "catalogue", "CAT"]);
  });

  it("does not find a word inside another word", () => {
    expect(matched("Bathe the bobcat.", "cat")).toEqual([]);
    expect(matched("Bathe the bobcat.", "the")).toEqual(["the"]);
  });

  it("finds a run of words with any whitespace between them, however they were typed", () => {
    expect(matched("Then\n  catalogues came; the dog.", "  the    cat ")).toEqual(["Then\n  catalogues"]);
  });

  it("needs the words in the typed order", () => {
    expect(matched("cat the", "the cat")).toEqual([]);
  });

  it("treats regex characters as plain text", () => {
    expect(matched("a.b( and axb(", "a.b(")).toEqual(["a.b("]);
  });

  it("finds a hyphenated word, whole or by its start", () => {
    expect(matched("It was a well-known fact.", "well-known")).toEqual(["well-known"]);
    expect(matched("It was a well-known fact.", "well-kn")).toEqual(["well-known"]);
  });

  it("treats every ASCII punctuation mark as plain text", () => {
    for (const mark of "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~") {
      expect(matched(`x a${mark}b y`, `a${mark}b`), mark).toEqual([`a${mark}b`]);
    }
  });

  it("finds a straight, curly or opening-quote apostrophe by any of the three", () => {
    expect(matched("O’Donnell, O'Neill and O‘Hara.", "o'")).toEqual(["O’Donnell", "O'Neill", "O‘Hara"]);
    expect(matched("don't stop", "don’t")).toEqual(["don't"]);
  });

  it("finds a straight or curly double quote by any of the three", () => {
    expect(matched("“No,” he said. \"No.\"", '"no')).toEqual(["“No", '"No']);
    expect(matched("He said “no”.", "no”")).toEqual(["no”"]);
  });

  it("finds an ellipsis typed as three full stops or one character, with or without the spaces around it", () => {
    expect(matched("She waited … then left.", "waited...")).toEqual(["waited …"]);
    expect(matched("She waited … then left.", "waited...then")).toEqual(["waited … then"]);
    expect(matched("She waited ... then left.", "waited … then")).toEqual(["waited ... then"]);
    expect(matched("She waited…\nthen left.", "...then")).toEqual(["…\nthen"]);
    expect(matched("So … and so", "...")).toEqual(["…"]);
    for (const text of ["waited…then", "waited...then", "waited… then", "waited …then", "waited … then"]) {
      for (const typed of ["waited ... then", "waited... then", "waited ...then", "waited…then", "wait ... then"]) {
        expect(matched(text, typed), `${typed} in ${text}`).toEqual([text]);
      }
      expect(matched(text, "waited ..."), `waited ... in ${text}`).toHaveLength(1);
    }
  });

  it("finds words beginning with punctuation inside a longer word", () => {
    expect(matched("John’s well-known hat", "'s")).toEqual(["’s"]);
    expect(matched("John’s well-known hat", "-known")).toEqual(["-known"]);
  });

  it("finds nothing for blank words", () => {
    expect(wordRanges("anything", "   ")).toEqual([]);
  });
});

const ok: MutationResponse = { status: { code: "ok", message: "ok" } };

const ROWS: ChapterListRow[] = [
  { id: "a", title: "One", act: "I", index: 0, category: "Chapter" },
  { id: "b", title: "Two", act: "I", index: 1, category: "Chapter" },
  { id: "c", title: "Three", act: "II", index: 2, category: "Chapter" },
  { id: "k", title: "Tobi", act: "", index: 3, category: "Character" },
];

function fakeApi(matchWords: LeftPanelApi["matchWords"]): LeftPanelApi {
  return {
    listChapters: vi.fn(async () => ROWS),
    createChapter: vi.fn(async () => ok),
    updateChapter: vi.fn(async () => ok),
    deleteChapter: vi.fn(async () => ok),
    reorderChapter: vi.fn(async () => ok),
    renumberChapters: vi.fn(async () => ({ status: { code: "ok", message: "ok" }, renames: [] })),
    setPov: vi.fn(async () => ({ applied: true, pov: null, warning: null })),
    matchCharacter: vi.fn(async () => null),
    matchWords,
  };
}

async function filter(method: string, text: string): Promise<void> {
  document.querySelector<HTMLSelectElement>('[data-testid="chapter-filter-method"]')!.value = method;
  document.querySelector<HTMLInputElement>('[data-testid="chapter-filter-name"]')!.value = text;
  document.querySelector<HTMLButtonElement>('[data-testid="chapter-filter-apply"]')!.click();
  await new Promise((resolve) => setTimeout(resolve, 0));
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function shownIds(): string[] {
  return Array.from(document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']")).map((row) => row.dataset.chapterId!);
}

describe("Word filter", () => {
  it("is offered in the filter pulldown", async () => {
    const panel = new LeftPanel({ api: fakeApi(vi.fn(async () => [])) });
    document.body.append(panel.element);
    const options = Array.from(document.querySelectorAll<HTMLOptionElement>('[data-testid="chapter-filter-method"] option'));
    expect(options.map((option) => [option.value, option.textContent])).toContainEqual(["word", "Word"]);
  });

  it("shows only the chapters the server finds the words in, and highlights the words", async () => {
    const matchWords = vi.fn(async () => ["a", "c"]);
    const onWordFilter = vi.fn();
    const panel = new LeftPanel({ api: fakeApi(matchWords), onWordFilter });
    document.body.append(panel.element);
    await panel.load("d1");

    await filter("word", "the  cat");

    expect(matchWords).toHaveBeenCalledWith("d1", "the  cat");
    expect(shownIds()).toEqual(["a", "c"]);
    expect(onWordFilter).toHaveBeenLastCalledWith("the  cat");
  });

  it("clears the filter and the highlight for blank words", async () => {
    const matchWords = vi.fn(async () => ["a"]);
    const onWordFilter = vi.fn();
    const panel = new LeftPanel({ api: fakeApi(matchWords), onWordFilter });
    document.body.append(panel.element);
    await panel.load("d1");
    await filter("word", "cat");

    await filter("word", "   ");

    expect(shownIds()).toEqual(["a", "b", "c", "k"]);
    expect(onWordFilter).toHaveBeenLastCalledWith(null);
  });

  it("is cancelled by X, which blanks the bar, lists every chapter and drops the highlights", async () => {
    const callbacks = { onWordFilter: vi.fn(), onMentionsFilter: vi.fn(), onSpokenFilter: vi.fn() };
    const panel = new LeftPanel({ api: fakeApi(vi.fn(async () => ["a"])), ...callbacks });
    document.body.append(panel.element);
    await panel.load("d1");
    await filter("word", "cat");

    document.querySelector<HTMLButtonElement>('[data-testid="chapter-filter-clear"]')!.click();

    expect(shownIds()).toEqual(["a", "b", "c", "k"]);
    expect(document.querySelector<HTMLInputElement>('[data-testid="chapter-filter-name"]')!.value).toBe("");
    expect(document.querySelector<HTMLSelectElement>('[data-testid="chapter-filter-method"]')!.value).toBe("");
    for (const callback of Object.values(callbacks)) {
      expect(callback).toHaveBeenLastCalledWith(null);
    }
  });

  it.each(["word", "pov"])("stays cancelled when the server answers a %s filter after X was pressed", async (method) => {
    let answer: () => void = () => {};
    const answered = new Promise<void>((resolve) => {
      answer = resolve;
    });
    const api = fakeApi(vi.fn(async () => answered.then(() => ["a"])));
    api.matchCharacter = vi.fn(async () => answered.then(() => ({ id: "k", title: "Tobi" })));
    const panel = new LeftPanel({ api });
    document.body.append(panel.element);
    await panel.load("d1");
    await filter(method, "cat");

    document.querySelector<HTMLButtonElement>('[data-testid="chapter-filter-clear"]')!.click();
    answer();
    await new Promise((resolve) => setTimeout(resolve, 0));

    expect(shownIds()).toEqual(["a", "b", "c", "k"]);
    expect(document.querySelector<HTMLInputElement>('[data-testid="chapter-filter-name"]')!.value).toBe("");
  });

  it("drops the word highlight when another filter is chosen", async () => {
    const onWordFilter = vi.fn();
    const api = fakeApi(vi.fn(async () => ["a"]));
    api.matchCharacter = vi.fn(async () => ({ id: "k", title: "Tobi" }));
    const panel = new LeftPanel({ api, onWordFilter });
    document.body.append(panel.element);
    await panel.load("d1");
    await filter("word", "cat");

    await filter("pov", "tobi");

    expect(onWordFilter).toHaveBeenLastCalledWith(null);
  });
});

describe("WysiwygView.highlightFilteredWords", () => {
  function marked(view: WysiwygView): string[] {
    return Array.from(view.element.querySelectorAll(".filtered-words")).map((node) => node.textContent ?? "");
  }

  it("marks just the matching words, keeping them across loads and following edits", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.highlightFilteredWords("the cat");

    view.setContent("Then catalogues came. Bathe cat, the  CAT.");
    expect(marked(view)).toEqual(["Then catalogues", "the  CAT"]);

    view.view.dispatch(view.view.state.tr.insertText("the cats ", 1));
    expect(marked(view)).toEqual(["the cats", "Then catalogues", "the  CAT"]);

    view.highlightFilteredWords(null);
    expect(marked(view)).toEqual([]);
  });

  it("marks a hyphenated word", () => {
    const view = new WysiwygView();
    document.body.append(view.element);
    view.setContent("It was a well-known fact.");

    view.highlightFilteredWords("well-known");

    expect(marked(view)).toEqual(["well-known"]);
  });
});
