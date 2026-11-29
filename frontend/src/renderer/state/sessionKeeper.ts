/** How close to expiry the writer's activity renews the session. */
const RENEWAL_WINDOW_MS = 5 * 60 * 1000;

const ACTIVITY_EVENTS = ["keydown", "pointerdown", "wheel"] as const;

export interface SessionKeeperOptions {
  /** Renews the session and answers its new lifetime in seconds. */
  refresh: () => Promise<number>;
  /** Where the writer's activity is heard; the window by default. */
  target?: EventTarget;
}

/**
 * Keeps a session open while the writer is using the editor.
 *
 * The session cookie expires an hour after it was issued. In the last five minutes of
 * that hour, the writer's first key press, click or scroll renews it; a writer who does
 * nothing in that time is left to expire, and their next request is refused with a 401
 * that brings back the sign-in dialog.
 */
export class SessionKeeper {
  private readonly refresh: () => Promise<number>;
  private readonly target: EventTarget;
  private windowTimer: ReturnType<typeof setTimeout> | null = null;
  private expiresAt = 0;
  private renewing = false;
  private readonly onActivity = (): void => {
    if (Date.now() >= this.expiresAt) {
      this.detach();
      return;
    }
    this.detach();
    void this.renew();
  };

  constructor(options: SessionKeeperOptions) {
    this.refresh = options.refresh;
    this.target = options.target ?? window;
  }

  /** Watch a session that expires in *expiresInSeconds*. */
  start(expiresInSeconds: number): void {
    this.stop();
    this.expiresAt = Date.now() + expiresInSeconds * 1000;
    const untilWindow = Math.max(0, this.expiresAt - RENEWAL_WINDOW_MS - Date.now());
    this.windowTimer = setTimeout(() => {
      this.windowTimer = null;
      this.attach();
    }, untilWindow);
  }

  stop(): void {
    if (this.windowTimer !== null) {
      clearTimeout(this.windowTimer);
      this.windowTimer = null;
    }
    this.detach();
  }

  private async renew(): Promise<void> {
    if (this.renewing) {
      return;
    }
    this.renewing = true;
    try {
      this.start(await this.refresh());
    } catch {
      // A failed renewal leaves the session to expire; the next refused request brings
      // back the sign-in dialog.
    } finally {
      this.renewing = false;
    }
  }

  private attach(): void {
    for (const type of ACTIVITY_EVENTS) {
      this.target.addEventListener(type, this.onActivity);
    }
  }

  private detach(): void {
    for (const type of ACTIVITY_EVENTS) {
      this.target.removeEventListener(type, this.onActivity);
    }
  }
}
