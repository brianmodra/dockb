import { afterEach, describe, expect, it } from "vitest";
import {
  CHARACTER_TEMPLATE,
  characterTitle,
  openNewChapterDialog,
  openNewCharacterDialog,
} from "../src/renderer/layout/newChapterDialog";

afterEach(() => {
  document.body.replaceChildren();
});

function button(label: string): HTMLButtonElement {
  const found = Array.from(document.querySelectorAll<HTMLButtonElement>("[data-testid='modal-button']")).find(
    (candidate) => candidate.textContent === label,
  );
  if (!found) {
    throw new Error(`no ${label} button`);
  }
  return found;
}

function field(testid: string): HTMLInputElement | HTMLSelectElement {
  const found = document.querySelector<HTMLInputElement | HTMLSelectElement>(`[data-testid='${testid}']`);
  if (!found) {
    throw new Error(`no ${testid}`);
  }
  return found;
}

async function settle(): Promise<void> {
  await new Promise((resolve) => setTimeout(resolve, 0));
}

describe("characterTitle", () => {
  it("joins first name and surname", () => {
    expect(characterTitle(" Tobi ", " Smith ")).toBe("Tobi Smith");
  });

  it("is the one name given when the other is blank", () => {
    expect(characterTitle("Tobi", "")).toBe("Tobi");
    expect(characterTitle("", "Smith")).toBe("Smith");
  });
});

describe("CHARACTER_TEMPLATE", () => {
  it("holds the six headings as separate paragraphs in order", () => {
    expect(CHARACTER_TEMPLATE.split("\n\n").filter(Boolean)).toEqual([
      "Role in Story:",
      "Physical Description:",
      "Personality:",
      "Occupation:",
      "Habits/Mannerisms:",
      "Background:",
    ]);
  });
});

describe("openNewChapterDialog", () => {
  it("answers the typed title", async () => {
    const result = openNewChapterDialog();
    (field("modal-input") as HTMLInputElement).value = "  The Storm ";
    button("Create").click();
    expect(await result).toBe("The Storm");
  });

  it("answers null on cancel", async () => {
    const result = openNewChapterDialog();
    button("Cancel").click();
    expect(await result).toBeNull();
  });

  it("asks again while the title is blank", async () => {
    const result = openNewChapterDialog();
    button("Create").click();
    await settle();
    expect(document.querySelector("[data-testid='new-chapter-warning']")?.textContent).toBe("A title is required");
    (field("modal-input") as HTMLInputElement).value = "Two";
    button("Create").click();
    expect(await result).toBe("Two");
  });
});

describe("openNewCharacterDialog", () => {
  it("answers the details, with the title from the names", async () => {
    const result = openNewCharacterDialog();
    (field("new-character-first-name") as HTMLInputElement).value = "Tobi";
    (field("new-character-surname") as HTMLInputElement).value = "Smith";
    (field("new-character-age") as HTMLInputElement).value = "32";
    (field("new-character-location") as HTMLInputElement).value = "Leeds";
    (field("new-character-gender") as HTMLSelectElement).value = "male";
    button("Create").click();
    expect(await result).toEqual({
      title: "Tobi Smith",
      first_name: "Tobi",
      surname: "Smith",
      age: 32,
      location: "Leeds",
      gender: "male",
    });
  });

  it("leaves blank age and gender unset", async () => {
    const result = openNewCharacterDialog();
    (field("new-character-first-name") as HTMLInputElement).value = "Tobi";
    button("Create").click();
    expect(await result).toEqual({
      title: "Tobi",
      first_name: "Tobi",
      surname: "",
      age: null,
      location: "",
      gender: null,
    });
  });

  it("offers blank, male and female as genders", () => {
    void openNewCharacterDialog();
    const options = Array.from((field("new-character-gender") as HTMLSelectElement).options).map((option) => option.value);
    expect(options).toEqual(["", "male", "female"]);
  });

  it("asks again, keeping what was typed, while both names are blank", async () => {
    const result = openNewCharacterDialog();
    (field("new-character-location") as HTMLInputElement).value = "Leeds";
    button("Create").click();
    await settle();
    expect(document.querySelector("[data-testid='new-chapter-warning']")?.textContent).toBe(
      "A first name or surname is required",
    );
    expect((field("new-character-location") as HTMLInputElement).value).toBe("Leeds");
    (field("new-character-surname") as HTMLInputElement).value = "Smith";
    button("Create").click();
    expect((await result)?.title).toBe("Smith");
  });

  it("asks again when the age is not a whole number", async () => {
    const result = openNewCharacterDialog();
    (field("new-character-first-name") as HTMLInputElement).value = "Tobi";
    (field("new-character-age") as HTMLInputElement).value = "-3";
    button("Create").click();
    await settle();
    expect(document.querySelector("[data-testid='new-chapter-warning']")?.textContent).toBe(
      "Age must be a whole number",
    );
    (field("new-character-age") as HTMLInputElement).value = "";
    button("Create").click();
    expect((await result)?.age).toBeNull();
  });

  it("answers null on cancel", async () => {
    const result = openNewCharacterDialog();
    button("Cancel").click();
    expect(await result).toBeNull();
  });
});
