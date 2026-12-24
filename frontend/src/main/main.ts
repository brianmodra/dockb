import { app, BrowserWindow, Menu, session } from "electron";
import * as path from "path";
import { registerFileCache, registerOpenExternal, registerQuit } from "./ipc";

/** Where the backend serves the built editor, relative to its origin. */
const EDITOR_PATH = "/editor/";

const DEFAULT_API_ORIGIN = "http://localhost:8000";

/** The URL the window loads: the backend's editor shell.
 *
 * Loading a URL rather than a local file is what makes the renderer
 * same-origin with the API, so the SameSite=Strict session cookie is sent
 * and no CORS grant is needed.
 */
export function editorUrl(env: NodeJS.ProcessEnv = process.env): string {
  const configured = env.DOCKB_API_ORIGIN;
  const origin = (configured && configured.trim() ? configured : DEFAULT_API_ORIGIN).replace(
    /\/+$/,
    "",
  );
  return `${origin}${EDITOR_PATH}`;
}

export function createWindow(): BrowserWindow {
  const win = new BrowserWindow({
    width: 1200,
    height: 800,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  const url = process.env.VITE_DEV_SERVER_URL || editorUrl();
  keepOnOrigin(win, new URL(url).origin);
  void win.loadURL(url);
  return win;
}

/** Stop *win* from showing any page outside *origin*, because every page it shows gets the preload's file access. */
function keepOnOrigin(win: BrowserWindow, origin: string): void {
  const refuseOtherOrigins = (event: { url: string; preventDefault: () => void }): void => {
    // URL.parse answers null for an address it cannot read, which is refused too; `new URL` would throw and let it through.
    if (URL.parse(event.url)?.origin !== origin) {
      event.preventDefault();
    }
  };
  win.webContents.on("will-navigate", refuseOtherOrigins);
  win.webContents.on("will-redirect", refuseOtherOrigins);
  win.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
}

export function onAppReady(): void {
  session.defaultSession.setSpellCheckerEnabled(false);
  Menu.setApplicationMenu(null);
  registerOpenExternal();
  registerQuit();
  registerFileCache();
  createWindow();
}

app.whenReady().then(onAppReady);

app.on("activate", () => {
  if (BrowserWindow.getAllWindows().length === 0) {
    createWindow();
  }
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});