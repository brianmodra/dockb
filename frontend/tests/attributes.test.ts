import { EditorView } from "@codemirror/view";
import { TextSelection } from "prosemirror-state";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CharacterAttributes } from "../src/renderer/api/types";
import type { FileCache } from "../src/renderer/state/fileCache";
import { editCharacterAttributes } from "../src/renderer/layout/characterAttributes";
import { EditPanel, type EditPanelApi } from "../src/renderer/layout/editPanel";
import type { WysiwygView } from "../src/renderer/layout/wysiwyg";
import { mountShell } from "../src/renderer/main";

const BODY = '\n\n<span data-par-id="p1">\nHello <span character="Tobi">Tobi</span>.\n</span>\n';
const CHARACTER = `---\nid: k1\ntitle: Jael\ncategory: Character\nsurname: Adams\n---${BODY}`;
const SAVED_CHARACTER = `---\nid: k1\ntitle: Jael\ncategory: Character\nsurname: Smith\n---${BODY}`;
const MANUSCRIPT = `---\nid: c1\ntitle: Opening 1\ncategory: Chapter\npov: Jael\n---${BODY}`;

const STORED: CharacterAttributes = {
  first_name: "Jael",
  middle_names: [],
  surname: "Adams",
  nicknames: ["Dell’unto, Vox"],
  age: 29,
  location: "Brisbane",
  gender: "female",
};

afterEach(() => {
  document.body.replaceChildren();
  window.localStorage.clear();
  vi.restoreAllMocks();
});

function panelApi(content: string): EditPanelApi {
  return {
    getChapterDocument: vi.fn(async () => ({ content, summary: null })),
    saveChapterDocument: vi.fn(async (_id: string, text: string) => ({ content: text, summary: null })),
    markChapterLeft: vi.fn(async () => undefined),
  } as unknown as EditPanelApi;
}

async function openPanel(content: string, mode: "raw" | "wysiwyg", options = {}): Promise<EditPanel> {
  const panel = new EditPanel({ api: panelApi(content), ...options });
  document.body.append(panel.element);
  panel.setMode(mode);
  await panel.open("k1");
  // jsdom has no layout to find a position in.
  vi.spyOn(rawView(panel), "posAtCoords").mockReturnValue(null as never);
  return panel;
}

function rawView(panel: EditPanel): EditorView {
  return EditorView.findFromDOM(panel.element.querySelector<HTMLElement>("[data-testid='edit-raw']")!)!;
}

function wysiwygOf(panel: EditPanel): WysiwygView {
  return (panel as unknown as { wysiwyg: WysiwygView }).wysiwyg;
}

function typeInto(panel: EditPanel, mode: "raw" | "wysiwyg"): void {
  if (mode === "raw") {
    const view = rawView(panel);
    view.dispatch({ changes: { from: view.state.doc.toString().indexOf("Hello"), insert: "Oh. " } });
  } else {
    const view = wysiwygOf(panel).view;
    view.dispatch(view.state.tr.insertText("Oh. ", 1));
  }
}

function editRawSurname(panel: EditPanel): void {
  const view = rawView(panel);
  const from = view.state.doc.toString().indexOf("Adams");
  view.dispatch({ changes: { from, to: from + 5, insert: "Jones" } });
}

function rightClick(element: Element): MouseEvent {
  const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: 5, clientY: 6 });
  element.dispatchEvent(event);
  return event;
}

function host(mode: "raw" | "wysiwyg"): HTMLElement {
  return document.querySelector<HTMLElement>(`[data-testid='edit-${mode}']`)!;
}

function menuItems(): HTMLButtonElement[] {
  return Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='context-menu'] .context-item"));
}

function field(testid: string): HTMLInputElement {
  return document.querySelector<HTMLInputElement>(`[data-testid='${testid}']`)!;
}

async function press(label: string): Promise<void> {
  const button = Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")).find(
    (candidate) => candidate.textContent === label,
  )!;
  button.click();
  await settle();
}

async function settle(): Promise<void> {
  for (let tick = 0; tick < 5; tick += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
}

describe.each(["raw", "wysiwyg"] as const)("the attributes menu in the %s view", (mode) => {
  it.each([
    [CHARACTER, "Character"],
    [MANUSCRIPT, "Chapter"],
  ])("is asked for where nothing is selected", async (content, category) => {
    const onAttributesMenu = vi.fn();
    await openPanel(content, mode, { onAttributesMenu });

    const event = rightClick(host(mode));

    expect(event.defaultPrevented).toBe(true);
    expect(onAttributesMenu).toHaveBeenCalledWith({ chapterId: "k1", category, x: 5, y: 6 });
  });

  it("gives way to selected text", async () => {
    const onAttributesMenu = vi.fn();
    const onSelectionActions = vi.fn();
    const panel = await openPanel(CHARACTER, mode, { onAttributesMenu, onSelectionActions });
    if (mode === "raw") {
      rawView(panel).dispatch({ selection: { anchor: 1, head: 4 } });
    } else {
      const view = wysiwygOf(panel).view;
      view.dispatch(view.state.tr.setSelection(TextSelection.create(view.state.doc, 1, 4)));
    }

    const event = rightClick(host(mode));

    expect(onAttributesMenu).not.toHaveBeenCalled();
    expect(onSelectionActions).toHaveBeenCalledTimes(mode === "raw" ? 0 : 1);
    expect(event.defaultPrevented).toBe(mode === "wysiwyg");
  });

  it("gives way to a squiggle", async () => {
    const onAttributesMenu = vi.fn();
    const onDiagnostic = vi.fn();
    const panel = await openPanel(CHARACTER, mode, { onAttributesMenu, onDiagnostic });
    const diagnostic = { word: "teh" } as never;
    vi.spyOn(wysiwygOf(panel), "diagnosticAtPoint").mockReturnValue(diagnostic);
    vi.spyOn(panel as unknown as { rawDiagnosticAtPoint: () => unknown }, "rawDiagnosticAtPoint").mockReturnValue(diagnostic);

    rightClick(host(mode));

    expect(onDiagnostic).toHaveBeenCalledWith(diagnostic);
    expect(onAttributesMenu).not.toHaveBeenCalled();
  });
});

describe.each(["raw", "wysiwyg"] as const)("EditPanel.showSavedFrontMatter in the %s view", (mode) => {
  it("leaves a clean chapter clean, with the new header", async () => {
    const panel = await openPanel(CHARACTER, mode);

    panel.showSavedFrontMatter("k1", SAVED_CHARACTER);

    expect(panel.isDirty()).toBe(false);
    expect(panel.lastCanonical()).toBe(SAVED_CHARACTER);
    expect(panel.unsavedChangeCount()).toBe(0);
    expect(panel.element.querySelector("[data-testid='chapter-header']")!.textContent).toBe("Smith");
  });

  it("keeps unsaved text, so the next save carries both", async () => {
    const panel = await openPanel(CHARACTER, mode);
    typeInto(panel, mode);

    panel.showSavedFrontMatter("k1", SAVED_CHARACTER);

    expect(panel.isDirty()).toBe(true);
    expect(panel.content()).toContain("surname: Smith");
    expect(panel.content()).toContain("Oh. Hello");
  });

  it("ignores a chapter that is no longer open", async () => {
    const panel = await openPanel(CHARACTER, mode);

    panel.showSavedFrontMatter("other", SAVED_CHARACTER);

    expect(panel.lastCanonical()).toBe(CHARACTER);
  });
});

it("caches a renamed chapter under its new title", async () => {
  const scheduleWrite = vi.fn();
  let title = "Old";
  const fileCache = {
    chapterPath: (_document: string, chapter: { title: string }) => chapter.title,
    readChapter: async () => null,
    writeChapter: async () => undefined,
    scheduleWrite,
  } as unknown as FileCache;
  const panel = await openPanel(CHARACTER, "wysiwyg", {
    fileCache,
    cacheContext: () => ({ documentTitle: "D", chapter: { title } }),
  });
  scheduleWrite.mockClear();
  title = "New";

  panel.showSavedFrontMatter("k1", SAVED_CHARACTER);

  expect(scheduleWrite.mock.calls.every(([path]) => path === "New")).toBe(true);
  expect(scheduleWrite).toHaveBeenLastCalledWith("New", SAVED_CHARACTER);
});

describe("editCharacterAttributes", () => {
  function characterApi() {
    return {
      getCharacterAttributes: vi.fn(async () => STORED),
      saveCharacterAttributes: vi.fn<(id: string, attributes: CharacterAttributes) => Promise<{ content: string }>>(async () => ({
        content: SAVED_CHARACTER,
      })),
    };
  }

  it("shows the stored details and saves what the writer typed at once", async () => {
    const api = characterApi();
    const editor = await openPanel(CHARACTER, "wysiwyg");
    void editCharacterAttributes("k1", { api, editor });
    await settle();
    expect(field("character-first-name").value).toBe("Jael");
    expect(field("character-nicknames").value).toBe("Dell’unto, Vox");
    expect(field("character-age").value).toBe("29");
    expect(field("character-gender").value).toBe("female");

    field("character-middle-names").value = " Ruth ,, Ann ";
    field("character-surname").value = " Smith ";
    field("character-age").value = "";
    field("character-location").value = "Perth";
    field("character-gender").value = "";
    await press("OK");

    expect(api.saveCharacterAttributes).toHaveBeenCalledWith("k1", {
      first_name: "Jael",
      middle_names: ["Ruth", "Ann"],
      surname: "Smith",
      nicknames: ["Dell’unto", "Vox"],
      age: null,
      location: "Perth",
      gender: null,
    });
    expect(editor.isDirty()).toBe(false);
    expect(editor.content()).toContain("surname: Smith");
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
  });

  it("changes nothing when cancelled", async () => {
    const api = characterApi();
    const editor = await openPanel(CHARACTER, "wysiwyg");
    void editCharacterAttributes("k1", { api, editor });
    await settle();
    await press("Cancel");

    expect(api.saveCharacterAttributes).not.toHaveBeenCalled();
    expect(editor.lastCanonical()).toBe(CHARACTER);
  });

  it("keeps the typed details on a bad age, and on a failed save", async () => {
    const api = characterApi();
    api.saveCharacterAttributes.mockRejectedValueOnce(new Error("server away"));
    const editor = await openPanel(CHARACTER, "wysiwyg");
    void editCharacterAttributes("k1", { api, editor });
    await settle();

    field("character-location").value = "Perth";
    field("character-age").value = "old";
    await press("OK");
    expect(field("modal-warning").textContent).toBe("Age must be a whole number");
    expect(api.saveCharacterAttributes).not.toHaveBeenCalled();

    field("character-age").value = "30";
    await press("OK");
    expect(field("modal-warning").textContent).toContain("server away");
    expect(field("character-location").value).toBe("Perth");

    await press("OK");
    expect(api.saveCharacterAttributes).toHaveBeenCalledTimes(2);
    expect(document.querySelector("[data-testid='modal']")).toBeNull();
  });

  it("saves unsaved front matter before it shows the form, or stops", async () => {
    const api = characterApi();
    const editor = await openPanel(CHARACTER, "raw");
    editRawSurname(editor);

    void editCharacterAttributes("k1", { api, editor });
    await settle();
    await press("Cancel");
    expect(api.getCharacterAttributes).not.toHaveBeenCalled();
    expect(editor.isDirty()).toBe(true);

    void editCharacterAttributes("k1", { api, editor });
    await settle();
    await press("Save");
    expect(editor.isDirty()).toBe(false);
    expect(api.getCharacterAttributes).toHaveBeenCalledOnce();
    expect(field("character-first-name")).not.toBeNull();
  });

  it("does not ask to save when only the text is unsaved", async () => {
    const api = characterApi();
    const editor = await openPanel(CHARACTER, "wysiwyg");
    typeInto(editor, "wysiwyg");

    void editCharacterAttributes("k1", { api, editor });
    await settle();

    expect(field("character-first-name")).not.toBeNull();
  });
});

describe("the shell's attributes menu", () => {
  async function openChapter(overrides: Record<string, unknown> = {}) {
    const rows = [
      { id: "c1", title: "Opening 1", act: "", index: 0, category: "Chapter", pov: "Jael" },
      { id: "c2", title: "Opening 2", act: "", index: 1, category: "Chapter" },
    ];
    const api = {
      getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
      getMe: vi.fn(async () => ({
        user: { id: "u-1", username: "w", email: "", display_name: "", avatar_url: "" },
        password_change_required: false,
        twoFactorEnabled: true,
        twoFactorMethod: "totp",
      })),
      getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: null })),
      putAppState: vi.fn(async () => ({})),
      listDocuments: vi.fn(async () => []),
      listChapters: vi.fn(async () => rows),
      getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
      getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
      getChapterDocument: vi.fn(async () => ({ content: MANUSCRIPT, summary: null })),
      updateChapter: vi.fn(async () => ({ status: { code: "ok", message: "ok" } })),
      setPov: vi.fn(
        async (_id: string, name: string): Promise<Record<string, unknown>> => ({
          applied: true,
          pov: { id: "k2", title: name },
          warning: null,
        }),
      ),
      ...overrides,
    };
    mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
    await settle();
    document.querySelector<HTMLElement>("[data-testid='chapter-row']")!.click();
    await settle();
    rightClick(host("wysiwyg"));
    return api;
  }

  async function openForm(overrides: Record<string, unknown> = {}) {
    const api = await openChapter(overrides);
    menuItems()[0].click();
    await settle();
    return api;
  }

  it("offers Character attributes alone for a character chapter", async () => {
    await openChapter({ getChapterDocument: vi.fn(async () => ({ content: CHARACTER, summary: null })) });

    expect(menuItems().map((item) => item.textContent)).toEqual(["Character attributes"]);
  });

  it("applies a manuscript chapter's title and POV at once", async () => {
    const api = await openChapter();
    expect(menuItems().map((item) => item.textContent)).toEqual(["Attributes"]);
    menuItems()[0].click();
    await settle();
    expect(field("chapter-title").value).toBe("Opening 1");
    expect(field("chapter-pov").value).toBe("Jael");
    api.getChapterDocument.mockResolvedValue({
      content: MANUSCRIPT.replace("Opening 1", "Storm 1").replace("pov: Jael", "pov: Tobi"),
      summary: null,
    });

    field("chapter-title").value = " Storm 1 ";
    field("chapter-pov").value = "Tobi";
    await press("OK");

    expect(api.setPov).toHaveBeenCalledWith("c1", "Tobi");
    expect(api.updateChapter).toHaveBeenCalledWith("c1", { title: "Storm 1" });
    const header = document.querySelector("[data-testid='chapter-header']")!.textContent;
    expect(header).toContain("Storm 1, from the point of view of Tobi");
  });

  it("shows the POV the server has now, not the one the list loaded with", async () => {
    const api = await openChapter();
    api.listChapters.mockResolvedValue([
      { id: "c1", title: "Opening 1", act: "", index: 0, category: "Chapter", pov: "Tobi" },
    ]);
    menuItems()[0].click();
    await settle();

    expect(field("chapter-pov").value).toBe("Tobi");
  });

  it("sends only what changed, and an emptied POV clears it", async () => {
    const api = await openForm();

    field("chapter-pov").value = "";
    await press("OK");

    expect(api.setPov).toHaveBeenCalledWith("c1", "");
    expect(api.updateChapter).not.toHaveBeenCalled();
  });

  it("keeps the form open on a blank or used title, changing nothing", async () => {
    const api = await openForm();

    field("chapter-pov").value = "Tobi";
    field("chapter-title").value = " ";
    await press("OK");
    expect(field("modal-warning").textContent).toBe("A title is required");

    field("chapter-title").value = "opening 2";
    await press("OK");
    expect(field("modal-warning").textContent).toContain("already");
    expect(field("chapter-pov").value).toBe("Tobi");
    expect(api.setPov).not.toHaveBeenCalled();
    expect(api.updateChapter).not.toHaveBeenCalled();
  });

  it("suggests a character for an unknown POV, renaming nothing yet", async () => {
    const setPov = vi
      .fn()
      .mockResolvedValueOnce({ applied: false, pov: null, warning: "no match", suggestion: "Karakas" })
      .mockResolvedValue({ applied: true, pov: { id: "k3", title: "Karakas" }, warning: null });
    const api = await openForm({ setPov });

    field("chapter-title").value = "Storm 1";
    field("chapter-pov").value = "Kara";
    await press("OK");
    expect(field("modal-warning").textContent).toBe("no match");
    expect(field("chapter-pov").value).toBe("Karakas");
    expect(api.updateChapter).not.toHaveBeenCalled();

    await press("OK");
    expect(setPov).toHaveBeenLastCalledWith("c1", "Karakas");
    expect(api.updateChapter).toHaveBeenCalledWith("c1", { title: "Storm 1" });
  });

  it("shows an applied POV even when the rename fails and the writer cancels", async () => {
    const api = await openForm({ updateChapter: vi.fn(async () => Promise.reject(new Error("bad title"))) });
    api.getChapterDocument.mockResolvedValue({ content: MANUSCRIPT.replace("pov: Jael", "pov: Tobi"), summary: null });

    field("chapter-title").value = "Storm/1";
    field("chapter-pov").value = "Tobi";
    await press("OK");
    expect(field("modal-warning").textContent).toContain("bad title");
    await press("Cancel");

    expect(document.querySelector("[data-testid='chapter-header']")!.textContent).toContain("point of view of Tobi");
  });
});
