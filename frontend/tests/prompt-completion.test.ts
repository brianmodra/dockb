import { describe, expect, it } from "vitest";
import { acceptCompletion, commandCompletion } from "../src/renderer/promptCompletion";

const NAMES = ["/analyse-chapter", "/alpha", "/beta", "/a1", "/a2", "/a3", "/a4"];

describe("commandCompletion", () => {
  it("offers the commands starting with the word typed after a slash at the start of the line", () => {
    const text = "/b";
    expect(commandCompletion(text, text.length, NAMES)).toEqual({ start: 0, end: 2, names: ["/beta"] });
  });

  it("offers at most five names, in the order the commands are listed", () => {
    const text = "/a";
    expect(commandCompletion(text, text.length, NAMES)?.names).toEqual([
      "/analyse-chapter",
      "/alpha",
      "/a1",
      "/a2",
      "/a3",
    ]);
  });

  it("offers every command for a bare slash", () => {
    expect(commandCompletion("/", 1, ["/x", "/y"])?.names).toEqual(["/x", "/y"]);
  });

  it("ignores case in what is typed", () => {
    expect(commandCompletion("/BE", 3, NAMES)?.names).toEqual(["/beta"]);
  });

  it("works on a line after the first, and covers the whole command word", () => {
    const text = "first line\n/alp more";
    const caret = text.indexOf(" more");
    expect(commandCompletion(text, caret, NAMES)).toEqual({ start: 11, end: 15, names: ["/alpha"] });
  });

  it("matches on what is typed before the caret and replaces the whole word", () => {
    const text = "/alpxyz";
    const completion = commandCompletion(text, 4, NAMES)!;
    expect(completion).toEqual({ start: 0, end: 7, names: ["/alpha"] });
    expect(acceptCompletion(text, completion, "/alpha")).toEqual({ text: "/alpha", caret: 6 });
  });

  it("offers nothing when the slash is not at the start of the line", () => {
    expect(commandCompletion("x /a", 4, NAMES)).toBeNull();
    expect(commandCompletion(" /a", 3, NAMES)).toBeNull();
  });

  it("offers nothing once the caret has left the command word", () => {
    const text = "/alpha x";
    expect(commandCompletion(text, text.length, NAMES)).toBeNull();
  });

  it("offers nothing when no command starts with the word", () => {
    expect(commandCompletion("/zz", 3, NAMES)).toBeNull();
  });

  it("offers nothing when the word is already a whole command name, so Enter runs it", () => {
    expect(commandCompletion("/beta", 5, NAMES)).toBeNull();
  });
});

describe("acceptCompletion", () => {
  it("puts the name in place of the typed word and the caret after it", () => {
    const text = "first\n/an rest";
    const completion = commandCompletion(text, 9, NAMES)!;
    expect(acceptCompletion(text, completion, "/analyse-chapter")).toEqual({
      text: "first\n/analyse-chapter rest",
      caret: 22,
    });
  });
});
