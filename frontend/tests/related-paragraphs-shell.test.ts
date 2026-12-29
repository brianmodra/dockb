import { afterEach, describe, expect, it, vi } from "vitest";
import { mountShell } from "../src/renderer/main";
import { EditPanel } from "../src/renderer/layout/editPanel";

const CHAPTERS: Record<string, string> = {
  c1: '<span data-par-id="p1">\nShe left him.\n</span>\n',
  c2: '<span data-par-id="q1">\nRain fell.\n</span>\n\n<span data-par-id="q2">\nHe had lost her.\n</span>\n',
};

afterEach(() => {
  document.body.replaceChildren();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

async function shellWithRelated(indexed = true) {
  const opened: EditPanel[] = [];
  const open = EditPanel.prototype.open;
  vi.spyOn(EditPanel.prototype, "open").mockImplementation(function (this: EditPanel, chapterId: string) {
    opened.push(this);
    return open.call(this, chapterId);
  });
  const api = {
    getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
    getMe: vi.fn(async () => ({
      user: { id: "u-1", username: "abby", email: "a@b.c", display_name: "Abby", avatar_url: "" },
      password_change_required: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
    })),
    getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
    putAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
    listDocuments: vi.fn(async () => []),
    listChapters: vi.fn(async () => [
      { id: "c1", title: "Debate 17", act: "", index: 0 },
      { id: "c2", title: "Debate 16", act: "", index: 1 },
    ]),
    getDocument: vi.fn(async () => ({ attrs: { id: "d1", title: "", author: "" } })),
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
    getNarrativePerspectives: vi.fn(async () => ({ perspectives: [] })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    getChapterDocument: vi.fn(async (chapterId: string) => ({ content: CHAPTERS[chapterId], summary: null })),
    saveChapterDocument: vi.fn(async (_chapterId: string, content: string) => ({ content, summary: null, warnings: [] })),
    getRelatedParagraphs: vi.fn(async (_documentId: string, chapterId: string, paragraphId: string) => ({
      indexed,
      passage_paragraph_ids: [paragraphId],
      related:
        chapterId === "c1" ? [{ chapter_id: "c2", chapter_title: "Debate 16", paragraph_id: "q2", quote: "He had lost her." }] : [],
    })),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await vi.waitFor(() => expect(document.querySelector("[data-testid='chapter-row']")).not.toBeNull());
  document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
  await vi.waitFor(() => expect(api.getRelatedParagraphs).toHaveBeenCalledWith("d1", "c1", "p1"));
  return { api, editPanel: opened[0] };
}

const row = () => document.querySelector<HTMLElement>("[data-testid='related-paragraph']");
const back = () => document.querySelector<HTMLElement>("[data-testid='related-back']");
const selectedChapter = () => document.querySelector<HTMLElement>("[data-testid='chapter-row'].is-selected")?.dataset.chapterId;

describe("related paragraphs in the shell", () => {
  it("opens a clicked paragraph in the editor and leads back", async () => {
    const { api, editPanel } = await shellWithRelated();
    await vi.waitFor(() => expect(row()).not.toBeNull());
    row()!.click();

    await vi.waitFor(() => expect(back()?.textContent).toBe("Back to Debate 17"));
    expect(editPanel.currentChapter()).toBe("c2");
    expect(editPanel.proofreadingParagraph()?.paragraphId).toBe("q2");
    expect(selectedChapter()).toBe("c2");
    expect(api.saveChapterDocument).not.toHaveBeenCalled();

    back()!.click();
    await vi.waitFor(() => expect(editPanel.currentChapter()).toBe("c1"));
    await vi.waitFor(() => expect(back()).toBeNull());
    expect(selectedChapter()).toBe("c1");
  });

  it("saves unsaved text before leaving, and stays when the save fails", async () => {
    const { api, editPanel } = await shellWithRelated();
    await vi.waitFor(() => expect(row()).not.toBeNull());
    vi.spyOn(console, "error").mockImplementation(() => {});
    editPanel.appendParagraphs("More words.");
    api.saveChapterDocument.mockRejectedValueOnce(new Error("down"));
    row()!.click();
    await vi.waitFor(() => expect(api.saveChapterDocument).toHaveBeenCalledTimes(1));
    await vi.waitFor(() => expect(selectedChapter()).toBe("c1"));
    expect(editPanel.currentChapter()).toBe("c1");
    expect(editPanel.content()).toContain("More words.");
    expect(back()).toBeNull();

    await vi.waitFor(() => expect(row()).not.toBeNull());
    row()!.click();
    await vi.waitFor(() => expect(editPanel.currentChapter()).toBe("c2"));
    expect(api.saveChapterDocument).toHaveBeenLastCalledWith("c1", expect.stringContaining("More words."));
  });

  it("leads back to where the caret was when it was in a paragraph without an id", async () => {
    const { editPanel } = await shellWithRelated();
    await vi.waitFor(() => expect(row()).not.toBeNull());
    const goToParagraph = vi.spyOn(editPanel, "goToParagraph");
    vi.spyOn(editPanel, "proofreadingParagraph").mockReturnValueOnce(null);
    row()!.click();
    await vi.waitFor(() => expect(back()).not.toBeNull());
    back()!.click();
    await vi.waitFor(() => expect(editPanel.currentChapter()).toBe("c1"));
    await vi.waitFor(() => expect(back()).toBeNull());

    expect(goToParagraph.mock.calls).toEqual([["q2"]]);
  });

  it("forgets the way back when a chapter is opened from the list", async () => {
    await shellWithRelated();
    await vi.waitFor(() => expect(row()).not.toBeNull());
    row()!.click();
    await vi.waitFor(() => expect(back()).not.toBeNull());
    document.querySelector<HTMLElement>("[data-testid='chapter-row'][data-chapter-id='c1']")!.click();

    await vi.waitFor(() => expect(back()).toBeNull());
  });

  it("leaves the right panel as it was for a book without an index", async () => {
    await shellWithRelated(false);
    await new Promise((resolve) => setTimeout(resolve, 50));

    expect(document.querySelector<HTMLElement>("[data-testid='related-paragraphs']")!.hidden).toBe(true);
  });
});
