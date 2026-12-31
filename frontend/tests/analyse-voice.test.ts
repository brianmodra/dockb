import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "../src/renderer/api/http";
import type { CharacterVoice, VoiceAnalysisProgress } from "../src/renderer/api/types";
import { analyseNamedVoice, analyseVoice } from "../src/renderer/layout/analyseVoice";
import { mountShell } from "../src/renderer/main";

const JAEL = { id: "jael", title: "Jael" };

afterEach(() => {
  document.body.replaceChildren();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

function voice(title: string): CharacterVoice {
  const wavering = [{ utterance_id: "u-1", chapter_id: "c1", paragraph_id: "p-1", text: "Go,", note: "More slangy." }];
  return {
    character_id: title.toLowerCase(),
    title,
    description: `${title} is plain.`,
    analysed_at: new Date().toISOString(),
    unscored_lines: 0,
    wavering,
  };
}

const running = (done: number, total: number): VoiceAnalysisProgress => ({ state: "running", done, total });
const finished: VoiceAnalysisProgress = { state: "finished", done: 480, total: 480 };

function deps(progress: VoiceAnalysisProgress[], voices: CharacterVoice[] = [voice("Jael")]) {
  let openDocument: string | null = "d1";
  return {
    api: {
      startVoiceAnalysis: vi.fn(async () => {}),
      getVoiceAnalysisProgress: vi.fn(async () => progress.shift()!),
      getVoices: vi.fn(async () => voices),
      matchCharacter: vi.fn(async (_documentId: string, name: string) => (name === "jael" ? JAEL : null)),
    },
    documentId: () => openDocument,
    leave: () => (openDocument = "d2"),
    onMessage: vi.fn(),
    showLines: vi.fn(),
    wait: vi.fn(async () => {}),
  };
}

describe("analyseVoice", () => {
  it("reports each step of the progress once, then answers the voices", async () => {
    const given = deps([running(0, 0), running(240, 480), running(240, 480), finished]);

    expect(await analyseVoice(given, JAEL)).toEqual([voice("Jael")].map((v) => ({ ...v, analysed_at: expect.any(String) })));

    expect(given.api.startVoiceAnalysis).toHaveBeenCalledWith("d1", "jael");
    expect(given.api.getVoices).toHaveBeenCalledWith("d1", "jael");
    expect(given.wait).toHaveBeenCalledTimes(3);
    expect(given.onMessage.mock.calls.flat()).toEqual([
      "Analysing the voice of Jael. You can go on working.",
      "Analysed 240 of 480 lines.",
      "Voice analysis finished.",
    ]);
  });

  it.each([
    ["failed", "The voice analysis failed. The scores it had stored are kept, so running it again goes on from there."],
    ["none", "The server restarted during the voice analysis. Run it again to go on from there."],
  ] as const)("says what to do when the analysis ends as %s", async (state, message) => {
    const given = deps([{ state, done: 0, total: 0 }]);

    expect(await analyseVoice(given, JAEL)).toBeNull();

    expect(given.onMessage).toHaveBeenLastCalledWith(message);
    expect(given.api.getVoices).not.toHaveBeenCalled();
  });

  it("stops watching when another document is opened", async () => {
    const given = deps([running(0, 480), finished]);
    given.wait.mockImplementation(async () => void given.leave());

    expect(await analyseVoice(given, JAEL)).toBeNull();

    expect(given.api.getVoiceAnalysisProgress).toHaveBeenCalledTimes(1);
    expect(given.api.getVoices).not.toHaveBeenCalled();
  });

  it("answers nothing when another document is opened while the voices are fetched", async () => {
    const given = deps([finished]);
    given.api.getVoices.mockImplementation(async () => {
      given.leave();
      return [voice("Jael")];
    });

    expect(await analyseVoice(given, JAEL)).toBeNull();
  });

  it("reports a refusal to start and asks for no progress", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    const given = deps([]);
    given.api.startVoiceAnalysis.mockRejectedValue(new ApiError(409, "a voice analysis is already running"));

    expect(await analyseVoice(given, JAEL)).toBeNull();

    expect(given.onMessage.mock.lastCall![0]).toContain("already running");
    expect(given.api.getVoiceAnalysisProgress).not.toHaveBeenCalled();
  });

  it("says so when no line could be scored", async () => {
    const given = deps([finished], []);

    expect(await analyseVoice(given, JAEL)).toBeNull();

    expect(given.showLines).toHaveBeenCalledWith(["No line could be scored, so there is no voice to describe."]);
  });
});

describe("analyseNamedVoice", () => {
  it("describes the named character", async () => {
    const given = deps([finished]);
    await analyseNamedVoice(given, "jael");
    expect(given.api.startVoiceAnalysis).toHaveBeenCalledWith("d1", "jael");
    expect(given.showLines).toHaveBeenCalledWith(["Jael is plain."]);
  });

  it("describes every character when none is named", async () => {
    const given = deps([finished], [voice("Jael"), voice("Tobi")]);
    await analyseNamedVoice(given, "");
    expect(given.api.startVoiceAnalysis).toHaveBeenCalledWith("d1", null);
    expect(given.showLines).toHaveBeenCalledWith(["Jael is plain.", "Tobi is plain."]);
  });

  it("analyses nothing for a name that nobody has", async () => {
    const given = deps([]);
    await analyseNamedVoice(given, "Nobody");
    expect(given.api.startVoiceAnalysis).not.toHaveBeenCalled();
    expect(given.showLines).toHaveBeenCalledWith(["No character is called “Nobody”."]);
  });

  it("asks for a document when none is open", async () => {
    const given = { ...deps([]), documentId: () => null };
    await analyseNamedVoice(given, "");
    expect(given.api.startVoiceAnalysis).not.toHaveBeenCalled();
    expect(given.onMessage).toHaveBeenCalledWith("Open a document to analyse its characters' voices.");
  });
});

const settle = async (): Promise<void> => {
  for (let tick = 0; tick < 8; tick += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
  }
};

async function openShell() {
  const row = { act: "", index: 0 };
  const api = {
    getAuthConfig: vi.fn(async () => ({ login_required: false, providers: [] })),
    getMe: vi.fn(async () => ({
      user: { id: "u-1", username: "w", email: "", display_name: "", avatar_url: "" },
      password_change_required: false,
      twoFactorEnabled: true,
      twoFactorMethod: "totp",
    })),
    getAppState: vi.fn(async () => ({ last_document_id: "d1", panel_widths: null, edit_mode: "raw" })),
    putAppState: vi.fn(async () => ({})),
    listDocuments: vi.fn(async () => []),
    listChapters: vi.fn(async () => [
      { ...row, id: "c1", title: "Opening", category: "Chapter" },
      { ...row, id: "c2", title: "Ending", category: "Chapter" },
      { ...row, id: "jael", title: "Jael", category: "Character" },
    ]),
    getDocumentAttrs: vi.fn(async () => ({ id: "d1", title: "", author: "", narrative_perspective: "" })),
    getDocumentMentions: vi.fn(async () => ({ mentions: {} })),
    sendPrompt: vi.fn(async () => ({ reply: "hello" })),
    matchCharacter: vi.fn(async () => JAEL),
    startVoiceAnalysis: vi.fn(async () => {}),
    getVoiceAnalysisProgress: vi.fn(async () => finished),
    getVoices: vi.fn(async () => [voice("Jael")]),
  };
  mountShell(document.body, { api: api as never, bridge: { openExternal: vi.fn() } as never });
  await settle();
  return api;
}

const rows = (): string[] =>
  Array.from(document.querySelectorAll<HTMLElement>("[data-testid='chapter-row']"), (row) => row.dataset.chapterId!);
const responseText = (): string => document.querySelector("[data-testid='panel-response']")?.textContent ?? "";

describe("in the shell", () => {
  it("describes the voice for /analyse-voice and sets no filter", async () => {
    const api = await openShell();
    const chat = document.querySelector<HTMLTextAreaElement>(".chat-line")!;
    chat.value = "/analyse-voice  Jael Smith ";
    chat.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    await settle();

    expect(api.matchCharacter).toHaveBeenCalledWith("d1", "Jael Smith");
    expect(responseText()).toBe("Jael is plain.");
    expect(rows()).toEqual(["c1", "c2", "jael"]);
    expect(api.sendPrompt).not.toHaveBeenCalled();
  });

  it("describes the voice from the character's menu, then sets the Voice filter", async () => {
    const api = await openShell();
    document
      .querySelector("[data-chapter-id='jael']")!
      .dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, clientX: 1, clientY: 1 }));
    Array.from(document.querySelectorAll<HTMLElement>(".context-item"))
      .find((item) => item.textContent === "Analyse voice")!
      .click();
    await settle();

    expect(api.startVoiceAnalysis).toHaveBeenCalledWith("d1", "jael");
    expect(rows()).toEqual(["c1"]);
    expect(responseText()).toMatch(/^Jael is plain\.The voice of Jael wavers in 1 line/);
  });
});
