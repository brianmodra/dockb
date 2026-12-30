import type { DialogueQuotes, EditorFont, NarrativePerspective, TwoFactorMethod } from "../api/types";

export interface ModalButton {
  label: string;
  value: string;
  primary?: boolean;
}

export interface PromptResult {
  value: string | null;
  input: string;
}

export interface ModalOptions {
  title: string;
  body: Node | string;
  buttons: ModalButton[];
}

/** The backdrop every modal sits on. Shared so the auth dialogs match the rest. */
export function makeOverlay(): HTMLElement {
  const overlay = document.createElement("div");
  overlay.className = "modal-overlay";
  overlay.dataset.testid = "modal";
  return overlay;
}

export function makeTitle(title: string): HTMLElement {
  const el = document.createElement("h2");
  el.className = "modal-title";
  el.dataset.testid = "modal-title";
  el.textContent = title;
  return el;
}

export function makeBody(body: Node | string): HTMLElement {
  const el = document.createElement("div");
  el.className = "modal-body";
  el.dataset.testid = "modal-body";
  if (typeof body === "string") {
    el.textContent = body;
  } else {
    el.append(body);
  }
  return el;
}

export function openModal(options: ModalOptions): Promise<string> {
  return new Promise((resolve) => {
    const overlay = makeOverlay();
    const dialog = document.createElement("div");
    dialog.className = "modal-dialog";
    dialog.append(makeTitle(options.title), makeBody(options.body));

    const buttons = document.createElement("div");
    buttons.className = "modal-buttons";
    for (const buttonSpec of options.buttons) {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "modal-button";
      if (buttonSpec.primary) {
        button.classList.add("is-primary");
      }
      button.dataset.testid = "modal-button";
      button.textContent = buttonSpec.label;
      button.addEventListener("click", () => {
        overlay.remove();
        resolve(buttonSpec.value);
      });
      buttons.append(button);
    }
    dialog.append(buttons);
    overlay.append(dialog);
    document.body.append(overlay);
  });
}

export function confirmModal(options: {
  title: string;
  message: string;
  confirmLabel: string;
  cancelLabel?: string;
}): Promise<boolean> {
  return openModal({
    title: options.title,
    body: options.message,
    buttons: [
      { label: options.cancelLabel ?? "Cancel", value: "cancel" },
      { label: options.confirmLabel, value: "confirm", primary: true },
    ],
  }).then((value) => value === "confirm");
}

export interface ConfirmCheckboxResult {
  confirmed: boolean;
  checked: boolean;
}

/**
 * A confirm whose message carries one checkbox.
 *
 * The checkbox is read when a button is clicked, so the answer carries both
 * whether the user confirmed and what they had ticked at that moment.
 */
export function confirmCheckboxModal(options: {
  title: string;
  message: string;
  checkboxLabel: string;
  checkboxTestId: string;
  confirmLabel: string;
}): Promise<ConfirmCheckboxResult> {
  const body = document.createElement("div");
  body.append(document.createTextNode(options.message));
  const label = document.createElement("label");
  label.className = "modal-field-label";
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.dataset.testid = options.checkboxTestId;
  label.append(checkbox, document.createTextNode(options.checkboxLabel));
  body.append(label);
  return openModal({
    title: options.title,
    body,
    buttons: [
      { label: "Cancel", value: "cancel" },
      { label: options.confirmLabel, value: "confirm", primary: true },
    ],
  }).then((value) => ({ confirmed: value === "confirm", checked: checkbox.checked }));
}

export interface EditDocumentResult {
  title: string;
  author: string;
  narrative_perspective: string;
  nightly_attribution: boolean;
  nightly_pov_analysis: boolean;
  nightly_passage_index: boolean;
  nightly_voice_analysis: boolean;
  pov_suggestions: boolean;
  dialogue_quotes: DialogueQuotes;
  /** Empty follows the author. */
  header_name: string;
}

const EDITOR_FONT_LABELS: Array<[EditorFont, string]> = [
  ["courier", "Courier"],
  ["andrea-typed", "Andrea Typed"],
  ["victoria", "Victoria"],
  ["splendid", "Splendid"],
  ["monospace", "Monospace"],
  ["jmh-typewriter", "JMH Typewriter"],
  ["alte-haas-grotesk", "Alte Haas Grotesk"],
  ["liberation-sans", "Liberation Sans"],
  ["latin-modern-sans", "Latin Modern Sans"],
];

const TYPICAL_FONT_SIZES = [10, 12, 14, 16, 18, 20, 24, 28, 32, 36];

export interface UserSettings {
  rawMarkdownEnabled: boolean;
  /** HH:MM: when the server may start the writer's waiting AI work each day. */
  afterHoursStart: string;
  /** The font WYSIWYG text is shown in. */
  editorFont: EditorFont;
  /** The size of the editor's text, in pixels. */
  editorFontSize: number;
  /** The kind of quote a new document puts its dialogue in. */
  newDocumentQuotes: DialogueQuotes;
}

export interface UserSettingsOptions {
  /** The account's two-factor method, or null when it has none. */
  twoFactorMethod?: Promise<TwoFactorMethod | null>;
  /** Removes two-factor and answers whether it was removed. */
  onRemoveTwoFactor?: (method: TwoFactorMethod) => Promise<boolean>;
  /** Whether the server is out of reach, which disables the settings only the server uses. */
  offline?: boolean;
  /** Opens the writer's contact details, which are saved on their own; without it there is no button. */
  onContactDetails?: () => void;
}

/**
 * The user's settings modal: a checkbox, "Enable raw markdown mode", a time, "Run AI work
 * after", a choice of "Editor font", an "Editor font size", and the quotes "New documents use",
 * that start at *initial* and answer the new values on Done. A cleared time answers the one it started with. A starting size that is
 * not a typical one is offered too, so that pressing Done does not change it.
 *
 * Once the account's two-factor method is known to be set, it also offers a
 * button that removes it. The removal takes effect on the server straight away,
 * so Cancel does not undo it.
 */
export function userSettingsModal(initial: UserSettings, options: UserSettingsOptions = {}): Promise<UserSettings | null> {
  return new Promise((resolve) => {
    const overlay = makeOverlay();
    const dialog = document.createElement("div");
    dialog.className = "modal-dialog";

    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.dataset.testid = "raw-markdown-checkbox";
    checkbox.checked = initial.rawMarkdownEnabled;

    const fieldLabel = document.createElement("label");
    fieldLabel.className = "modal-field-label";
    fieldLabel.append(checkbox, document.createTextNode("Enable raw markdown mode"));

    const afterHoursStart = document.createElement("input");
    afterHoursStart.type = "time";
    afterHoursStart.dataset.testid = "after-hours-start";
    afterHoursStart.value = initial.afterHoursStart;

    const afterHoursLabel = document.createElement("label");
    afterHoursLabel.className = "modal-field-label";
    afterHoursLabel.append(document.createTextNode("Run AI work after "), afterHoursStart);

    const editorFont = document.createElement("select");
    editorFont.className = "modal-input";
    editorFont.dataset.testid = "editor-font";
    editorFont.append(...EDITOR_FONT_LABELS.map(([font, text]) => new Option(text, font)));
    editorFont.value = initial.editorFont;

    const editorFontLabel = document.createElement("label");
    editorFontLabel.className = "modal-field-label";
    editorFontLabel.append(document.createTextNode("Editor font"), editorFont);

    const offeredFontSizes = [...new Set([...TYPICAL_FONT_SIZES, initial.editorFontSize])].sort((a, b) => a - b);
    const editorFontSize = document.createElement("select");
    editorFontSize.className = "modal-input";
    editorFontSize.dataset.testid = "editor-font-size";
    editorFontSize.append(...offeredFontSizes.map((pixels) => new Option(String(pixels), String(pixels))));
    editorFontSize.value = String(initial.editorFontSize);

    const editorFontSizeLabel = document.createElement("label");
    editorFontSizeLabel.className = "modal-field-label";
    editorFontSizeLabel.append(document.createTextNode("Editor font size (pixels)"), editorFontSize);

    const newDocumentQuotes = dialogueQuotesSelect("new-document-quotes", initial.newDocumentQuotes);
    newDocumentQuotes.disabled = options.offline === true;
    const newDocumentQuotesLabel = document.createElement("label");
    newDocumentQuotesLabel.className = "modal-field-label";
    newDocumentQuotesLabel.append(document.createTextNode("New documents use"), newDocumentQuotes);

    const body = document.createElement("div");
    body.className = "modal-fields";
    body.append(fieldLabel, afterHoursLabel, editorFontLabel, editorFontSizeLabel, newDocumentQuotesLabel);
    if (options.onContactDetails) {
      body.append(contactDetailsButton(options.onContactDetails, options.offline === true));
    }
    const { twoFactorMethod, onRemoveTwoFactor } = options;
    if (twoFactorMethod && onRemoveTwoFactor) {
      void twoFactorMethod.then(
        (method) => {
          if (method) {
            body.append(removeTwoFactorButton(method, onRemoveTwoFactor));
          }
        },
        () => undefined,
      );
    }

    const done = document.createElement("button");
    done.type = "button";
    done.className = "modal-button is-primary";
    done.dataset.testid = "modal-button";
    done.textContent = "Done";

    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "modal-button";
    cancel.dataset.testid = "modal-button";
    cancel.textContent = "Cancel";

    dialog.append(makeTitle("Settings"), makeBody(body));
    const buttons = document.createElement("div");
    buttons.className = "modal-buttons";
    buttons.append(cancel, done);
    dialog.append(buttons);

    const close = (value: UserSettings | null): void => {
      overlay.remove();
      resolve(value);
    };
    cancel.addEventListener("click", () => close(null));
    done.addEventListener("click", () =>
      close({
        rawMarkdownEnabled: checkbox.checked,
        afterHoursStart: afterHoursStart.value || initial.afterHoursStart,
        editorFont: editorFont.value as EditorFont,
        editorFontSize: Number(editorFontSize.value),
        newDocumentQuotes: newDocumentQuotes.value as DialogueQuotes,
      }),
    );

    overlay.append(dialog);
    document.body.append(overlay);
    queueMicrotask(() => checkbox.focus());
  });
}

function dialogueQuotesSelect(testid: string, current: DialogueQuotes): HTMLSelectElement {
  const select = document.createElement("select");
  select.className = "modal-input";
  select.dataset.testid = testid;
  select.append(new Option("Double quotes", "double"), new Option("Single quotes", "single"));
  select.value = current;
  return select;
}

function contactDetailsButton(onContactDetails: () => void, offline: boolean): HTMLElement {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "modal-button";
  button.dataset.testid = "contact-details";
  button.textContent = "Contact details…";
  button.disabled = offline;
  button.addEventListener("click", onContactDetails);
  const row = document.createElement("div");
  row.append(button);
  return row;
}

function removeTwoFactorButton(
  method: TwoFactorMethod,
  onRemoveTwoFactor: (method: TwoFactorMethod) => Promise<boolean>,
): HTMLElement {
  const remove = document.createElement("button");
  remove.type = "button";
  remove.className = "modal-button";
  remove.dataset.testid = "remove-two-factor";
  remove.textContent = "Remove two-factor authentication";
  remove.addEventListener("click", () => {
    void onRemoveTwoFactor(method).then((removed) => {
      if (removed) {
        const off = document.createElement("p");
        off.dataset.testid = "two-factor-off";
        off.textContent = "Two-factor authentication is off.";
        remove.replaceWith(off);
      }
    });
  });
  return remove;
}

export interface EditDocumentOptions {
  title: string;
  author: string;
  narrative_perspective?: string;
  nightly_attribution?: boolean;
  nightly_pov_analysis?: boolean;
  nightly_passage_index?: boolean;
  nightly_voice_analysis?: boolean;
  pov_suggestions?: boolean;
  dialogue_quotes?: DialogueQuotes;
  header_name?: string;
  perspectives?: NarrativePerspective[];
}

function labelledCheckbox(testid: string, text: string, checked: boolean): { label: HTMLLabelElement; checkbox: HTMLInputElement } {
  const checkbox = document.createElement("input");
  checkbox.type = "checkbox";
  checkbox.dataset.testid = testid;
  checkbox.checked = checked;
  const label = document.createElement("label");
  label.className = "modal-field-label";
  label.append(checkbox, document.createTextNode(text));
  return { label, checkbox };
}

function confirmDialogueQuotesChange(): Promise<boolean> {
  return confirmModal({
    title: "Change the dialogue quotes?",
    message:
      "The document's dialogue will be found again. Speakers the AI found are lost for text that is no longer dialogue. Speakers you chose yourself are kept.",
    confirmLabel: "Change",
  });
}

export function editDocumentModal(options: EditDocumentOptions): Promise<EditDocumentResult | null> {
  return new Promise((resolve) => {
    const overlay = makeOverlay();
    const dialog = document.createElement("div");
    dialog.className = "modal-dialog";

    const titleInput = document.createElement("input");
    titleInput.className = "modal-input";
    titleInput.dataset.testid = "modal-input-title";
    titleInput.type = "text";
    titleInput.value = options.title;

    const authorInput = document.createElement("input");
    authorInput.className = "modal-input";
    authorInput.dataset.testid = "modal-input-author";
    authorInput.type = "text";
    authorInput.value = options.author;

    const titleLabel = document.createElement("label");
    titleLabel.className = "modal-field-label";
    titleLabel.textContent = "Title";
    titleLabel.append(titleInput);

    const authorLabel = document.createElement("label");
    authorLabel.className = "modal-field-label";
    authorLabel.textContent = "Author (byline)";
    authorLabel.append(authorInput);

    const headerNameInput = document.createElement("input");
    headerNameInput.className = "modal-input";
    headerNameInput.dataset.testid = "modal-input-header-name";
    headerNameInput.type = "text";
    headerNameInput.value = options.header_name ?? "";
    const showDefaultHeaderName = (): void => {
      headerNameInput.placeholder = authorInput.value.trim().split(/\s+/).pop() ?? "";
    };
    showDefaultHeaderName();
    authorInput.addEventListener("input", showDefaultHeaderName);
    const headerNameLabel = document.createElement("label");
    headerNameLabel.className = "modal-field-label";
    headerNameLabel.textContent = "Name in the running header of an export";
    headerNameLabel.append(headerNameInput);

    const perspectiveSelect = document.createElement("select");
    perspectiveSelect.className = "modal-input";
    perspectiveSelect.dataset.testid = "modal-select-narrative-perspective";
    const perspectiveOptions = [
      { code: "", label: "None" },
      ...(options.perspectives ?? []),
    ];
    for (const perspective of perspectiveOptions) {
      const option = document.createElement("option");
      option.value = perspective.code;
      option.textContent = perspective.label;
      option.dataset.testid = "modal-option-narrative-perspective";
      perspectiveSelect.append(option);
    }
    perspectiveSelect.value = options.narrative_perspective ?? "";

    const perspectiveLabel = document.createElement("label");
    perspectiveLabel.className = "modal-field-label";
    perspectiveLabel.textContent = "Narrative perspective";
    perspectiveLabel.append(perspectiveSelect);

    const nightlyAttribution = labelledCheckbox(
      "nightly-attribution-checkbox",
      "Identify characters and speakers with AI in saved chapters every night",
      options.nightly_attribution ?? false,
    );
    const nightlyPov = labelledCheckbox(
      "nightly-pov-checkbox",
      "Analyse the point of view of saved chapters every night",
      options.nightly_pov_analysis ?? false,
    );
    const povSuggestions = labelledCheckbox(
      "pov-suggestions-checkbox",
      "Allow the LLM to reply with suggestions",
      options.pov_suggestions ?? false,
    );
    const nightlyPassages = labelledCheckbox(
      "nightly-passages-checkbox",
      "Index the book every night so that the assistant can find passages by meaning",
      options.nightly_passage_index ?? false,
    );
    const nightlyVoices = labelledCheckbox(
      "nightly-voices-checkbox",
      "Analyse new and changed dialogue every night, for characters whose voice was analysed before",
      options.nightly_voice_analysis ?? false,
    );

    const body = document.createElement("div");
    body.className = "modal-fields";
    const initialQuotes = options.dialogue_quotes ?? "double";
    const dialogueQuotes = dialogueQuotesSelect("document-dialogue-quotes", initialQuotes);
    const dialogueQuotesLabel = document.createElement("label");
    dialogueQuotesLabel.className = "modal-field-label";
    dialogueQuotesLabel.append(document.createTextNode("Dialogue uses"), dialogueQuotes);

    body.append(
      titleLabel,
      authorLabel,
      headerNameLabel,
      perspectiveLabel,
      dialogueQuotesLabel,
      nightlyAttribution.label,
      nightlyPov.label,
      povSuggestions.label,
      nightlyPassages.label,
      nightlyVoices.label,
    );

    const save = document.createElement("button");
    save.type = "button";
    save.className = "modal-button is-primary";
    save.dataset.testid = "modal-button";
    save.textContent = "Save";
    save.disabled = titleInput.value.trim() === "";
    titleInput.addEventListener("input", () => {
      save.disabled = titleInput.value.trim() === "";
    });

    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "modal-button";
    cancel.dataset.testid = "modal-button";
    cancel.textContent = "Cancel";

    dialog.append(makeTitle("Edit document"), makeBody(body));
    const buttons = document.createElement("div");
    buttons.className = "modal-buttons";
    buttons.append(cancel, save);
    dialog.append(buttons);

    cancel.addEventListener("click", () => {
      overlay.remove();
      resolve(null);
    });
    const close = (): void => {
      overlay.remove();
      resolve({
        title: titleInput.value,
        author: authorInput.value,
        narrative_perspective: perspectiveSelect.value,
        nightly_attribution: nightlyAttribution.checkbox.checked,
        nightly_pov_analysis: nightlyPov.checkbox.checked,
        nightly_passage_index: nightlyPassages.checkbox.checked,
        nightly_voice_analysis: nightlyVoices.checkbox.checked,
        pov_suggestions: povSuggestions.checkbox.checked,
        dialogue_quotes: dialogueQuotes.value as DialogueQuotes,
        header_name: headerNameInput.value.trim(),
      });
    };
    save.addEventListener("click", () => {
      if (save.disabled) {
        return;
      }
      if (dialogueQuotes.value === initialQuotes) {
        close();
        return;
      }
      void confirmDialogueQuotesChange().then((confirmed) => {
        if (confirmed) {
          close();
        }
      });
    });

    overlay.append(dialog);
    document.body.append(overlay);

    queueMicrotask(() => titleInput.select());
  });
}

export interface PovModalResult {
  value: "confirm" | null;
  input: string;
}

/**
 * A name prompt that can come back with a warning line.
 *
 * The POV flow asks, learns the typed name matches nothing, and asks again —
 * same modal, the warning printed between the field and the buttons, and the
 * input carrying the suggested name.
 */
export function povModal(options: {
  title: string;
  label: string;
  initial?: string;
  confirmLabel: string;
  warning?: string;
}): Promise<PovModalResult> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.className = "modal-input";
    input.dataset.testid = "pov-input";
    input.type = "text";
    input.value = options.initial ?? "";

    const fieldLabel = document.createElement("label");
    fieldLabel.className = "modal-field-label";
    fieldLabel.textContent = options.label;
    fieldLabel.append(input);

    const body = document.createElement("div");
    body.append(fieldLabel);
    if (options.warning) {
      const warning = document.createElement("div");
      warning.className = "modal-warning";
      warning.dataset.testid = "pov-warning";
      warning.textContent = options.warning;
      body.append(warning);
    }

    openModal({
      title: options.title,
      body,
      buttons: [
        { label: "Cancel", value: "cancel" },
        { label: options.confirmLabel, value: "confirm", primary: true },
      ],
    }).then((value) => resolve({ value: value === "confirm" ? "confirm" : null, input: input.value }));

    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") {
        event.preventDefault();
        const buttons = Array.from(document.querySelectorAll<HTMLElement>("[data-testid='modal-button']"));
        buttons.find((button) => button.textContent === options.confirmLabel)?.click();
      }
    });

    queueMicrotask(() => input.focus());
  });
}

/** A single OK button carrying bad news the writer must see. */
export function warningModal(title: string, message: string): Promise<void> {
  return openModal({
    title,
    body: message,
    buttons: [{ label: "OK", value: "ok", primary: true }],
  }).then(() => undefined);
}

export function promptModal(options: {
  title: string;
  label: string;
  initial?: string;
  confirmLabel: string;
  cancelLabel?: string;
}): Promise<PromptResult> {
  return new Promise((resolve) => {
    const input = document.createElement("input");
    input.className = "modal-input";
    input.dataset.testid = "modal-input";
    input.type = "text";
    input.value = options.initial ?? "";

    const fieldLabel = document.createElement("label");
    fieldLabel.className = "modal-field-label";
    fieldLabel.textContent = options.label;
    fieldLabel.append(input);

    openModal({
      title: options.title,
      body: fieldLabel,
      buttons: [
        { label: options.cancelLabel ?? "Cancel", value: "cancel" },
        { label: options.confirmLabel, value: "confirm", primary: true },
      ],
    }).then((value) =>
      resolve(value === "confirm" ? { value, input: input.value } : { value: null, input: input.value }),
    );

    queueMicrotask(() => input.focus());
  });
}