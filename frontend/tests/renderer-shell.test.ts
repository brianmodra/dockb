import { EditorView } from "@codemirror/view";
import { afterEach, describe, expect, it, vi } from "vitest";
import { mountShell } from "../src/renderer/main";
import { ApiClient } from "../src/renderer/api/client";
import { EditPanel } from "../src/renderer/layout/editPanel";
import { ApiError } from "../src/renderer/api/http";
import { unsavedChangesObjects } from "../src/renderer/layout/responseArea";

afterEach(() => {
  document.body.replaceChildren();
  window.localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function localModeApi(
  overrides: Record<string, unknown> = {},
): { api: Record<string, unknown>; bridge: Record<string, unknown> } {
  const api = {
    getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
    getMe: vi.fn(async () => ({
      user: { id: "u-1", username: "brian", email: "a@b.c", display_name: "Brian", avatar_url: "" },
      password_change_required: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
    })),
    getAppState: vi.fn(async () => ({ last_document_id: null, panel_widths: null, edit_mode: null })),
    putAppState: vi.fn(async () => ({ last_document_id: null, panel_widths: null, edit_mode: null })),
    listDocuments: vi.fn(async () => []),
    listChapters: vi.fn(async () => []),
    getDocument: vi.fn(async () => ({ attrs: { id: "d1", title: "", author: "" } })),
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
    getNarrativePerspectives: vi.fn(async () => ({ perspectives: [] })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    ...overrides,
  };
  return { api, bridge: { openExternal: vi.fn(async () => undefined) } };
}

describe("renderer shell", () => {
  it("loads and renders a chapter's text when its row is clicked", async () => {
    const getChapterDocument = vi.fn(async () => ({
      content: "# Opening 1\n\nSome text.",
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getChapterDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    (document.querySelector<HTMLElement>("[data-testid='chapter-row']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    expect(getChapterDocument).toHaveBeenCalledWith("c1");
  });

  it("reopens the chapter that was open when the page is loaded again", async () => {
    const getChapterDocument = vi.fn(async () => ({ content: "# Opening 1\n\nSome text.", summary: null }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [
        { id: "c1", title: "Opening 1", act: "", index: 0 },
        { id: "c2", title: "Second 2", act: "", index: 1 },
      ]),
      getChapterDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    (document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']")[1]).click();
    await new Promise((r) => setTimeout(r, 0));
    getChapterDocument.mockClear();

    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    expect(getChapterDocument).toHaveBeenCalledWith("c2");
    const selected = document.querySelector<HTMLElement>("[data-testid='chapter-row'].is-selected");
    expect(selected?.dataset.chapterId).toBe("c2");
  });

  it("opens no chapter on loading when the last one open is no longer in the document", async () => {
    window.localStorage.setItem("dockb.lastChapters.brian", JSON.stringify({ d1: "gone" }));
    const getChapterDocument = vi.fn(async () => ({ content: "# Opening 1", summary: null }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getChapterDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    expect(getChapterDocument).not.toHaveBeenCalled();
    expect(document.querySelector("[data-testid='chapter-row'].is-selected")).toBeNull();
  });

  it("offers the prompt commands as the writer types one in the chat box", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.focus();
    chat.value = "/an";
    chat.setSelectionRange(3, 3);
    chat.dispatchEvent(new Event("input", { bubbles: true }));

    const names = Array.from(document.querySelectorAll("[data-testid='command-completion']")).map((n) => n.textContent);
    expect(names).toEqual(["/analyse-chapter-mentions", "/analyse-chapter-pov", "/analyse-pov", "/analyse-voice"]);
  });

  it("mounts an empty shell window with a menubar placeholder", () => {
    mountShell(document.body);
    const shell = document.querySelector("[data-testid='app-shell']");
    expect(shell).not.toBeNull();
    expect(shell?.querySelector("[data-testid='menubar']")).not.toBeNull();
  });

  it("is idempotent — mounting again replaces, not duplicates", () => {
    mountShell(document.body);
    mountShell(document.body);
    expect(document.querySelectorAll("[data-testid='app-shell']")).toHaveLength(1);
  });

  it("shows the signed-in username in the menubar after boot", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    const label = document.querySelector<HTMLElement>("[data-testid='user-label']");
    expect(label).not.toBeNull();
    expect(label?.textContent).toBe("brian");
  });

  it("offers the backend's proofreading languages in the settings dialog", async () => {
    const getProofreadingLanguages = vi.fn(async () => ({
      languages: [{ code: "xx", label: "Testish" }],
      default: "xx",
    }));
    const { api, bridge } = localModeApi({ getProofreadingLanguages });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>('[data-testid="menu-Settings"]')?.click();
    document
      .querySelector('[data-testid="menu-item-language"]')
      ?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await tick();

    expect(getProofreadingLanguages).toHaveBeenCalledTimes(2);
    const items = Array.from(
      document.querySelectorAll<HTMLElement>('[data-testid="language-settings-item"]'),
    ).map((item) => item.textContent);
    expect(items).toEqual(["Testish"]);
  });

  it("falls back to the built-in language list when the backend list fails", async () => {
    const getProofreadingLanguages = vi.fn(async () => {
      throw new ApiError(503, "proofreading_unavailable");
    });
    const { api, bridge } = localModeApi({ getProofreadingLanguages });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>('[data-testid="menu-Settings"]')?.click();
    document
      .querySelector('[data-testid="menu-item-language"]')
      ?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await tick();

    const items = Array.from(
      document.querySelectorAll<HTMLElement>('[data-testid="language-settings-item"]'),
    ).map((item) => item.textContent);
    expect(items).toContain("English (US)");
  });

  it("saves the chosen language and applies it to the editor", async () => {
    const saved: string[] = [];
    const getProofreadingLanguages = vi.fn(async () => ({
      languages: [
        { code: "en-US", label: "English (US)" },
        { code: "fr", label: "Français" },
      ],
      default: "en-US",
    }));
    const setProofreadingLanguage = vi.fn(async (language: string) => {
      saved.push(language);
      return { languages: [], default: language };
    });
    const { api, bridge } = localModeApi({ getProofreadingLanguages, setProofreadingLanguage });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    openLanguageDialog();
    await tick();
    document
      .querySelector<HTMLElement>('[data-testid="language-settings-item"][data-lang="fr"]')!
      .click();
    document.querySelector<HTMLButtonElement>('[data-testid="language-settings-apply"]')!.click();
    await tick();

    expect(saved).toEqual(["fr"]);

    openLanguageDialog();
    await tick();
    const current = document.querySelector<HTMLElement>(
      '[data-testid="language-settings-item"][aria-current="true"]',
    );
    expect(current?.dataset.lang).toBe("fr");
  });

  it("keeps the chosen language when saving it fails", async () => {
    const getProofreadingLanguages = vi.fn(async () => ({
      languages: [
        { code: "en-US", label: "English (US)" },
        { code: "fr", label: "Français" },
      ],
      default: "en-US",
    }));
    const setProofreadingLanguage = vi.fn(async () => {
      throw new ApiError(503, "proofreading_unavailable");
    });
    const { api, bridge } = localModeApi({ getProofreadingLanguages, setProofreadingLanguage });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    openLanguageDialog();
    await tick();
    document
      .querySelector<HTMLElement>('[data-testid="language-settings-item"][data-lang="fr"]')!
      .click();
    document.querySelector<HTMLButtonElement>('[data-testid="language-settings-apply"]')!.click();
    await tick();

    expect(setProofreadingLanguage).toHaveBeenCalledWith("fr");
    openLanguageDialog();
    await tick();
    const current = document.querySelector<HTMLElement>(
      '[data-testid="language-settings-item"][aria-current="true"]',
    );
    expect(current?.dataset.lang).toBe("fr");
  });

  it("sends the chat prompt through the client, logs the prompt into the panel, and shows the reply", async () => {
    const sendPrompt = vi.fn(async () => ({ reply: "an answer" }));
    const { api, bridge } = localModeApi({ sendPrompt });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "where should I start?";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    const panel = document.querySelector<HTMLElement>("[data-testid='panel-message']")!;
    expect(panel.textContent).toContain("where should I start?");
    expect(panel.textContent).not.toContain("You asked:");
    expect(sendPrompt).toHaveBeenCalledWith("where should I start?", null);
    await new Promise((r) => setTimeout(r, 0));
    expect(panel.textContent).toContain("an answer");
    expect(panel.textContent).not.toContain("AI said:");
  });

  it("sends the open document's id with the chat prompt", async () => {
    const sendPrompt = vi.fn(async () => ({ reply: "an answer" }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      sendPrompt,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "where should I start?";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));
    expect(sendPrompt).toHaveBeenCalledWith("where should I start?", "d1");
  });

  it("shows the spinner while the model is replying, then the reply in the response area", async () => {
    let settle: (reply: string) => void = () => undefined;
    const sendPrompt = vi.fn(
      () =>
        new Promise<{ reply: string }>((resolve) => {
          settle = (reply) => resolve({ reply });
        }),
    );
    const { api, bridge } = localModeApi({ sendPrompt });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "find sentences about rain";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    const area = document.querySelector<HTMLElement>("[data-testid='panel-response']")!;
    expect(area.querySelector("[data-testid='response-spinner']")).not.toBeNull();
    expect(chat.hidden).toBe(true);

    settle(
      JSON.stringify({
        response: [
          { text: "Two paragraphs match." },
          { button: { label: "Highlight sentence", function: "highlight", args: { chapter_id: "c1" } } },
        ],
      }),
    );
    await new Promise((r) => setTimeout(r, 0));

    expect(area.textContent).toContain("Two paragraphs match.");
    const found = Array.from(area.querySelectorAll<HTMLButtonElement>("button")).find(
      (el) => el.textContent === "Highlight sentence",
    );
    expect(found).not.toBeNull();
    expect(found?.disabled).toBe(false);
    expect(chat.hidden).toBe(false);
  });

  it("pushes a reply that is not response syntax into the log as plain text", async () => {
    const { api, bridge } = localModeApi({ sendPrompt: vi.fn(async () => ({ reply: "plain prose answer" })) });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "who wrote this?";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    const panel = document.querySelector<HTMLElement>("[data-testid='panel-message']")!;
    const area = document.querySelector<HTMLElement>("[data-testid='panel-response']")!;
    expect(panel.textContent).toContain("plain prose answer");
    expect(panel.querySelectorAll(".response-line")).toHaveLength(0);
    expect(chat.hidden).toBe(false);
    expect(area.hidden).toBe(true);
    expect(area.querySelector("[data-testid='response-spinner']")).toBeNull();
  });

  it("runs the reply's highlight button straight from the sentence positions it carries", async () => {
    const getChapter = vi.fn(async () => {
      throw new Error("the editor must not re-read the chapter for its positions");
    });
    const getChapterDocument = vi.fn(async () => ({
      content: '<span data-par-id="p1">\nRain fell on the plain.\nKarakas closed the door.\n</span>',
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getChapter,
      getChapterDocument,
      sendPrompt: vi.fn(
        async () =>
          ({
            reply: JSON.stringify({
              response: [
                { button: { label: "Highlight sentence", function: "highlight", args: {
                  chapter_id: "c1",
                  paragraph_id: "p1",
                  sentence_indices: [1],
                } } },
              ],
            }),
          }) as never,
      ),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "highlight one";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    const button = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']"),
    ).find((el) => el.textContent === "Highlight sentence")!;
    button.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(getChapter).not.toHaveBeenCalled();
    expect(getChapterDocument).toHaveBeenCalledWith("c1");
    expect(
      document.querySelector<HTMLElement>("[data-testid='wysiwyg-view']")?.textContent,
    ).toContain("Karakas closed the door.");
  });

  it("runs a highlight button without sentence positions by selecting the whole paragraph", async () => {
    const getChapterDocument = vi.fn(async () => ({
      content: '<span data-par-id="p1">\nRain fell on the plain.\n</span>',
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getChapterDocument,
      sendPrompt: vi.fn(
        async () =>
          ({
            reply: JSON.stringify({
              response: [
                { button: { label: "Highlight paragraph", function: "highlight", args: {
                  chapter_id: "c1",
                  paragraph_id: "p1",
                } } },
              ],
            }),
          }) as never,
      ),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "highlight one";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    const button = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']"),
    ).find((el) => el.textContent === "Highlight paragraph")!;
    button.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(getChapterDocument).toHaveBeenCalledWith("c1");
    expect(
      document.querySelector<HTMLElement>("[data-testid='wysiwyg-view']")?.textContent,
    ).toContain("Rain fell on the plain.");
  });

  it("shows the formatting menu with quote-paragraph buttons on right-clicking a whole selected paragraph, applies a quote, and clears the strip", async () => {
    const getChapterDocument = vi.fn(async () => ({
      content: '<span data-par-id="p1">\nRain fell on the plain.\nKarakas closed the door.\n</span>',
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getChapterDocument,
      sendPrompt: vi.fn(
        async () =>
          ({
            reply: JSON.stringify({
              response: [
                {
                  button: {
                    label: "Highlight paragraph",
                    function: "highlight",
                    args: { chapter_id: "c1", paragraph_id: "p1" },
                  },
                },
              ],
            }),
          }) as never,
      ),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "highlight one";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    const highlightButton = Array.from(
      document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']"),
    ).find((el) => el.textContent === "Highlight paragraph")!;
    highlightButton.click();
    await new Promise((r) => setTimeout(r, 0));

    const paragraph = document.querySelector<HTMLElement>("[data-testid='wysiwyg-view'] p")!;
    paragraph.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

    expect(popupLabels()).toEqual([
      ["Italic (^I)", "Bold (^B)", "Underline (^U)", "Monospace", "Normal font"],
      ["Large", "Small", "Normal size"],
      ["Quote paragraph (as being read)", "Quote paragraph (as being written)"],
      ["Clear formatting"],
    ]);

    popupButton("Quote paragraph (as being read)").click();

    expect(
      document.querySelector(
        "[data-testid='wysiwyg-view'] p.quoted[data-layout-kind='quoted'][data-layout-variant='reading']",
      ),
    ).not.toBeNull();
    expect(popupShown()).toBe(false);

    document
      .querySelector<HTMLElement>("[data-testid='wysiwyg-view'] p")!
      .dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    expect(popupLabels()[2]).toEqual(["Quote paragraph (as being written)"]);
  });

  it("closes the formatting popup on a switch to the raw editor", async () => {
    const getChapterDocument = vi.fn(async () => ({
      content: '<span data-par-id="p1">\nRain fell on the plain.\n</span>',
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getChapterDocument,
      sendPrompt: vi.fn(
        async () =>
          ({
            reply: JSON.stringify({
              response: [
                {
                  button: {
                    label: "Highlight paragraph",
                    function: "highlight",
                    args: { chapter_id: "c1", paragraph_id: "p1" },
                  },
                },
              ],
            }),
          }) as never,
      ),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    await enableRawMarkdown();

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "highlight one";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']"))
      .find((el) => el.textContent === "Highlight paragraph")!
      .click();
    await new Promise((r) => setTimeout(r, 0));

    const paragraph = document.querySelector<HTMLElement>("[data-testid='wysiwyg-view'] p")!;
    paragraph.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));

    expect(popupShown()).toBe(true);

    document.querySelector<HTMLButtonElement>("[data-testid='chapter-tab-raw']")!.click();

    expect(popupShown()).toBe(false);
  });

  it("closes the formatting popup when the highlight changes or another chapter loads, while keeping an AI reply open", async () => {
    const getChapterDocument = vi.fn(async (chapterId: string) => ({
      content:
        chapterId === "c1"
          ? '<span data-par-id="p1">\nRain fell on the plain.\nKarakas closed the door.\n</span>'
          : '<span data-par-id="p2">\nAnother chapter.\n</span>',
      summary: null,
    }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [
        { id: "c1", title: "Chapter 1", act: "", index: 0 },
        { id: "c2", title: "Chapter 2", act: "", index: 1 },
      ]),
      getChapterDocument,
      sendPrompt: vi.fn(
        async () =>
          ({
            reply: JSON.stringify({
              response: [
                {
                  button: {
                    label: "Highlight first",
                    function: "highlight",
                    args: { chapter_id: "c1", paragraph_id: "p1", sentence_indices: [0] },
                  },
                },
                {
                  button: {
                    label: "Highlight second",
                    function: "highlight",
                    args: { chapter_id: "c1", paragraph_id: "p1", sentence_indices: [1] },
                  },
                },
              ],
            }),
          }) as never,
      ),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "highlight both";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));

    const area = document.querySelector<HTMLElement>("[data-testid='panel-response']")!;
    const firstHighlight = () =>
      Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']")).find(
        (el) => el.textContent === "Highlight first",
      )!;
    const secondHighlight = () =>
      Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='response-button']")).find(
        (el) => el.textContent === "Highlight second",
      )!;

    // Clicking an AI highlight button loads c1 and selects a sentence without closing the AI reply.
    firstHighlight().click();
    await new Promise((r) => setTimeout(r, 0));
    expect(area.hidden).toBe(false);
    secondHighlight().click();
    await new Promise((r) => setTimeout(r, 0));
    expect(area.hidden).toBe(false);

    // Right-clicking the highlighted text opens the popup and leaves the AI reply in the strip.
    const paragraph = () => document.querySelector<HTMLElement>("[data-testid='wysiwyg-view'] p")!;
    paragraph().dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    expect(popupShown()).toBe(true);
    expect(area.hidden).toBe(false);

    // Changing the highlight in the editor closes the popup:
    // focus the editor again first, as a real click back into it would.
    const pm = document.querySelector<HTMLElement>("[data-testid='wysiwyg-view'] .ProseMirror")!;
    pm.focus();
    const range = document.createRange();
    range.setStart(pm.querySelector("p")!.firstChild!, 0);
    range.setEnd(pm.querySelector("p")!.firstChild!, 4);
    const sel = window.getSelection()!;
    sel.removeAllRanges();
    sel.addRange(range);
    document.dispatchEvent(new Event("selectionchange"));
    expect(popupShown()).toBe(false);

    // Right-click the new selection to reopen the popup, then load another chapter from the left panel.
    paragraph().dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
    expect(popupShown()).toBe(true);

    const chapterRows = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']"));
    chapterRows.find((row) => row.textContent?.includes("Chapter 2"))!.click();
    await new Promise((r) => setTimeout(r, 0));
    expect(popupShown()).toBe(false);
    expect(area.hidden).toBe(false);
  });

  it("routes a chat failure into the message panel", async () => {
    const sendPrompt = vi.fn(async () => {
      throw new ApiError(503, "ai_key_missing: OPENAI_API_KEY is not set");
    });
    const { api, bridge } = localModeApi({ sendPrompt });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    const chat = document.querySelector<HTMLTextAreaElement>("[data-testid='chat-line']")!;
    chat.value = "hello";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await new Promise((r) => setTimeout(r, 0));
    const panel = document.querySelector<HTMLElement>("[data-testid='panel-message']")!;
    expect(panel.textContent).toContain("AI chat: ai_key_missing");
  });

  it("does not render the username when the profile is missing", async () => {
    const { api, bridge } = localModeApi({
      getMe: vi.fn(async () => {
        throw new ApiError(401, "not_authenticated");
      }),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    const label = document.querySelector<HTMLElement>("[data-testid='user-label']");
    expect(label).not.toBeNull();
    expect(label?.closest(".menu")?.hasAttribute("hidden")).toBe(true);
  });

  it("does not open the sign-in gate when login is not required", async () => {
    const { api, bridge } = localModeApi({
      getMe: vi.fn(async () => {
        throw new ApiError(401, "not_authenticated");
      }),
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
    expect(api.listChapters).toHaveBeenCalledWith("d1");
  });

  it("File → Open lists documents and opens the selected one", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listDocuments: vi.fn(async () => [
        { attrs: { id: "d1", title: "Faith", author: "A" }, chapter_summaries: [] },
        { attrs: { id: "d2", title: "Sight", author: "B" }, chapter_summaries: [] },
      ]),
      putAppState: vi.fn(async () => ({ last_document_id: "d2", panel_widths: null, edit_mode: null })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    (document.querySelector<HTMLElement>("[data-testid='menu-File']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-open']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    const items = document.querySelectorAll("[data-testid='document-picker-item']");
    expect(items).toHaveLength(2);
    const open = document.querySelector<HTMLButtonElement>("[data-testid='document-picker-open']")!;
    expect(open.disabled).toBe(true);

    (items[1] as HTMLElement).click();
    await new Promise((r) => setTimeout(r, 0));
    expect(open.disabled).toBe(false);
    open.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(api.listChapters).toHaveBeenCalledWith("d2");
    expect(api.putAppState).toHaveBeenCalledWith({ last_document_id: "d2" });
  });

  it("File → Delete → Document deletes after confirmation and clears an open document", async () => {
    const deleteDocument = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      listDocuments: vi.fn(async () => [
        { attrs: { id: "d1", title: "Faith", author: "A" }, chapter_summaries: [] },
      ]),
      deleteDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(1);

    (document.querySelector<HTMLElement>("[data-testid='menu-File']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-delete']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-delete-document']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    const items = document.querySelectorAll("[data-testid='document-picker-item']");
    expect(items).toHaveLength(1);
    (items[0] as HTMLElement).click();
    const del = document.querySelector<HTMLButtonElement>("[data-testid='document-picker-delete']")!;
    expect(del.disabled).toBe(false);
    del.click();
    await new Promise((r) => setTimeout(r, 0));

    const buttons = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"));
    expect(buttons.map((b) => b.textContent?.trim())).toEqual(["Cancel", "Delete"]);
    (buttons[1] as HTMLElement).click();
    await new Promise((r) => setTimeout(r, 0));

    expect(deleteDocument).toHaveBeenCalledWith("d1");
    expect(api.putAppState).toHaveBeenLastCalledWith({ last_document_id: null });
    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(0);
  });

  it("File → Delete → Document does not delete when the confirm is cancelled", async () => {
    const deleteDocument = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      listDocuments: vi.fn(async () => [
        { attrs: { id: "d1", title: "Faith", author: "A" }, chapter_summaries: [] },
      ]),
      deleteDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    (document.querySelector<HTMLElement>("[data-testid='menu-File']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-delete']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-delete-document']")!).click();
    await new Promise((r) => setTimeout(r, 0));
    (document.querySelector<HTMLElement>("[data-testid='document-picker-item']")!).click();
    (document.querySelector<HTMLButtonElement>("[data-testid='document-picker-delete']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    const buttons = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"));
    (buttons[0] as HTMLElement).click();
    await new Promise((r) => setTimeout(r, 0));

    expect(deleteDocument).not.toHaveBeenCalled();
    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(1);
  });

  it("Settings → Document edits the open document through the same modal", async () => {
    const getDocument = vi.fn(async () => ({
      attrs: { id: "d1", title: "Faith", author: "Paul", narrative_perspective: "" },
      chapter_summaries: [],
    }));
    const getDocumentAttrs = vi.fn(async () => ({
      id: "d1",
      title: "Faith",
      author: "Paul",
      narrative_perspective: "first_person",
      nightly_attribution: true,
      nightly_pov_analysis: false,
      nightly_passage_index: false,
      nightly_voice_analysis: false,
      pov_suggestions: true,
      dialogue_quotes: "double",
    }));
    const getNarrativePerspectives = vi.fn(async () => ({
      perspectives: [
        { code: "first_person", label: "First Person" },
        { code: "epistolary", label: "Epistolary" },
      ],
    }));
    const updateDocument = vi.fn(async () => ({ status: { code: "ok", message: "ok" } }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getDocument,
      getDocumentAttrs,
      getNarrativePerspectives,
      updateDocument,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    (document.querySelector<HTMLElement>("[data-testid='menu-Settings']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-document']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    const titleInput = document.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!;
    const authorInput = document.querySelector<HTMLInputElement>("[data-testid='modal-input-author']")!;
    const perspective = document.querySelector<HTMLSelectElement>(
      "[data-testid='modal-select-narrative-perspective']",
    )!;
    expect(getDocumentAttrs).toHaveBeenCalledWith("d1");
    expect(getDocument).not.toHaveBeenCalled();
    expect(getNarrativePerspectives).toHaveBeenCalledTimes(1);
    expect(titleInput.value).toBe("Faith");
    expect(authorInput.value).toBe("Paul");
    expect(perspective.value).toBe("first_person");
    expect(
      Array.from(
        perspective.querySelectorAll<HTMLOptionElement>(
          "[data-testid='modal-option-narrative-perspective']",
        ),
      ).map((option) => option.textContent),
    ).toEqual(["None", "First Person", "Epistolary"]);

    titleInput.value = "Hope";
    authorInput.value = "Anna";
    perspective.value = "epistolary";
    const buttons = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"));
    document.querySelector<HTMLSelectElement>("[data-testid='document-dialogue-quotes']")!.value = "single";
    (buttons[1] as HTMLElement).click();
    clickModalButton("Change");
    await new Promise((r) => setTimeout(r, 0));

    expect(updateDocument).toHaveBeenCalledWith("d1", {
      title: "Hope",
      author: "Anna",
      narrative_perspective: "epistolary",
      nightly_attribution: true,
      nightly_pov_analysis: false,
      nightly_passage_index: false,
      nightly_voice_analysis: false,
      pov_suggestions: true,
      dialogue_quotes: "single",
      header_name: "",
    });
  });

  it("Settings → Document asks the writer to open a document when none is open", async () => {
    const getDocumentAttrs = vi.fn(async () => ({
      id: "d1",
      title: "Faith",
      author: "Paul",
      narrative_perspective: "",
    }));
    const getNarrativePerspectives = vi.fn(async () => ({ perspectives: [] }));
    const { api, bridge } = localModeApi({ getDocumentAttrs, getNarrativePerspectives });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    (document.querySelector<HTMLElement>("[data-testid='menu-Settings']")!).click();
    (document.querySelector<HTMLElement>("[data-testid='menu-item-document']")!).click();
    await new Promise((r) => setTimeout(r, 0));

    expect(getDocumentAttrs).not.toHaveBeenCalled();
    expect(getNarrativePerspectives).not.toHaveBeenCalled();
    expect(document.querySelector<HTMLElement>("[data-testid='panel-message']")?.textContent).toContain(
      "Open a document first.",
    );
  });

  it("File → Word frequency… filters by a clicked phrase, and its menubar button brings the dialog back", async () => {
    const getWordFrequency = vi.fn(async () => ({ names: [], phrases: [[], [], [{ text: "shook his head", count: 52 }], [], []], close_repeats: [], characters: [] }));
    const matchWords = vi.fn(async () => ["c1"]);
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getWordFrequency,
      matchWords,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    const settle = (): Promise<void> => new Promise((r) => setTimeout(r, 10));
    const restore = document.querySelector<HTMLElement>("[data-testid='menubar-right'] [data-testid='word-frequency-restore']")!;
    await settle();
    expect(restore.hidden).toBe(true);

    document.querySelector<HTMLElement>("[data-testid='menu-item-word-frequency']")!.click();
    await settle();
    document.querySelectorAll<HTMLElement>(".modal-overlay [role='tab']")[4].click();
    document.querySelector<HTMLElement>("[data-testid='word-frequency-entry']")!.click();
    await settle();

    expect(matchWords).toHaveBeenCalledWith("d1", "shook his head");
    expect(document.querySelector("[data-testid='word-frequency-list']")).toBeNull();
    restore.click();
    expect(document.querySelector("[data-testid='word-frequency-entry']")?.textContent).toBe("shook his head52");
    expect(getWordFrequency).toHaveBeenCalledTimes(1);
  });

  it("offers a Save chapter button that saves the open chapter", async () => {
    const saveChapterDocument = vi.fn(async (_id: string, content: string) => ({ content, summary: null }));
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getChapterDocument: vi.fn(async () => ({ content: "# Opening 1\n\nSome text.", summary: null })),
      saveChapterDocument,
    });
    const layout = mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));

    document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
    await new Promise((r) => setTimeout(r, 0));

    layout.showResponse(unsavedChangesObjects(32));

    const area = document.querySelector<HTMLElement>("[data-testid='panel-response']")!;
    expect(area.textContent).toContain("The chapter has 32 unsaved changes");
    const save = Array.from(area.querySelectorAll<HTMLButtonElement>("button")).find(
      (el) => el.textContent === "Save chapter",
    )!;
    expect(save.disabled).toBe(false);
    save.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(saveChapterDocument).toHaveBeenCalledWith("c1", expect.stringContaining("Some text."));
  });

  it("logs the document's words after a save's own message", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [
        { id: "c1", title: "Opening 1", act: "", index: 0, word_count: 70 },
        { id: "c2", title: "Opening 2", act: "", index: 1, word_count: 1000 },
        { id: "k", title: "Jael", act: "", index: 2, category: "Character", word_count: 500 },
      ]),
      getChapterDocument: vi.fn(async () => ({ content: "Some text.", summary: null })),
      saveChapterDocument: vi.fn(async () => ({ content: "Some text.", summary: null })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
    await new Promise((r) => setTimeout(r, 0));

    document.querySelector<HTMLElement>("[aria-label='Save the chapter']")!.click();
    await new Promise((r) => setTimeout(r, 0));

    const lines = Array.from(document.querySelectorAll("[data-testid='message-log'] .message-line"));
    expect(lines.map((line) => line.textContent).slice(-2)).toEqual([
      "Saved.",
      "The document contains 1,002 words.",
    ]);
  });

  it("shows the saved chapter's POV in the chapter list", async () => {
    const content = "---\ntitle: Opening 1\npov: Karakas\n---\n\nSome text.";
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0, pov: "Jael" }]),
      getChapterDocument: vi.fn(async () => ({ content, summary: null })),
      saveChapterDocument: vi.fn(async () => ({ content, summary: null })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await new Promise((r) => setTimeout(r, 0));
    document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
    await new Promise((r) => setTimeout(r, 0));

    document.querySelector<HTMLElement>("[aria-label='Save the chapter']")!.click();
    await new Promise((r) => setTimeout(r, 0));

    expect(document.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Opening 1 (Karakas)");
  });
});

/** An editor with a live session, so boot skips straight past the gate. */
function signedInApi(overrides: Record<string, unknown> = {}): ReturnType<typeof localModeApi> {
  let signedIn = true;
  const session = {
    user: { id: "u-1", username: "brian", email: "a@b.c", display_name: "Brian", avatar_url: "" },
    password_change_required: false,
    twoFactorEnabled: true,
    twoFactorMethod: "totp",
  };
  return localModeApi({
    getAuthConfig: vi.fn(async () => ({ login_required: true, providers: [] })),
    getMe: vi.fn(async () => {
      if (!signedIn) {
        throw new ApiError(401, "not_authenticated");
      }
      return session;
    }),
    loginWithPassword: vi.fn(async () => {
      signedIn = true;
      return session;
    }),
    logout: vi.fn(async () => {
      signedIn = false;
    }),
    getAppState: vi.fn(async () => ({
      last_document_id: "d1",
      panel_widths: null,
      edit_mode: null,
    })),
    listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
    getChapterDocument: vi.fn(async () => ({
      content: "# Opening 1\n\nSome text.",
      summary: null,
    })),
    ...overrides,
  });
}

function tick(): Promise<void> {
  return new Promise((r) => setTimeout(r, 0));
}

function electronBridge(entries: Map<string, string> = new Map()): Record<string, unknown> & {
  cache: Map<string, string>;
} {
  return {
    cache: entries,
    isElectron: true,
    openExternal: vi.fn(async () => undefined),
    chooseCacheDirectory: vi.fn(async () => "/cache"),
    setCacheRoot: vi.fn(async () => undefined),
    cacheRead: vi.fn(async (path: string) => entries.get(path) ?? null),
    cacheWrite: vi.fn(async (path: string, content: string) => {
      entries.set(path, content);
    }),
    cacheDelete: vi.fn(async (path: string) => {
      entries.delete(path);
    }),
    cacheRename: vi.fn(async () => undefined),
    cacheMoveDirectory: vi.fn(async () => undefined),
    cacheList: vi.fn(async () => Array.from(entries.keys())),
  };
}

function clickModalButton(label: string): void {
  const button = Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")).find(
    (candidate) => candidate.textContent === label,
  )!;
  button.click();
}

function connectivityToggle(): HTMLElement {
  return document.querySelector<HTMLElement>("[data-testid='connectivity-toggle']")!;
}

function openLanguageDialog(): void {
  document.querySelector<HTMLElement>('[data-testid="menu-Settings"]')?.click();
  document
    .querySelector('[data-testid="menu-item-language"]')
    ?.dispatchEvent(new MouseEvent("click", { bubbles: true }));
}

function signInForm(): HTMLElement | null {
  return document.querySelector("[data-testid='sign-in-form']");
}

function userLabel(): HTMLElement | null {
  return document.querySelector("[data-testid='user-label']");
}

function chooseUserAction(label: string): void {
  (document.querySelector<HTMLElement>("[data-testid='user-label']")!).click();
  const item = label === "Sign out" ? "sign-out" : "user-settings";
  document.querySelector<HTMLElement>(`[data-testid="menu-item-${item}"]`)!.click();
}

function formatPopup(): HTMLElement | null {
  return document.querySelector<HTMLElement>(".format-popup");
}

function popupShown(): boolean {
  const popup = formatPopup();
  return popup !== null && !popup.hidden;
}

function popupLabels(): string[][] {
  return Array.from(formatPopup()!.querySelectorAll(".format-popup-row")).map((row) =>
    Array.from(row.querySelectorAll("button")).map((button) => button.textContent ?? ""),
  );
}

function popupButton(label: string): HTMLButtonElement {
  return Array.from(formatPopup()!.querySelectorAll<HTMLButtonElement>("button")).find((button) => button.textContent === label)!;
}

async function enableRawMarkdown(): Promise<void> {
  chooseUserAction("Settings");
  const checkbox = document.querySelector<HTMLInputElement>("[data-testid='raw-markdown-checkbox']")!;
  checkbox.checked = true;
  Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']"))
    .find((el) => el.textContent === "Done")!
    .click();
  await tick();
}

describe("user settings", () => {
  it("stores the raw markdown choice made in the settings dialog", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    await enableRawMarkdown();

    expect(api.putAppState).toHaveBeenCalledWith({ raw_markdown_enabled: true });
  });

  it("stores the time AI work runs after, chosen in the settings dialog, and shows the stored one", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({
        last_document_id: null,
        panel_widths: null,
        edit_mode: null,
        chapter_list_fields: null,
        raw_markdown_enabled: null,
        after_hours_start: "21:15",
      })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    chooseUserAction("Settings");
    const start = document.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!;
    expect(start.value).toBe("21:15");
    start.value = "20:00";
    Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']"))
      .find((el) => el.textContent === "Done")!
      .click();
    await tick();

    expect(api.putAppState).toHaveBeenCalledWith(expect.objectContaining({ after_hours_start: "20:00" }));
    expect(api.putAppState).not.toHaveBeenCalledWith(expect.objectContaining({ raw_markdown_enabled: false }));
  });

  it("shows the stored editor font, and applies and stores the one chosen in the settings dialog", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({
        last_document_id: null,
        panel_widths: null,
        edit_mode: null,
        chapter_list_fields: null,
        editor_font: "victoria",
      })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();
    const editArea = document.querySelector<HTMLElement>("[data-testid='panel-edit']")!;
    expect(editArea.dataset.editorFont).toBe("victoria");

    chooseUserAction("Settings");
    const font = document.querySelector<HTMLSelectElement>("[data-testid='editor-font']")!;
    expect(font.value).toBe("victoria");
    font.value = "courier";
    clickModalButton("Done");
    await tick();

    expect(editArea.dataset.editorFont).toBe("courier");
    expect(api.putAppState).toHaveBeenCalledWith({ editor_font: "courier" });
  });

  it("uses Andrea Typed when no editor font is stored, and stores nothing when it is left alone", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    chooseUserAction("Settings");
    expect(document.querySelector<HTMLSelectElement>("[data-testid='editor-font']")!.value).toBe("andrea-typed");
    clickModalButton("Done");
    await tick();

    expect(document.querySelector<HTMLElement>("[data-testid='panel-edit']")!.dataset.editorFont).toBe("andrea-typed");
    expect(api.putAppState).not.toHaveBeenCalledWith(expect.objectContaining({ editor_font: expect.anything() }));
  });

  it("shows the stored editor font size, and applies and stores the one chosen in the settings dialog", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({
        last_document_id: null,
        panel_widths: null,
        edit_mode: null,
        chapter_list_fields: null,
        editor_font_size: 24,
      })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();
    const editArea = document.querySelector<HTMLElement>("[data-testid='panel-edit']")!;
    expect(editArea.style.getPropertyValue("--editor-font-size")).toBe("24px");

    chooseUserAction("Settings");
    const size = document.querySelector<HTMLSelectElement>("[data-testid='editor-font-size']")!;
    expect(size.value).toBe("24");
    size.value = "14";
    const requestMeasure = vi.spyOn(EditorView.prototype, "requestMeasure");
    clickModalButton("Done");
    await tick();

    expect(editArea.style.getPropertyValue("--editor-font-size")).toBe("14px");
    expect(requestMeasure).toHaveBeenCalled();
    expect(api.putAppState).toHaveBeenCalledWith({ editor_font_size: 14 });
  });

  it("uses 18px when no editor font size is stored, and stores nothing when it is left alone", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    chooseUserAction("Settings");
    expect(document.querySelector<HTMLSelectElement>("[data-testid='editor-font-size']")!.value).toBe("18");
    clickModalButton("Done");
    await tick();

    expect(api.putAppState).not.toHaveBeenCalledWith(expect.objectContaining({ editor_font_size: expect.anything() }));
  });

  it("keeps the chosen editor font and size when the application is opened again", async () => {
    let stored: Record<string, unknown> = { last_document_id: null, panel_widths: null, edit_mode: null };
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => stored),
      putAppState: vi.fn(async (patch: Record<string, unknown>) => (stored = { ...stored, ...patch })),
    });
    const openApplication = async (): Promise<void> => {
      document.body.replaceChildren();
      mountShell(document.body, { api: api as never, bridge: bridge as never });
      await tick();
      await tick();
    };
    const fontSelect = () => document.querySelector<HTMLSelectElement>("[data-testid='editor-font']")!;
    const sizeSelect = () => document.querySelector<HTMLSelectElement>("[data-testid='editor-font-size']")!;

    await openApplication();
    chooseUserAction("Settings");
    fontSelect().value = "jmh-typewriter";
    sizeSelect().value = "24";
    clickModalButton("Done");
    await tick();

    await openApplication();
    const editArea = document.querySelector<HTMLElement>("[data-testid='panel-edit']")!;
    expect(editArea.dataset.editorFont).toBe("jmh-typewriter");
    expect(editArea.style.getPropertyValue("--editor-font-size")).toBe("24px");
    chooseUserAction("Settings");
    expect(fontSelect().value).toBe("jmh-typewriter");
    expect(sizeSelect().value).toBe("24");
  });

  it("shows the stored dialogue quotes of new documents, and stores the ones chosen", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: null, panel_widths: null, edit_mode: null, chapter_list_fields: null, dialogue_quotes: "single" })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();
    const quotes = () => document.querySelector<HTMLSelectElement>("[data-testid='new-document-quotes']")!;

    chooseUserAction("Settings");
    expect(quotes().value).toBe("single");
    clickModalButton("Done");
    await tick();
    expect(api.putAppState).not.toHaveBeenCalledWith({ dialogue_quotes: expect.anything() });

    chooseUserAction("Settings");
    quotes().value = "double";
    clickModalButton("Done");
    await tick();
    expect(api.putAppState).toHaveBeenCalledWith({ dialogue_quotes: "double" });

    chooseUserAction("Settings");
    expect(quotes().value).toBe("double");
  });

  it("uses double quotes for new documents when nothing is stored", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    chooseUserAction("Settings");

    expect(document.querySelector<HTMLSelectElement>("[data-testid='new-document-quotes']")!.value).toBe("double");
  });

  it("tells the server the writer's time zone at start-up, so after hours follow their clock", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    expect(api.putAppState).toHaveBeenCalledWith({ time_zone: Intl.DateTimeFormat().resolvedOptions().timeZone });
  });

  it("offers 22:00 as the time AI work runs after when none is stored", async () => {
    const { api, bridge } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    chooseUserAction("Settings");

    expect(document.querySelector<HTMLInputElement>("[data-testid='after-hours-start']")!.value).toBe("22:00");
  });

  it("restores raw markdown mode at start-up when the stored choice enables it", async () => {
    const { api, bridge } = localModeApi({
      getAppState: vi.fn(async () => ({
        last_document_id: null,
        panel_widths: null,
        edit_mode: "raw",
        chapter_list_fields: null,
        raw_markdown_enabled: true,
      })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    await tick();

    expect(document.querySelector("[data-testid='panel-edit']")?.getAttribute("data-mode")).toBe("raw");
  });

  it("removes two-factor from the settings dialog with a current code", async () => {
    const disableTwoFactor = vi.fn(async () => undefined);
    const { api, bridge } = localModeApi({ disableTwoFactor });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    chooseUserAction("Settings");
    await tick();
    document.querySelector<HTMLElement>("[data-testid='remove-two-factor']")!.click();
    const code = document.querySelector<HTMLInputElement>("input[data-testid='two-factor-code']")!;
    code.value = "123456";
    document.querySelector<HTMLElement>("[data-testid='two-factor-remove']")!.click();
    await tick();

    expect(disableTwoFactor).toHaveBeenCalledWith("123456");
    expect(document.querySelector("[data-testid='two-factor-off']")).not.toBeNull();
  });
});

describe("offline mode", () => {
  it("hides the connectivity icon in the browser and shows it in Electron", async () => {
    mountShell(document.body, { bridge: {} as never });
    expect(document.querySelector('[data-testid="connectivity-toggle"]')).toBeNull();

    document.body.replaceChildren();
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const { api } = localModeApi();
    mountShell(document.body, { api: api as never, bridge: electronBridge() as never });
    await tick();

    expect(connectivityToggle()).not.toBeNull();
    expect(connectivityToggle().dataset.online).toBe("true");
  });

  it("stays online when the offline prompt is cancelled", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const { api } = localModeApi();
    const bridge = electronBridge();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    connectivityToggle().click();
    await tick();
    clickModalButton("Cancel");

    expect(connectivityToggle().dataset.online).toBe("true");
    expect(bridge.cacheWrite).not.toHaveBeenCalled();
  });

  it("asks before going offline, caches missing chapters and disables backend-changing menus", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const serverText = "# Opening 1\n\nServer body.";
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "Novel", author: "", narrative_perspective: "" })),
      getChapterDocument: vi.fn(async () => ({ content: serverText, summary: null })),
    });
    const bridge = electronBridge();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    connectivityToggle().click();
    await tick();

    expect(document.querySelector('[data-testid="modal-title"]')?.textContent).toBe("Go offline?");
    clickModalButton("Yes");
    await tick();
    await tick();

    expect(bridge.cacheWrite).toHaveBeenCalledWith("Novel/Act None/Opening 1.md", serverText);
    expect(connectivityToggle().dataset.online).toBe("false");
    expect(connectivityToggle().querySelector('[data-testid="connectivity-offline-icon"]')).not.toBeNull();
    expect(
      document.querySelector<HTMLButtonElement>('[data-testid="menu-item-import"]')!.disabled,
    ).toBe(true);
  });

  it("asks before going back online and uploads backend-dirty cached chapters", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const serverText = "# Opening 1\n\nServer body.";
    const dirtyText = "---\ntitle: Opening 1\npov: Karakas\n---\n\nEdited while offline.";
    const saveChapterDocument = vi.fn(async (_id: string, content: string) => ({
      content,
      summary: null,
    }));
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "Novel", author: "", narrative_perspective: "" })),
      getChapterDocument: vi.fn(async () => ({ content: serverText, summary: null })),
      saveChapterDocument,
    });
    const bridge = electronBridge(new Map([["Novel/Act None/Opening 1.md", dirtyText]]));
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    connectivityToggle().click();
    await tick();
    clickModalButton("Yes");
    await tick();
    await tick();

    connectivityToggle().click();
    await tick();

    expect(document.querySelector('[data-testid="modal-title"]')?.textContent).toBe(
      "Go back online?",
    );
    clickModalButton("Yes");
    await tick();
    await tick();

    expect(saveChapterDocument).toHaveBeenCalledWith("c1", dirtyText);
    expect(document.querySelector("[data-testid='chapter-row']")!.textContent).toBe("Opening 1 (Karakas)");
    const logged = Array.from(document.querySelectorAll(".message-line"), (line) => line.textContent);
    expect(logged.filter((line) => line?.startsWith("The document contains"))).toEqual([
      "The document contains 3 words.",
    ]);
    expect(connectivityToggle().dataset.online).toBe("true");
    expect(
      document.querySelector<HTMLButtonElement>('[data-testid="menu-item-import"]')!.disabled,
    ).toBe(false);
  });

  it("stays offline when the back-online prompt is cancelled", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const saveChapterDocument = vi.fn(async (_id: string, content: string) => ({
      content,
      summary: null,
    }));
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getChapterDocument: vi.fn(async () => ({
        content: "# Opening 1\n\nServer body.",
        summary: null,
      })),
      saveChapterDocument,
    });
    mountShell(document.body, { api: api as never, bridge: electronBridge() as never });
    await tick();

    connectivityToggle().click();
    await tick();
    clickModalButton("Yes");
    await tick();
    await tick();

    connectivityToggle().click();
    await tick();
    expect(document.querySelector('[data-testid="modal-title"]')?.textContent).toBe(
      "Go back online?",
    );
    clickModalButton("Cancel");

    expect(connectivityToggle().dataset.online).toBe("false");
    expect(saveChapterDocument).not.toHaveBeenCalled();
  });

  it("offers offline mode when any backend fetch fails in Electron", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url.endsWith("/auth/config")) {
          return new Response(JSON.stringify({ login_required: false, providers: [] }), { status: 200 });
        }
        if (url.endsWith("/auth/me")) {
          return new Response(
            JSON.stringify({
              user: { id: "u-1", username: "brian", email: "a@b.c", display_name: "Brian", avatar_url: "" },
              password_change_required: false,
            }),
            { status: 200 },
          );
        }
        throw new TypeError("Failed to fetch");
      }),
    );
    mountShell(document.body, { api: new ApiClient("/api") as never, bridge: electronBridge() as never });
    await tick();

    expect(document.querySelector('[data-testid="modal-title"]')?.textContent).toBe("Go offline?");
    clickModalButton("Cancel");
    expect(connectivityToggle().dataset.online).toBe("true");
  });
});

describe("Ctrl+F", () => {
  const searchBox = (): HTMLInputElement => document.querySelector<HTMLInputElement>("[data-testid='editor-search-input']")!;

  function pressCtrlF(target: Element): KeyboardEvent {
    const event = new KeyboardEvent("keydown", { key: "f", ctrlKey: true, bubbles: true, cancelable: true });
    target.dispatchEvent(event);
    return event;
  }

  async function mountWithChapter(): Promise<void> {
    const { api, bridge } = signedInApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
    await tick();
  }

  it.each([
    ["the editor", "[data-testid='edit-wysiwyg'] .ProseMirror"],
    ["the chapter list", "[data-testid='act-header']"],
  ])("moves focus from %s to the search box", async (_place, selector) => {
    await mountWithChapter();
    const focused = document.querySelector<HTMLElement>(selector)!;
    focused.focus();

    const event = pressCtrlF(focused);

    expect(event.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(searchBox());
  });

  it("works after a click on a chapter, which leaves nothing focused", async () => {
    await mountWithChapter();
    (document.activeElement as HTMLElement | null)?.blur();

    pressCtrlF(document.body);

    expect(document.activeElement).toBe(searchBox());
  });

  it("is left to the browser elsewhere, in a dialog, and while no chapter is open", async () => {
    await mountWithChapter();
    const chat = document.querySelector<HTMLTextAreaElement>(".chat-line")!;
    chat.focus();
    expect(pressCtrlF(chat).defaultPrevented).toBe(false);
    chat.blur();
    const dialog = document.createElement("div");
    dialog.className = "modal-overlay";
    document.body.append(dialog);
    expect(pressCtrlF(document.body).defaultPrevented).toBe(false);
    document.body.replaceChildren();
    window.localStorage.clear();

    const { api, bridge } = signedInApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    expect(pressCtrlF(document.body).defaultPrevented).toBe(false);
  });
});

describe("sign out", () => {
  it("ends the session, clears the workspace and shows the gate again", async () => {
    const { api, bridge } = signedInApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(1);
    expect(userLabel()?.hidden).toBe(false);
    expect(signInForm()).toBeNull();

    (document.querySelector<HTMLElement>("[data-testid='chapter-row']")!).click();
    await tick();
    const editor = document.querySelector<HTMLElement>("[data-testid='edit-wysiwyg']")!;
    expect(editor.textContent).toContain("Some text.");

    chooseUserAction("Sign out");
    await tick();

    expect(api.logout).toHaveBeenCalledTimes(1);
    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(0);
    expect(editor.textContent ?? "").not.toContain("Some text.");
    expect(userLabel()?.closest(".menu")?.hasAttribute("hidden")).toBe(true);
    expect(signInForm()).not.toBeNull();
    // Exactly one dialog, and it is the gate: a clean buffer must not be asked about.
    const titles = Array.from(
      document.querySelectorAll("[data-testid='modal-title']"),
    ).map((n) => n.textContent);
    expect(titles).toEqual(["Sign in"]);
  });

  it("signs back in and starts up again after signing out", async () => {
    const { api, bridge } = signedInApi();
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    chooseUserAction("Sign out");
    await tick();
    expect(signInForm()).not.toBeNull();

    const username = document.querySelector<HTMLInputElement>("[data-testid='sign-in-username']")!;
    const password = document.querySelector<HTMLInputElement>("[data-testid='sign-in-password']")!;
    username.value = "brian";
    password.value = "correct horse";
    (document.querySelector<HTMLFormElement>("[data-testid='sign-in-form']")!).dispatchEvent(
      new Event("submit", { bubbles: true, cancelable: true }),
    );
    await tick();

    expect(api.loginWithPassword).toHaveBeenCalledWith("brian", "correct horse");
    expect(document.querySelectorAll("[data-testid='chapter-row']")).toHaveLength(1);
    expect(userLabel()?.hidden).toBe(false);
    expect(signInForm()).toBeNull();
  });

  it("stays signed in when ending the session fails", async () => {
    const { api, bridge } = signedInApi({
      logout: vi.fn(async () => {
        throw new ApiError(500, "boom");
      }),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    chooseUserAction("Sign out");
    await tick();

    expect(api.logout).toHaveBeenCalledTimes(1);
    expect(userLabel()?.hidden).toBe(false);
    expect(signInForm()).toBeNull();
    expect(document.querySelector("[data-testid='panel-message']")?.textContent).toContain(
      "Sign out",
    );
  });

  it("does nothing when there is no session to end", async () => {
    const logout = vi.fn();
    const { api, bridge } = signedInApi({
      getMe: vi.fn(async () => {
        throw new ApiError(401, "not_authenticated");
      }),
      logout,
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    expect(signInForm()).not.toBeNull();

    chooseUserAction("Sign out");
    await tick();

    expect(logout).not.toHaveBeenCalled();
    expect(signInForm()).not.toBeNull();
  });
});

describe("the administrator's page", () => {
  function session(username: string, isAdmin: boolean): Record<string, unknown> {
    return {
      user: { id: username, username, email: "", display_name: username, avatar_url: "" },
      passwordChangeRequired: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
      isAdmin,
    };
  }

  function adminItem(): HTMLElement | null {
    return document.querySelector("[data-testid='menu-item-admin']");
  }

  async function mountAs(isAdmin: boolean): Promise<ReturnType<typeof vi.fn>> {
    const openAdminPage = vi.fn();
    const { api, bridge } = signedInApi({ getMe: vi.fn(async () => session("brian", isAdmin)) });
    mountShell(document.body, { api: api as never, bridge: bridge as never, openAdminPage });
    await tick();
    return openAdminPage;
  }

  it("is offered to an administrator only", async () => {
    await mountAs(false);
    expect(adminItem()).toBeNull();
    document.body.replaceChildren();
    await mountAs(true);
    expect(adminItem()).not.toBeNull();
  });

  it("opens at once when nothing is unsaved", async () => {
    const openAdminPage = await mountAs(true);
    adminItem()!.click();
    await tick();
    expect(openAdminPage).toHaveBeenCalledTimes(1);
  });

  it.each([
    ["Cancel", 0, 0],
    ["Discard", 0, 1],
    ["Save", 1, 1],
  ])("asks about unsaved work first: %s", async (choice, saves, opens) => {
    vi.spyOn(EditPanel.prototype, "isDirty").mockReturnValue(true);
    const save = vi.spyOn(EditPanel.prototype, "save").mockResolvedValue({} as never);
    const openAdminPage = await mountAs(true);
    adminItem()!.click();
    await tick();
    expect(openAdminPage).not.toHaveBeenCalled();
    clickModalButton(choice);
    await tick();
    expect(save).toHaveBeenCalledTimes(saves);
    expect(openAdminPage).toHaveBeenCalledTimes(opens);
  });

  it("stays in the editor when the save fails", async () => {
    vi.spyOn(EditPanel.prototype, "isDirty").mockReturnValue(true);
    vi.spyOn(EditPanel.prototype, "save").mockResolvedValue(null as never);
    const openAdminPage = await mountAs(true);
    adminItem()!.click();
    await tick();
    clickModalButton("Save");
    await tick();
    expect(openAdminPage).not.toHaveBeenCalled();
  });
});

describe("structural cache mirroring", () => {
  it("renames the cached document directory and uses the new title for later reads", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const bridge = electronBridge(new Map([["Faith/Act None/Opening 1.md", "# Opening 1"]]));
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      getDocumentAttrs: vi.fn(async () => ({
        id: "d1",
        title: "Faith",
        author: "Paul",
        narrative_perspective: "",
      })),
      getNarrativePerspectives: vi.fn(async () => ({ perspectives: [] })),
      getChapterDocument: vi.fn(async () => ({ content: "# Opening 1\n\nText.", summary: null })),
      updateDocument: vi.fn(async () => ({ status: { code: "ok", message: "ok" } })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>("[data-testid='menu-Settings']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-document']")!.click();
    await tick();
    const titleInput = document.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!;
    titleInput.value = "Hope";
    clickModalButton("Save");
    await tick();

    expect(bridge.cacheMoveDirectory).toHaveBeenCalledWith("Faith", "Hope");
    (document.querySelector<HTMLElement>("[data-testid='chapter-row']")!).click();
    await tick();
    expect(bridge.cacheRead).toHaveBeenCalledWith("Hope/Act None/Opening 1.md");
  });

  it("deletes the cached document's files when the document is deleted", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const bridge = electronBridge(new Map([["Faith/Act None/Opening 1.md", "# Opening 1"]]));
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      listDocuments: vi.fn(async () => [
        { attrs: { id: "d1", title: "Faith", author: "Paul" }, chapter_summaries: [] },
      ]),
      deleteDocument: vi.fn(async () => ({ status: { code: "ok", message: "ok" } })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>("[data-testid='menu-File']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-delete']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-delete-document']")!.click();
    await tick();
    (document.querySelector<HTMLElement>("[data-testid='document-picker-item']")!).click();
    document.querySelector<HTMLElement>("[data-testid='document-picker-delete']")!.click();
    await tick();
    clickModalButton("Delete");
    await tick();

    expect(bridge.cacheDelete).toHaveBeenCalledWith("Faith/Act None/Opening 1.md");
  });

  it("leaves the cached directory alone when renaming the document fails", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const bridge = electronBridge();
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => []),
      getDocumentAttrs: vi.fn(async () => ({
        id: "d1",
        title: "Faith",
        author: "Paul",
        narrative_perspective: "",
      })),
      getNarrativePerspectives: vi.fn(async () => ({ perspectives: [] })),
      updateDocument: vi.fn(async () => {
        throw new Error("conflict");
      }),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>("[data-testid='menu-Settings']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-document']")!.click();
    await tick();
    const titleInput = document.querySelector<HTMLInputElement>("[data-testid='modal-input-title']")!;
    titleInput.value = "Hope";
    clickModalButton("Save");
    await tick();

    expect(bridge.cacheMoveDirectory).not.toHaveBeenCalled();
  });

  it("leaves cached files alone when deleting the document fails", async () => {
    window.localStorage.setItem("dockb.fileCacheDirectory", "/cache");
    const bridge = electronBridge(new Map([["Faith/Act None/Opening 1.md", "# Opening 1"]]));
    const { api } = localModeApi({
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      listChapters: vi.fn(async () => [{ id: "c1", title: "Opening 1", act: "", index: 0 }]),
      listDocuments: vi.fn(async () => [
        { attrs: { id: "d1", title: "Faith", author: "Paul" }, chapter_summaries: [] },
      ]),
      deleteDocument: vi.fn(async () => {
        throw new Error("conflict");
      }),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    document.querySelector<HTMLElement>("[data-testid='menu-File']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-delete']")!.click();
    document.querySelector<HTMLElement>("[data-testid='menu-item-delete-document']")!.click();
    await tick();
    (document.querySelector<HTMLElement>("[data-testid='document-picker-item']")!).click();
    document.querySelector<HTMLElement>("[data-testid='document-picker-delete']")!.click();
    await tick();
    clickModalButton("Delete");
    await tick();

    expect(bridge.cacheDelete).not.toHaveBeenCalled();
  });

  it("opens the reset modal from the reset-password query and removes the token", async () => {
    window.history.replaceState(null, "", "/editor/?reset-password=reset-token");
    const { api, bridge } = localModeApi({
      confirmPasswordReset: vi.fn(async () => undefined),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();

    expect(document.querySelector("[data-testid='password-reset-submit']")).not.toBeNull();
    expect(window.location.search).not.toContain("reset-password");
    expect(api.confirmPasswordReset).not.toHaveBeenCalled();
  });
});

describe("editor search for a character's name", () => {
  it("knows the open document's characters, so a nickname finds that character's spans", async () => {
    const { api, bridge } = signedInApi({
      listChapters: vi.fn(async () => [
        { id: "c1", title: "Opening 1", act: "", index: 0 },
        { id: "k1", title: "Jael Karakas", act: "", index: 1, category: "Character", first_name: "Jael", surname: "Karakas", nicknames: ["Jay"] },
      ]),
      getChapterDocument: vi.fn(async () => ({
        content: '<span data-par-id="p1">\nHe saw <span character="Jael Karakas">the captain</span>.\n</span>',
        summary: null,
      })),
    });
    mountShell(document.body, { api: api as never, bridge: bridge as never });
    await tick();
    (document.querySelector<HTMLElement>("[data-testid='chapter-row']")!).click();
    await tick();
    await tick();

    const input = document.querySelector<HTMLInputElement>("[data-testid='editor-search-input']")!;
    input.value = "Jay";
    input.dispatchEvent(new Event("input"));
    document.querySelector<HTMLButtonElement>("[data-testid='editor-search-apply']")!.click();

    const marked = Array.from(document.querySelectorAll("[data-testid='edit-wysiwyg'] .search-words"), (node) => node.textContent);
    expect(marked).toEqual(["the captain"]);
  });
});
