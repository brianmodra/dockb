import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SessionKeeper } from "../src/renderer/state/sessionKeeper";

const MINUTE = 60_000;

function press(): void {
  window.dispatchEvent(new KeyboardEvent("keydown", { key: "a" }));
}

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
});

describe("SessionKeeper", () => {
  it("refreshes when the user is active in the last five minutes", async () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);

    vi.advanceTimersByTime(56 * MINUTE);
    press();
    await vi.runOnlyPendingTimersAsync();

    expect(refresh).toHaveBeenCalledTimes(1);
    keeper.stop();
  });

  it("does not refresh for activity before the last five minutes", async () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);

    vi.advanceTimersByTime(30 * MINUTE);
    press();
    vi.advanceTimersByTime(29 * MINUTE);

    expect(refresh).not.toHaveBeenCalled();
    keeper.stop();
  });

  it("lets an idle session expire", () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);

    vi.advanceTimersByTime(61 * MINUTE);
    press();

    expect(refresh).not.toHaveBeenCalled();
    keeper.stop();
  });

  it("keeps refreshing each new lifetime while the user stays active", async () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);

    vi.advanceTimersByTime(57 * MINUTE);
    press();
    await vi.advanceTimersByTimeAsync(0);
    vi.advanceTimersByTime(57 * MINUTE);
    press();
    await vi.advanceTimersByTimeAsync(0);

    expect(refresh).toHaveBeenCalledTimes(2);
    keeper.stop();
  });

  it("refreshes once however many events arrive in the window", async () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);

    vi.advanceTimersByTime(57 * MINUTE);
    press();
    press();
    press();
    await vi.advanceTimersByTimeAsync(0);

    expect(refresh).toHaveBeenCalledTimes(1);
    keeper.stop();
  });

  it("stops watching once stopped", () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(3600);
    keeper.stop();

    vi.advanceTimersByTime(57 * MINUTE);
    press();

    expect(refresh).not.toHaveBeenCalled();
  });

  it("refreshes straight away when a short session starts inside its last five minutes", async () => {
    const refresh = vi.fn(async () => 3600);
    const keeper = new SessionKeeper({ refresh });
    keeper.start(120);
    await vi.advanceTimersByTimeAsync(0);

    press();
    await vi.advanceTimersByTimeAsync(0);

    expect(refresh).toHaveBeenCalledTimes(1);
    keeper.stop();
  });
});
