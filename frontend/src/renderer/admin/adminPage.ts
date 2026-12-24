import type { ApiClient } from "../api/client";
import { ApiError, setUnauthorizedHandler } from "../api/http";
import type { Session } from "../api/types";
import { ensureSignedIn, signInAgain } from "../layout/signInFlow";
import { SessionKeeper } from "../state/sessionKeeper";
import { failureText, usageReportView } from "./usageReportView";

export interface AdminPageOptions {
  now?: () => Date;
  reload?: () => void;
}

/** Show the token usage page in *root*, once an administrator is signed in. */
export async function mountAdminPage(root: HTMLElement, api: ApiClient, options: AdminPageOptions = {}): Promise<void> {
  const now = options.now ?? ((): Date => new Date());
  const reload = options.reload ?? ((): void => window.location.reload());
  const keeper = new SessionKeeper({ refresh: () => api.refreshSession() });
  const header = pageHeader();
  const content = document.createElement("main");
  root.className = "admin-page";
  root.replaceChildren(header.element, content);

  const keepSession = (session: Session): void => {
    if (session.sessionExpiresIn !== undefined) {
      keeper.start(session.sessionExpiresIn);
    }
  };

  const showSignedOut = (): void => {
    keeper.stop();
    setUnauthorizedHandler(null);
    header.setUser("");
    content.replaceChildren(message("Sign in to see token usage."), button("usage-sign-in", "Sign in", signIn));
  };

  const showNotAdmin = (): void => {
    content.replaceChildren(message("Only an administrator can see token usage."));
  };

  /** Deal with a refusal that the whole page answers rather than the report: an ended session, or a lost role. */
  const dealtWith = (error: unknown): boolean => {
    if (!(error instanceof ApiError)) {
      return false;
    }
    if (error.status === 403 && error.detail === "admin_required") {
      showNotAdmin();
      return true;
    }
    return error.status === 401;
  };

  let load: () => Promise<void>;

  const showReport = async (): Promise<void> => {
    try {
      const view = usageReportView(api, await api.getUsageFilters(), { now, onFailure: dealtWith });
      content.replaceChildren(view.element);
      load = view.load;
      await load();
    } catch (error) {
      if (!dealtWith(error)) {
        content.replaceChildren(message(failureText(error)), button("usage-try-again", "Try again", showReport));
      }
    }
  };

  const signIn = async (): Promise<void> => {
    const session = await ensureSignedIn(api);
    if (session === null) {
      showSignedOut();
      return;
    }
    header.setUser(session.user.username);
    keepSession(session);

    let reauthenticating = false;
    setUnauthorizedHandler(() => {
      if (reauthenticating) {
        return;
      }
      reauthenticating = true;
      keeper.stop();
      void signInAgain(api, { currentUsername: session.user.username }).then((outcome) => {
        reauthenticating = false;
        if (outcome.kind === "same") {
          keepSession(outcome.session);
          void load();
        } else if (outcome.kind === "other") {
          reload();
        } else {
          showSignedOut();
        }
      });
    });

    if (!session.isAdmin) {
      showNotAdmin();
      return;
    }
    load = showReport;
    await load();
  };

  await signIn();
}

function pageHeader(): { element: HTMLElement; setUser: (username: string) => void } {
  const element = document.createElement("header");
  element.className = "admin-header";
  const title = document.createElement("h1");
  title.textContent = "Token usage";
  const user = document.createElement("span");
  const back = document.createElement("a");
  back.href = "./";
  back.dataset.testid = "back-to-editor";
  back.textContent = "Back to the editor";
  element.append(title, user, back);
  return {
    element,
    setUser: (username) => {
      user.textContent = username === "" ? "" : `Signed in: ${username}`;
    },
  };
}

function message(text: string): HTMLElement {
  const paragraph = document.createElement("p");
  paragraph.textContent = text;
  return paragraph;
}

function button(testid: string, label: string, onClick: () => Promise<void>): HTMLButtonElement {
  const element = document.createElement("button");
  element.type = "button";
  element.className = "btn btn--primary";
  element.dataset.testid = testid;
  element.textContent = label;
  element.addEventListener("click", () => void onClick());
  return element;
}
