import { describe, expect, it } from "vitest";
import { ChapterViewStore, type ChapterView } from "../src/renderer/state/chapterViewStore";

function memoryStorage(): Storage {
  const items = new Map<string, string>();
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => void items.set(key, value),
    removeItem: (key: string) => void items.delete(key),
    clear: () => items.clear(),
    key: (index: number) => Array.from(items.keys())[index] ?? null,
    get length() {
      return items.size;
    },
  };
}

function view(offset = 3): ChapterView {
  return {
    anchor: { paragraph_id: "p1", offset },
    head: { paragraph_id: "p2", offset: offset + 1 },
    scroll: { paragraph_id: "p1", pixels: 12 },
    fraction: 0.25,
  };
}

describe("ChapterViewStore", () => {
  it("answers the view last set for a chapter", () => {
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
    store.set("c1", view());
    expect(store.get("c1")).toEqual(view());
  });

  it("answers null for a chapter it has no view of", () => {
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
    expect(store.get("c1")).toBeNull();
  });

  it("keeps views across store instances on the same storage", () => {
    const storage = memoryStorage();
    new ChapterViewStore({ storage, user: "u1" }).set("c1", view());
    expect(new ChapterViewStore({ storage, user: "u1" }).get("c1")).toEqual(view());
  });

  it("keeps each user's views apart", () => {
    const storage = memoryStorage();
    new ChapterViewStore({ storage, user: "u1" }).set("c1", view());
    expect(new ChapterViewStore({ storage, user: "u2" }).get("c1")).toBeNull();
  });

  it("forgets a removed chapter", () => {
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
    store.set("c1", view());
    store.remove("c1");
    expect(store.get("c1")).toBeNull();
  });

  it("drops the least recently set views past its limit", () => {
    let clock = 0;
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1", limit: 2, now: () => ++clock });
    store.set("c1", view(1));
    store.set("c2", view(2));
    store.set("c1", view(3));
    store.set("c3", view(4));
    expect(store.get("c2")).toBeNull();
    expect(store.get("c1")).toEqual(view(3));
    expect(store.get("c3")).toEqual(view(4));
  });

  it("treats unreadable stored text as no views", () => {
    const storage = memoryStorage();
    storage.setItem("dockb.chapterViews.u1", "{not json");
    const store = new ChapterViewStore({ storage, user: "u1" });
    expect(store.get("c1")).toBeNull();
    store.set("c1", view());
    expect(store.get("c1")).toEqual(view());
  });

  it("answers the chapter last opened in each document", () => {
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
    store.setLastChapter("d1", "c1");
    store.setLastChapter("d2", "c7");
    store.setLastChapter("d1", "c2");
    expect(store.lastChapter("d1")).toBe("c2");
    expect(store.lastChapter("d2")).toBe("c7");
    expect(store.lastChapter("d3")).toBeNull();
  });

  it("keeps the last opened chapter per user across store instances", () => {
    const storage = memoryStorage();
    new ChapterViewStore({ storage, user: "u1" }).setLastChapter("d1", "c1");
    expect(new ChapterViewStore({ storage, user: "u1" }).lastChapter("d1")).toBe("c1");
    expect(new ChapterViewStore({ storage, user: "u2" }).lastChapter("d1")).toBeNull();
  });

  it("forgets a removed chapter as the last opened one", () => {
    const store = new ChapterViewStore({ storage: memoryStorage(), user: "u1" });
    store.setLastChapter("d1", "c1");
    store.setLastChapter("d2", "c2");
    store.remove("c1");
    expect(store.lastChapter("d1")).toBeNull();
    expect(store.lastChapter("d2")).toBe("c2");
  });

  it("answers no last chapter when the stored value is not readable", () => {
    const storage = memoryStorage();
    storage.setItem("dockb.lastChapters.u1", "not json");
    expect(new ChapterViewStore({ storage, user: "u1" }).lastChapter("d1")).toBeNull();
  });
});
