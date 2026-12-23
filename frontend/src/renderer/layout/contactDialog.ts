import type { ApiClient } from "../api/client";
import type { ContactDetails } from "../api/exportTypes";
import { errorText } from "../api/errorText";
import { labelled, textInput } from "./formFields";
import { openOverlay } from "./overlay";

export interface ContactDialogOptions {
  api: Pick<ApiClient, "getContactDetails" | "setContactDetails">;
}

/**
 * The writer's own details for title pages. Done saves them straight away, so
 * cancelling the Settings dialog underneath does not undo them. They cannot be
 * saved before they have loaded, because that would replace them with blanks.
 */
export function openContactDialog(options: ContactDialogOptions): void {
  const overlay = openOverlay({
    title: "Contact details",
    buttons: [
      { label: "Cancel", testId: "contact-cancel" },
      { label: "Done", testId: "contact-done", primary: true, disabled: true },
    ],
  });
  const done = overlay.buttons["contact-done"];
  const legalName = textInput("contact-legal-name", "");
  const address = document.createElement("textarea");
  address.className = "modal-input";
  address.dataset.testid = "contact-address";
  address.rows = 4;
  const email = textInput("contact-email", "");
  const phone = textInput("contact-phone", "");
  const explanation = document.createElement("p");
  explanation.className = "modal-note";
  explanation.textContent = "Shown on the title page of an exported manuscript.";
  const problem = document.createElement("div");
  problem.className = "modal-warning";
  problem.dataset.testid = "contact-problem";
  problem.hidden = true;
  overlay.body.append(
    explanation,
    labelled("Legal name", legalName),
    labelled("Address", address),
    labelled("Email", email),
    labelled("Phone", phone),
    problem,
  );

  const showProblem = (what: string, error: unknown): void => {
    problem.textContent = `${what}: ${errorText(error)}`;
    problem.hidden = false;
  };
  const show = (contact: ContactDetails): void => {
    legalName.value = contact.legal_name;
    address.value = contact.address;
    email.value = contact.email;
    phone.value = contact.phone;
    done.disabled = false;
    legalName.focus();
  };
  const save = async (): Promise<void> => {
    done.disabled = true;
    try {
      await options.api.setContactDetails({
        legal_name: legalName.value,
        address: address.value,
        email: email.value,
        phone: phone.value,
      });
      overlay.close();
    } catch (error) {
      done.disabled = false;
      showProblem("Could not save your contact details", error);
    }
  };

  overlay.buttons["contact-cancel"].addEventListener("click", () => overlay.close());
  done.addEventListener("click", () => void save());
  void options.api.getContactDetails().then(show, (error) => showProblem("Could not load your contact details", error));
}
