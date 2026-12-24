import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { BrowserWindow, app, ipcMain, Menu, session, dialog, shell } = vi.hoisted(() => {
  const instances: Array<Record<string, unknown>> = [];
  const BrowserWindow = vi.fn(function () {
    const win: Record<string, unknown> = {
      loadURL: vi.fn(() => Promise.resolve()),
      loadFile: vi.fn(() => Promise.resolve()),
      webContents: { on: vi.fn(), setWindowOpenHandler: vi.fn() },
    };
    instances.push(win);
    return win;
  });
  BrowserWindow.getAllWindows = vi.fn(() => instances);
  return {
    BrowserWindow,
    app: {
      whenReady: vi.fn(() => Promise.resolve()),
      on: vi.fn(),
      quit: vi.fn(),
    },
    Menu: { setApplicationMenu: vi.fn() },
    ipcMain: { handle: vi.fn(), removeHandler: vi.fn(), on: vi.fn() },
    session: { defaultSession: { setSpellCheckerEnabled: vi.fn() } },
    dialog: { showOpenDialog: vi.fn(async () => ({ canceled: true, filePaths: [] })) },
    shell: { openExternal: vi.fn(async () => undefined) },
    instances,
  };
});

vi.mock("electron", () => ({ app, BrowserWindow, ipcMain, Menu, session, dialog, shell }));

import { createWindow, editorUrl, onAppReady } from "../src/main/main";
import type { BrowserWindow as BrowserWindowType } from "electron";

beforeEach(() => {
  vi.clearAllMocks();
  delete process.env.VITE_DEV_SERVER_URL;
  delete process.env.DOCKB_API_ORIGIN;
});

afterEach(() => {
  delete process.env.VITE_DEV_SERVER_URL;
  delete process.env.DOCKB_API_ORIGIN;
});

describe("electron main", () => {
  it("creates a full-size window with the renderer isolated", () => {
    const win = createWindow();
    expect(win).toBeDefined();
    const options = BrowserWindow.mock.calls[0][0] as {
      width: number;
      height: number;
      webPreferences: {
        preload: string;
        contextIsolation: boolean;
        nodeIntegration: boolean;
        spellcheck: boolean;
      };
    };
    expect(options.width).toBeGreaterThanOrEqual(800);
    expect(options.height).toBeGreaterThanOrEqual(600);
    expect(options.webPreferences.preload).toContain("preload");
    expect(options.webPreferences.contextIsolation).toBe(true);
    expect(options.webPreferences.nodeIntegration).toBe(false);
    expect(options.webPreferences.spellcheck).toBe(false);
  });

  it("turns off Electron's session spellchecker before opening a window", () => {
    onAppReady();
    expect(session.defaultSession.setSpellCheckerEnabled).toHaveBeenCalledWith(false);
  });

  it("loads the vite dev server when it is running", async () => {
    process.env.VITE_DEV_SERVER_URL = "http://localhost:3000";
    const win = createWindow() as BrowserWindowType;
    await vi.waitFor(() => expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(0));
    expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe(
      "http://localhost:3000",
    );
  });

  it("loads the backend's editor shell rather than a local file", async () => {
    const win = createWindow() as BrowserWindowType;
    await vi.waitFor(() =>
      expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(0),
    );
    expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe(
      "http://localhost:8000/editor/",
    );
  });

  it("loads the shell from a configured API origin", async () => {
    process.env.DOCKB_API_ORIGIN = "http://dockb.test:9000";
    const win = createWindow() as BrowserWindowType;
    await vi.waitFor(() =>
      expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls.length).toBeGreaterThan(0),
    );
    expect((win.loadURL as ReturnType<typeof vi.fn>).mock.calls[0][0]).toBe(
      "http://dockb.test:9000/editor/",
    );
  });

  /** Whether the window that createWindow opens lets *event* take its page to *url*. */
  function allows(event: "will-navigate" | "will-redirect", url: string): boolean {
    const { webContents } = createWindow() as unknown as { webContents: { on: ReturnType<typeof vi.fn> } };
    const listeners = webContents.on.mock.calls.filter(([name]) => name === event);
    expect(listeners).toHaveLength(1);
    const preventDefault = vi.fn();
    listeners[0][1]({ url, preventDefault });
    return preventDefault.mock.calls.length === 0;
  }

  describe.each(["will-navigate", "will-redirect"] as const)("%s", (event) => {
    it("keeps the window on the editor's own origin", () => {
      expect(allows(event, "http://localhost:8000/editor/?document=d1")).toBe(true);
      expect(allows(event, "https://example.com/")).toBe(false);
    });

    it.each([
      "https://localhost:8000/editor/",
      "http://localhost:9000/editor/",
      "http://localhost.example.com:8000/editor/",
      "http://localhost:8000.example.com/editor/",
      "http://localhost:8000@example.com/editor/",
      "file:///etc/passwd",
      "data:text/html,hello",
      "about:blank",
    ])("refuses %s", (url) => {
      expect(allows(event, url)).toBe(false);
    });

    it("follows the configured origin", () => {
      process.env.DOCKB_API_ORIGIN = "https://dockb.test";
      expect(allows(event, "https://dockb.test/editor/")).toBe(true);
      expect(allows(event, "http://localhost:8000/editor/")).toBe(false);
    });

    it("follows the vite dev server when it is running", () => {
      process.env.VITE_DEV_SERVER_URL = "http://localhost:3000";
      expect(allows(event, "http://localhost:3000/")).toBe(true);
      expect(allows(event, "http://localhost:8000/editor/")).toBe(false);
    });
  });

  it("opens no second window, even for the editor's own pages", () => {
    const { webContents } = createWindow() as unknown as {
      webContents: { setWindowOpenHandler: ReturnType<typeof vi.fn> };
    };
    const handler = webContents.setWindowOpenHandler.mock.calls[0][0];
    expect(handler({ url: "http://localhost:8000/editor/" })).toEqual({ action: "deny" });
    expect(handler({ url: "https://example.com/" })).toEqual({ action: "deny" });
  });

  it("removes the default application menu so the in-window menubar stands alone", () => {
    onAppReady();
    expect(Menu.setApplicationMenu).toHaveBeenCalledWith(null);
  });

  it("registers the file cache handlers before creating the window", () => {
    onAppReady();
    for (const channel of [
      "cache-choose-directory",
      "cache-set-root",
      "cache-read",
      "cache-write",
      "cache-delete",
      "cache-rename",
      "cache-move-directory",
      "cache-list",
    ]) {
      expect(ipcMain.handle).toHaveBeenCalledWith(channel, expect.any(Function));
    }
  });
});

describe("editorUrl", () => {
  it("defaults to the loopback backend", () => {
    expect(editorUrl({})).toBe("http://localhost:8000/editor/");
  });

  it("honours a configured origin", () => {
    expect(editorUrl({ DOCKB_API_ORIGIN: "http://dockb.test:9000" })).toBe(
      "http://dockb.test:9000/editor/",
    );
  });

  it("does not double the slash when the origin has a trailing one", () => {
    expect(editorUrl({ DOCKB_API_ORIGIN: "http://dockb.test:9000/" })).toBe(
      "http://dockb.test:9000/editor/",
    );
  });

  it("ignores an empty origin rather than producing a relative url", () => {
    expect(editorUrl({ DOCKB_API_ORIGIN: "" })).toBe("http://localhost:8000/editor/");
  });
});