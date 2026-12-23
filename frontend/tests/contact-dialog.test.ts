import { afterEach, describe, expect, it, vi } from "vitest";

import type { ContactDetails } from "../src/renderer/api/exportTypes";
import { openContactDialog } from "../src/renderer/layout/contactDialog";
import { editDocumentModal, userSettingsModal, type UserSettings } from "../src/renderer/layout/modals";
import { byTestId, type } from "./export-fixtures";

const CONTACT: ContactDetails = { legal_name: "Ann Berg", address: "1 Road\nTown", email: "ann@example.com", phone: "555" };
const SETTINGS: UserSettings = {
  rawMarkdownEnabled: false,
  afterHoursStart: "22:00",
  editorFont: "victoria",
  editorFontSize: 18,
  newDocumentQuotes: "double",
};

afterEach(() => document.body.replaceChildren());

function makeApi() {
  return {
    getContactDetails: vi.fn(async () => CONTACT),
    setContactDetails: vi.fn(async (contact: ContactDetails) => contact),
  };
}

const isOpen = (): boolean => document.querySelector("[data-testid='contact-done']") !== null;

describe("contact details dialog", () => {
  it("shows the stored details and saves them on Done", async () => {
    const api = makeApi();
    openContactDialog({ api });
    await vi.waitFor(() => expect(byTestId<HTMLInputElement>("contact-legal-name").value).toBe("Ann Berg"));
    expect(byTestId<HTMLTextAreaElement>("contact-address").value).toBe("1 Road\nTown");
    type("contact-phone", "777");
    byTestId("contact-done").click();
    await vi.waitFor(() => expect(isOpen()).toBe(false));
    expect(api.setContactDetails).toHaveBeenCalledWith({ ...CONTACT, phone: "777" });
  });

  it("saves nothing on Cancel", async () => {
    const api = makeApi();
    openContactDialog({ api });
    byTestId("contact-cancel").click();
    expect(isOpen()).toBe(false);
    expect(api.setContactDetails).not.toHaveBeenCalled();
  });

  it("cannot replace details it could not load", async () => {
    const api = makeApi();
    api.getContactDetails.mockRejectedValue(new Error("no connection"));
    openContactDialog({ api });
    await vi.waitFor(() => expect(byTestId("contact-problem").hidden).toBe(false));
    expect(byTestId<HTMLButtonElement>("contact-done").disabled).toBe(true);
  });

  it("stays open with what was typed when saving fails", async () => {
    const api = makeApi();
    api.setContactDetails.mockRejectedValue(new Error("no connection"));
    openContactDialog({ api });
    await vi.waitFor(() => expect(byTestId<HTMLButtonElement>("contact-done").disabled).toBe(false));
    type("contact-phone", "777");
    byTestId("contact-done").click();
    await vi.waitFor(() =>
      expect(byTestId("contact-problem").textContent).toBe("Could not save your contact details: no connection"),
    );
    expect(byTestId<HTMLInputElement>("contact-phone").value).toBe("777");
  });
});

describe("contact details in the user's settings", () => {
  it("opens from a button that is off when offline", () => {
    const onContactDetails = vi.fn();
    void userSettingsModal(SETTINGS, { onContactDetails });
    byTestId("contact-details").click();
    expect(onContactDetails).toHaveBeenCalledTimes(1);
    document.body.replaceChildren();
    void userSettingsModal(SETTINGS, { onContactDetails, offline: true });
    expect(byTestId<HTMLButtonElement>("contact-details").disabled).toBe(true);
  });
});

describe("the running header's name in the document dialog", () => {
  it("suggests the last word of the author and follows it", () => {
    void editDocumentModal({ title: "Linchpin", author: "Ann van der Berg" });
    const name = byTestId<HTMLInputElement>("modal-input-header-name");
    expect([name.value, name.placeholder]).toEqual(["", "Berg"]);
    type("modal-input-author", "Ann Lee ");
    expect(name.placeholder).toBe("Lee");
  });

  it("answers the name typed", async () => {
    const answer = editDocumentModal({ title: "Linchpin", author: "Ann van der Berg", header_name: "Berg" });
    type("modal-input-header-name", " van der Berg ");
    Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']")).pop()!.click();
    expect((await answer)?.header_name).toBe("van der Berg");
  });
});
