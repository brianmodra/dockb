import type { ApiClient } from "./api/client";
import type { DockbBridge } from "./api/bridge";
import type { UtteranceRecordResponse } from "./api/types";
import { setNetworkFailureHandler, setUnauthorizedHandler } from "./api/http";
import { checkSession, signOut } from "./api/session";
import { AppLayout } from "./layout/layout";
import {
  PROOFREADING_ADD_WORD_FUNCTION,
  PROOFREADING_FIX_PAIR_FUNCTION,
  PROOFREADING_REPLACE_FUNCTION,
  SAVE_CHAPTER_FUNCTION,
  CHANGE_SPEAKER_FUNCTION,
  DIALOG_ATTRIBUTION_FUNCTION,
  parseResponseReply,
  pendingSpeakerNoteObjects,
  speakerNoteObjects,
  type ResponseObject,
  unsavedChangesObjects,
} from "./layout/responseArea";
import { selectionPopupRows } from "./layout/formatPopup";
import { choiceOfEntry, dialogAttribution, runChangeSpeaker, type SpeakerChange } from "./layout/speakerDialog";
import { ChapterPreview } from "./layout/chapterPreview";
import { EditPanel } from "./layout/editPanel";
import type { NoteSpec } from "./layout/wysiwyg";
import { analyseNamedVoice, analyseVoice, type AnalyseVoiceDeps } from "./layout/analyseVoice";
import { analyseOpenChapter } from "./layout/analyseChapter";
import { analyseCaretParagraph, ChapterPovAnalysis } from "./layout/analysePov";
import { runPromptCommand, type PromptCommand } from "./promptCommands";
import {
  povProblemMenu,
  SET_POV_IGNORED_FUNCTION,
  setPovIgnored,
  type PovIgnoreChoice,
} from "./layout/ignorePov";
import { showRememberedPov } from "./layout/rememberedPov";
import { ProofreadingController } from "./layout/proofreading";
import { LeftPanel } from "./layout/leftPanel";
import { editCharacterAttributes, ensureFrontMatterSaved } from "./layout/characterAttributes";
import { CHARACTER_TEMPLATE } from "./layout/newChapterDialog";
import { ChapterViewStore } from "./state/chapterViewStore";
import { RelatedParagraphs } from "./layout/relatedParagraphs";
import { RightPanel, type ShelfChapter } from "./layout/rightPanel";
import { openDocumentPicker, openDocumentPickerConfirm, openDeleteDocumentPicker } from "./layout/documentPicker";
import { confirmModal, editDocumentModal, openModal, userSettingsModal } from "./layout/modals";
import { LANGUAGES, openLanguageSettings } from "./layout/languageSettings";
import { openExportDialog } from "./layout/exportDialog";
import { saveFile } from "./saveFile";
import { openContactDialog } from "./layout/contactDialog";
import { openTemplatesDialog } from "./layout/templatesDialog";
import { openDictionaryDialog } from "./layout/dictionaryDialog";
import { openFileCacheModal } from "./layout/fileCacheModal";
import { openImportDialog, showImportSummaries, type ImportSelection } from "./layout/importDialog";
import { ensureSignedIn, signInAgain } from "./layout/signInFlow";
import { SessionKeeper } from "./state/sessionKeeper";
import { openPasswordResetDialog } from "./layout/passwordReset";
import { openTwoFactorRemoval } from "./layout/twoFactor";
import { AppStateController, DEFAULT_AFTER_HOURS_START, DEFAULT_DIALOGUE_QUOTES, DEFAULT_EDITOR_FONT, DEFAULT_EDITOR_FONT_SIZE } from "./state/appState";
import { Connectivity } from "./state/connectivity";
import { FileCache } from "./state/fileCache";
import { runStartup } from "./state/startup";
import { WordNotesController } from "./layout/wordNotes";
import { defaultProofreadingLanguage } from "./state/language";
import { confirmUnsaved } from "./state/quit";
import { warningModal } from "./layout/modals";
import { reportError } from "./log";
import type { ChapterListField, DialogueQuotes, DocumentAttrs, NarrativePerspective } from "./api/types";
import { DEFAULT_CHAPTER_LIST_FIELDS } from "./layout/chapterList";
import { openChapterListSettings } from "./layout/chapterListSettings";
import { WordFrequencyDialog } from "./layout/wordFrequencyDialog";

const UNSAVED_CHANGES_THRESHOLD = 30;

export interface MountShellOptions {
  api?: ApiClient;
  bridge?: DockbBridge;
  openAdminPage?: () => void;
}

/**
 * How the menu asks for a sign-out.
 *
 * `request` stays inert until boot has a session to end, so a writer who cancelled the
 * gate cannot ask the editor to log out of something it was never in.
 */
interface SignOutFlow {
  request: () => void;
}

async function sendImport(
  selection: ImportSelection,
  api: ApiClient,
  layout: AppLayout,
): Promise<void> {
  try {
    const response = await api.importDocument(selection.directoryName, selection.files, {
      singleNewlineParagraphs: selection.singleNewlineParagraphs,
    });
    showImportSummaries(response.imports);
  } catch (error) {
    reportError("Import", error, (text) => layout.pushMessage(text));
  }
}

export function mountShell(root: HTMLElement, options: MountShellOptions = {}): AppLayout {
  root.replaceChildren();

  const fileCache = new FileCache({ bridge: options.bridge });
  const connectivity = new Connectivity({ enabled: fileCache.enabled });
  let onConnectivityToggle: () => void = () => {};
  const editPanel = options.api
    ? new EditPanel({ api: options.api, fileCache, offline: () => !connectivity.isOnline() })
    : null;
  let stateController: AppStateController | null = null;
  let openDocument: () => void = () => {};
  let runImport: () => void = () => {};
  let runNewChapter: () => void = () => {};
  let runNewCharacter: () => void = () => {};
  let runDeleteDocument: () => void = () => {};
  let runDocumentSettings: () => void = () => {};
  let runDocumentInfo: () => void = () => {};
  let runWordFrequency: () => void = () => {};
  let runUserSettings: () => void = () => {};
  let runExport: (chapterId: string | null) => void = () => {};
  let runExportTemplates: () => void = () => {};
  let runChapterListSettings: () => void = () => {};
  let chapterListFields: ChapterListField[] = DEFAULT_CHAPTER_LIST_FIELDS;
  let afterHoursStart = DEFAULT_AFTER_HOURS_START;
  let newDocumentQuotes = DEFAULT_DIALOGUE_QUOTES;
  let currentDocumentId: () => string | null = () => null;
  let currentDocumentTitle: string | null = null;
  let currentDialogueQuotes = DEFAULT_DIALOGUE_QUOTES;
  let runAnalyseChapter: () => void = () => {};
  let runAnalysePov: () => void = () => {};
  let runAnalyseChapterPov: () => void = () => {};
  let runSetPovIgnored: (choice: PovIgnoreChoice) => void = () => {};
  let runHighlight: (rawArgs: unknown) => Promise<void> = async () => {};
  let runQuote: (rawArgs: unknown) => void = () => {};
  let runChangeSpeakerButton: (rawArgs: unknown) => void = () => {};
  let runDialogAttributionButton: (rawArgs: unknown) => void = () => {};
  let runFormat: (rawArgs: unknown) => void = () => {};
  let runReadonlyScroll: (rawArgs: unknown) => void = () => {};
  let loadDocumentMentions: (documentId: string) => void = () => {};
  let runAnalyseVoice: (name: string) => void = () => {};
  const promptCommands: ReadonlyMap<string, PromptCommand> = new Map<string, PromptCommand>([
    [
      "/analyse-chapter-mentions",
      { description: "find the open chapter's mentions and speakers again", run: () => runAnalyseChapter() },
    ],
    [
      "/analyse-chapter-pov",
      { description: "find where the open chapter breaks the narrative perspective", run: () => runAnalyseChapterPov() },
    ],
    [
      "/analyse-pov",
      { description: "find where the cursor's paragraph breaks the narrative perspective", run: () => runAnalysePov() },
    ],
    [
      "/analyse-voice",
      { description: "describe how a character speaks: type the name after it, or none for every character", run: (name) => runAnalyseVoice(name) },
    ],
  ]);
  let proofreading: ProofreadingController | null = null;
  let wordNotes: WordNotesController | null = null;
  let offerOffline: () => void = () => {};
  const signOut: SignOutFlow = { request: () => {} };

  const layout = new AppLayout({
    promptCommandNames: Array.from(promptCommands.keys()),
    onOpen: () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      openDocument();
    },
    onImport: () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      runImport();
    },
    onNewChapter: () => runNewChapter(),
    onNewCharacter: () => runNewCharacter(),
    onDeleteDocument: () => runDeleteDocument(),
    onOpenDocumentSettings: () => runDocumentSettings(),
    onInfo: () => runDocumentInfo(),
    onWordFrequency: () => runWordFrequency(),
    onExport: () => runExport(null),
    onSignOut: () => signOut.request(),
    onUserSettings: () => {
      void runUserSettings();
    },
    onAdmin: () => {
      void confirmUnsaved({
        isDirty: () => editPanel?.isDirty() ?? false,
        save: async () => (await editPanel?.save()) ?? null,
        confirmLabel: "Save",
        proceed: options.openAdminPage ?? ((): void => window.location.assign("admin.html")),
      });
    },
    onOpenChapterListSettings: () => runChapterListSettings(),
    onOpenExportTemplates: () => runExportTemplates(),
    onSave: () => {
      void editPanel?.save();
    },
    onRawMarkdownEnabled: (enabled) => editPanel?.setRawMarkdownEnabled(enabled),
    onMode: (mode) => {
      editPanel?.setMode(mode);
      if (connectivity.isOnline()) {
        void stateController?.saveEditMode(mode);
      }
    },
      onFocusEditor: () => editPanel?.focus(),
      showConnectivity: fileCache.enabled,
      online: connectivity.isOnline(),
      onConnectivityClick: () => onConnectivityToggle(),
      showFileCache: fileCache.enabled,
      onFileCache: () => {
        void openFileCacheModal(fileCache, {
          allowCancel: true,
          onMessage: (text) => layout.pushMessage(text),
        });
      },
      onOpenLanguageSettings: () => {
        if (!connectivity.isOnline()) {
          layout.pushMessage("Unavailable offline.");
          return;
        }
        void (async () => {
        let languages = LANGUAGES;
        if (options.api && typeof options.api.getProofreadingLanguages === "function") {
          try {
            const response = await options.api.getProofreadingLanguages();
            if (response.languages.length > 0) {
              languages = response.languages;
            }
          } catch {
            // The dialog still works with its built-in list while the backend is away.
          }
        }
        const lang = await openLanguageSettings({
          current: editPanel?.getLanguage() ?? "en-US",
          languages,
        });
        if (lang !== null) {
          editPanel?.setLanguage(lang);
          wordNotes?.schedule();
          if (options.api) {
            void options.api
              .setProofreadingLanguage(lang)
              .catch((error) => reportError("Language", error, (text) => layout.pushMessage(text)));
          }
        }
      })();
    },
    onOpenDictionary: () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      if (!options.api) {
        return;
      }
      openDictionaryDialog({
        api: options.api,
        documentId: currentDocumentId(),
        onMessage: (text) => layout.pushMessage(text),
        onWordsChanged: () => {
          void proofreading?.checkNow();
        },
        offline: () => !connectivity.isOnline(),
        onOfflineChange: (listener) => connectivity.subscribe(listener),
      });
    },
    onWidthsChange: (widths) => {
      if (connectivity.isOnline()) {
        void stateController?.savePanelWidths(widths);
      }
    },
    onPrompt: (prompt) => {
      if (!options.api || runPromptCommand(prompt, promptCommands, (text) => layout.pushMessage(text))) {
        return;
      }
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      layout.beginResponse();
      void options.api
        .sendPrompt(prompt, currentDocumentId())
        .then((response) => {
          const parsed = parseResponseReply(response.reply);
          if (parsed === null) {
            layout.cancelResponse();
            layout.pushMessage(response.reply);
          } else {
            layout.showResponse(parsed);
          }
        })
        .catch((error) => {
          layout.cancelResponse();
          reportError("AI chat", error, (text) => layout.pushMessage(text));
        });
    },
    responseFunctions: {
      highlight: (args) => void runHighlight(args),
      quote: (args) => runQuote(args),
      format: (args) => runFormat(args),
      "readonly-scroll": (args) => runReadonlyScroll(args),
      [PROOFREADING_REPLACE_FUNCTION]: (args) => {
        const replacement =
          typeof args === "object" && args !== null ? (args as { replacement?: unknown }).replacement : undefined;
        if (typeof replacement === "string") {
          proofreading?.applyActiveReplacement(replacement);
        }
      },
      [PROOFREADING_ADD_WORD_FUNCTION]: () => {
        if (connectivity.isOnline()) {
          void proofreading?.addActiveWord();
        }
      },
      [PROOFREADING_FIX_PAIR_FUNCTION]: () => {
        proofreading?.applyActivePair();
      },
      [SET_POV_IGNORED_FUNCTION]: (args) => runSetPovIgnored(args as PovIgnoreChoice),
      [SAVE_CHAPTER_FUNCTION]: () => {
        void editPanel?.save();
      },
      [CHANGE_SPEAKER_FUNCTION]: (args) => runChangeSpeakerButton(args),
      [DIALOG_ATTRIBUTION_FUNCTION]: (args) => runDialogAttributionButton(args),
    },
  });
  root.append(layout.element);

  connectivity.setOnChange((online) => {
    layout.setOnline(online);
    editPanel?.refreshPreviewAvailability();
  });
  setNetworkFailureHandler(() => {
    if (connectivity.enabled && connectivity.isOnline()) {
      offerOffline();
    }
  });

  if (options.api && editPanel) {
    const api = options.api;
    const loadDocumentAttrs = async (documentId: string): Promise<void> => {
      currentDocumentTitle = null;
      currentDialogueQuotes = DEFAULT_DIALOGUE_QUOTES;
      try {
        const attrs = await api.getDocumentAttrs(documentId);
        currentDocumentTitle = attrs.title;
        currentDialogueQuotes = attrs.dialogue_quotes;
      } catch (error) {
        reportError("Document attributes", error, (text) => layout.pushMessage(text));
      }
    };
    const onMessage = (text: string): void => layout.pushMessage(text);
    let offlinePromptOpen = false;

    const downloadMissingCachedChapters = async (): Promise<void> => {
      const documentId = currentDocumentId();
      if (documentId === null || currentDocumentTitle === null || !fileCache.isConfigured()) {
        return;
      }
      let rows;
      try {
        rows = await api.listChapters(documentId);
      } catch (error) {
        reportError("Cache document", error, onMessage);
        return;
      }
      for (const row of rows) {
        const path = fileCache.chapterPath(currentDocumentTitle, row);
        try {
          if ((await fileCache.readChapter(path)) !== null) {
            continue;
          }
          const response = await api.getChapterDocument(row.id);
          await fileCache.writeChapter(path, response.content);
        } catch (error) {
          reportError("Cache chapter", error, onMessage);
        }
      }
    };

    const uploadBackendDirtyChapters = async (): Promise<void> => {
      const documentId = currentDocumentId();
      if (documentId === null || currentDocumentTitle === null || !fileCache.isConfigured()) {
        return;
      }
      const rows = await api.listChapters(documentId);
      const activeChapter = editPanel.currentChapter();
      let syncedActiveChapter = false;
      let updatedChapterList = false;
      for (const row of rows) {
        const path = fileCache.chapterPath(currentDocumentTitle, row);
        const cached = await fileCache.readChapter(path);
        if (cached === null) {
          continue;
        }
        const backend = await api.getChapterDocument(row.id);
        if (backend.content === cached) {
          continue;
        }
        const response = await api.saveChapterDocument(row.id, cached);
        updatedChapterList = panel.showSavedChapter(row.id, response.content) || updatedChapterList;
        await fileCache.writeChapter(path, response.content);
        if (row.id === activeChapter) {
          syncedActiveChapter = true;
        }
      }
      if (updatedChapterList) {
        logManuscriptWordCount();
      }
      if (syncedActiveChapter && activeChapter !== null) {
        await editPanel.load(activeChapter);
      }
    };

    const requestOffline = async (): Promise<void> => {
      if (!connectivity.enabled || offlinePromptOpen || !connectivity.isOnline()) {
        return;
      }
      offlinePromptOpen = true;
      try {
        const confirmed = await confirmModal({
          title: "Go offline?",
          message: "Save pending file-cache changes and download this document before going offline?",
          confirmLabel: "Yes",
        });
        if (!confirmed) {
          return;
        }
        await editPanel.flushCache();
        await downloadMissingCachedChapters();
        await connectivity.setOnline(false);
        layout.pushMessage("Offline mode.");
      } catch (error) {
        reportError("Go offline", error, onMessage);
      } finally {
        offlinePromptOpen = false;
      }
    };

    const requestOnline = async (): Promise<void> => {
      if (!connectivity.enabled || offlinePromptOpen || connectivity.isOnline()) {
        return;
      }
      offlinePromptOpen = true;
      try {
        const confirmed = await confirmModal({
          title: "Go back online?",
          message: "Save pending file-cache changes and upload this document before going back online?",
          confirmLabel: "Yes",
        });
        if (!confirmed) {
          return;
        }
        await editPanel.flushCache();
        try {
          await uploadBackendDirtyChapters();
        } catch (error) {
          reportError("Sync offline changes", error, onMessage);
          return;
        }
        await connectivity.setOnline(true);
        layout.pushMessage("Back online.");
      } finally {
        offlinePromptOpen = false;
      }
    };

    offerOffline = () => {
      void requestOffline();
    };
    onConnectivityToggle = () => {
      if (connectivity.isOnline()) {
        void requestOffline();
      } else {
        void requestOnline();
      }
    };

    const controller = new AppStateController(api, {
      onMessage: (text) => layout.pushMessage(text),
    });
    stateController = controller;
    editPanel.onMessage = (text) => layout.pushMessage(text);
    editPanel.onDirtyChange = (dirty) => layout.setDirty(dirty);
    editPanel.onModeChosen = (mode) => layout.setMode(mode);
    let caretNoteKey: string | null = null;
    /**
     * Where the `data-speakers` entry of each quote opened in the speaker dialog
     * belongs, by utterance id, because a speaker mark does not carry it. A save
     * empties the map, since it can renumber a paragraph's quotes.
     */
    const quotePlaces = new Map<string, { paragraphId: string; ordinal: number }>();
    editPanel.onChangeCount = (count) => {
      if (count > UNSAVED_CHANGES_THRESHOLD) {
        layout.showResponse(unsavedChangesObjects(count));
      } else if (count === 0) {
        caretNoteKey = null;
        quotePlaces.clear();
        layout.cancelResponse();
      }
    };
    editPanel.onWarning = (text) => void warningModal("POV warning", text);
    editPanel.onSelectionActions = (context) => {
      editPanel.openSelectionPopup(selectionPopupRows(context, currentDialogueQuotes), (button) => layout.runResponseButton(button));
    };
    editPanel.onSelectionChange = () => {
      layout.closeMenu();
    };
    layout.editPanelEl().append(editPanel.element);
    editPanel.attachPreview(
      new ChapterPreview({
        api,
        documentId: () => currentDocumentId(),
        saveEdits: async () => {
          let reason: string | null = null;
          if (editPanel.isDirty()) {
            await editPanel.save((text) => {
              reason = text;
            });
          }
          return reason;
        },
        onFailure: (reason) => layout.showPreviewFailure(reason),
        onMessage: (text) => layout.pushMessage(text),
      }),
    );

    const rightPanel = new RightPanel({
      api: options.api,
      onMessage: (text) => layout.pushMessage(text),
      onCharacterHover: (title) => editPanel.highlightMentionsOf(title),
    });
    layout.rightPanelEl().append(rightPanel.element);

    const refreshPovMarks = (): void => {
      if (connectivity.isOnline() && typeof api.getPovResults === "function") {
        void showRememberedPov({ api, editPanel, onMessage });
      }
    };

    const showLines = (lines: string[]): void => layout.showResponse(lines.map((text) => ({ text })));
    const voiceDeps: AnalyseVoiceDeps = {
      api,
      documentId: () => currentDocumentId(),
      onMessage: (text) => layout.pushMessage(text),
      showLines,
    };

    const panel = new LeftPanel({
      api: options.api,
      offline: () => !connectivity.isOnline(),
      fileCache,
      documentTitle: () => currentDocumentTitle,
      onEdit: (chapterId) => {
        void editPanel.open(chapterId);
      },
      onMessage: (text) => layout.pushMessage(text),
      onMentionsFilter: (title) => editPanel.highlightFilteredMentionsOf(title),
      onSpokenFilter: (title) => editPanel.highlightFilteredSpeechOf(title),
      onWordFilter: (words) => editPanel.highlightFilteredWords(words),
      onVoiceFilter: (notes) => editPanel.markWaveringLines(notes),
      onVoiceExplained: showLines,
      onAnalyseVoice: (character) => {
        void analyseVoice(voiceDeps, character).then((voices) => {
          if (voices !== null) {
            panel.filterByVoice(character, voices.map((voice) => voice.description));
          }
        });
      },
      onDocumentChanged: () => wordFrequency.forget(),
      onReadonly: (chapterId, title) => {
        rightPanel.addWriterChapter(chapterId, title);
      },
      onAttributes: (chapterId, category) => {
        if (category === "Character") {
          void editCharacterAttributes(chapterId, { api, editor: editPanel, onMessage: (text) => layout.pushMessage(text) });
        } else {
          void editChapterAttributes(chapterId);
        }
      },
      onExport: (chapterId) => runExport(chapterId),
      onDeleted: (chapterId) => editPanel.viewStore?.remove(chapterId),
      onCreated: (chapterId, category) => {
        void editPanel.open(chapterId).then(() => {
          if (category === "Character" && editPanel.currentChapter() === chapterId) {
            editPanel.appendParagraphs(CHARACTER_TEMPLATE);
          }
        });
      },
      onPovChanged: (chapterId, povTitle) => {
        // The file's pov line changed under the open buffer: a clean buffer
        // re-reads it; a dirty one learns the line in place, so its next save
        // carries the pov instead of clearing it.
        if (panel.selectedChapter()?.id === chapterId) {
          if (editPanel.isDirty()) {
            editPanel.refreshPovLine(povTitle);
          } else {
            void editPanel.load(chapterId);
          }
          refreshPovMarks();
        }
      },
    });
    const related =
      typeof api.getRelatedParagraphs === "function"
        ? new RelatedParagraphs({
            api,
            documentId: () => panel.currentDocumentId(),
            place: () => ({
              chapterId: editPanel.currentChapter(),
              paragraphId: editPanel.proofreadingParagraph()?.paragraphId ?? null,
            }),
            titleOf: (chapterId) => panel.titleOf(chapterId),
            goTo: async ({ chapterId, paragraphId }) => {
              const left = editPanel.currentChapter();
              if (left !== chapterId && chapterId !== null) {
                panel.select(chapterId);
                await editPanel.open(chapterId);
                if (editPanel.currentChapter() !== chapterId) {
                  panel.select(left);
                  return false;
                }
              }
              // A place left in an unsaved paragraph has no id; opening its chapter has put the caret back there.
              if (paragraphId !== null) {
                editPanel.goToParagraph(paragraphId);
              }
              return true;
            },
            isOnline: () => connectivity.isOnline(),
          })
        : null;
    if (related !== null) {
      rightPanel.element.append(related.element);
    }
    editPanel.searchCharacters = () => panel.characters();
    editPanel.onOpened = (chapterId) => {
      related?.chapterOpened();
      const documentId = panel.currentDocumentId();
      if (documentId !== null) {
        editPanel.viewStore?.setLastChapter(documentId, chapterId);
      }
      refreshPovMarks();
    };
    layout.leftPanelEl().append(panel.element);
    const logManuscriptWordCount = (): void =>
      layout.pushMessage(`The document contains ${panel.manuscriptWordCount().toLocaleString("en-US")} words.`);
    editPanel.onSaved = (chapterId, savedText) => {
      if (panel.showSavedChapter(chapterId, savedText)) {
        logManuscriptWordCount();
      }
      refreshPovMarks();
    };

    const editChapterAttributes = async (chapterId: string): Promise<void> => {
      if (!(await ensureFrontMatterSaved(chapterId, editPanel)) || !(await panel.editAttributes(chapterId))) {
        return;
      }
      try {
        const { content } = await api.getChapterDocument(chapterId, { readonly: true });
        editPanel.showSavedFrontMatter(chapterId, content);
      } catch (error) {
        reportError("Attributes", error, (text) => layout.pushMessage(text));
      }
    };
    const wordFrequency = new WordFrequencyDialog({
      countWords: (documentId) => api.getWordFrequency(documentId),
      documentId: () => panel.currentDocumentId(),
      isOnline: () => connectivity.isOnline(),
      onWords: (words) => panel.filterByWords(words),
      onCharacter: (method, character) => panel.filterByCharacter(method, character),
      onMessage: (text) => layout.pushMessage(text),
    });
    layout.addMenubarButton(wordFrequency.restoreButton);
    runWordFrequency = () => wordFrequency.open();
    window.addEventListener("keydown", (event) => {
      const isFind = (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey && event.key.toLowerCase() === "f";
      if (!isFind || !editPanel.element.isConnected || document.querySelector(".modal-overlay") !== null) {
        return;
      }
      // A chapter row cannot hold focus, so a click on one leaves the focus on the body.
      const focused = document.activeElement ?? document.body;
      const inWorkspace =
        focused === document.body || editPanel.element.contains(focused) || panel.element.contains(focused);
      if (inWorkspace && (editPanel.isPreviewing() || editPanel.focusSearch())) {
        event.preventDefault();
      }
    });
    currentDocumentId = () => panel.currentDocumentId();
    editPanel.cacheContext = (chapterId) => {
      if (currentDocumentTitle === null) {
        return null;
      }
      const row = panel.selectedChapter();
      if (row === null || row.id !== chapterId) {
        return null;
      }
      return {
        documentTitle: currentDocumentTitle,
        chapter: { title: row.title, act: row.act, category: row.category },
      };
    };

    let mentionMap: Record<string, string[]> = {};
    let lastMentionParagraphId: string | null = null;

    const refreshMentionTabs = (): void => {
      const paragraphId = editPanel.proofreadingParagraph()?.paragraphId ?? null;
      if (paragraphId === lastMentionParagraphId) {
        return;
      }
      lastMentionParagraphId = paragraphId;
      const characterIds = paragraphId === null ? [] : (mentionMap[paragraphId] ?? []);
      const chapters = characterIds
        .map((characterId): ShelfChapter | null => {
          const title = panel.titleOf(characterId);
          return title === null ? null : { chapterId: characterId, title };
        })
        .filter((chapter): chapter is ShelfChapter => chapter !== null);
      rightPanel.setCharacterChapters(chapters);
    };

    loadDocumentMentions = (documentId: string): void => {
      if (!connectivity.isOnline()) {
        return;
      }
      mentionMap = {};
      lastMentionParagraphId = null;
      rightPanel.setCharacterChapters([]);
      void api.getDocumentMentions(documentId).then(
        (response) => {
          mentionMap = response.mentions;
          refreshMentionTabs();
        },
        (error) => reportError("Load mentions", error, (text) => layout.pushMessage(text)),
      );
    };

    const rememberQuotePlace = (record: UtteranceRecordResponse): void => {
      quotePlaces.set(record.id, { paragraphId: record.paragraph_id, ordinal: record.ordinal });
    };

    const unsavedSpeakerChoice = (utteranceId: string): SpeakerChange | null => {
      const place = quotePlaces.get(utteranceId);
      const unsaved = place ? editPanel.unsavedSpeakerEntry(place.paragraphId, place.ordinal) : null;
      return unsaved && choiceOfEntry(unsaved.entry);
    };

    const showSpeakerNote = (speakerObjects: ResponseObject[]): void => {
      const key = JSON.stringify(speakerObjects);
      if (key === caretNoteKey && layout.hasCaretNote()) {
        return;
      }
      caretNoteKey = key;
      layout.showCaretNote(speakerObjects);
    };

    const refreshSpeakerNote = (): void => {
      const speaker = editPanel.speakerAtCaret();
      if (speaker === null) {
        caretNoteKey = null;
        layout.clearCaretNote();
        return;
      }
      const unsavedChoice = unsavedSpeakerChoice(speaker.utteranceId);
      showSpeakerNote(
        unsavedChoice === null
          ? speakerNoteObjects(speaker.title, speaker.utteranceId)
          : pendingSpeakerNoteObjects(unsavedChoice, speaker.utteranceId),
      );
    };

    let notesAtLastCaret: NoteSpec[] = [];
    /** Log what each mark that the caret has just entered says. */
    const logEnteredMarks = (): void => {
      const notes = editPanel.notesAtCaret();
      const entered = notes.filter(
        (note) => !notesAtLastCaret.some((earlier) => earlier.text === note.text && earlier.message === note.message),
      );
      notesAtLastCaret = notes;
      entered.forEach(({ message }) => layout.pushMessage(message));
    };

    const onCaretMoved = (): void => {
      refreshSpeakerNote();
      logEnteredMarks();
    };
    editPanel.onMarksDrawn = refreshSpeakerNote;
    editPanel.element.addEventListener("click", onCaretMoved);

    runDialogAttributionButton = (rawArgs: unknown): void => {
      const documentId = currentDocumentId();
      if (documentId === null || !connectivity.isOnline()) {
        layout.pushMessage("Changing a speaker needs the open document online.");
        return;
      }
      void dialogAttribution(rawArgs, {
        dialogueQuotes: currentDialogueQuotes,
        listParagraphUtterances: async (id) => {
          const records = await api.listParagraphUtterances(id);
          records.forEach(rememberQuotePlace);
          return records;
        },
        matchCharacter: (name) => api.matchCharacter(documentId, name),
        unsavedSpeakerEntry: (paragraphId, ordinal) => editPanel.unsavedSpeakerEntry(paragraphId, ordinal),
        setSpeakerEntry: (paragraphId, ordinal, entry) => editPanel.setSpeakerEntry(paragraphId, ordinal, entry),
        onMessage: (text) => layout.pushMessage(text),
      }).then((written) => {
        if (written !== null) {
          showSpeakerNote(pendingSpeakerNoteObjects(written.choice, written.utteranceId));
        }
      });
    };

    runChangeSpeakerButton = (rawArgs: unknown): void => {
      const documentId = currentDocumentId();
      if (documentId === null || !connectivity.isOnline()) {
        layout.pushMessage("Changing a speaker needs the open document online.");
        return;
      }
      const utteranceId = (rawArgs as { utterance_id?: unknown } | null)?.utterance_id;
      void runChangeSpeaker(rawArgs, {
        getUtterance: async (id) => {
          const record = await api.getUtterance(id);
          rememberQuotePlace(record);
          return record;
        },
        utteranceText: (id) => editPanel.utteranceText(id),
        matchCharacter: (name) => api.matchCharacter(documentId, name),
        unsavedSpeakerEntry: (paragraphId, ordinal) => editPanel.unsavedSpeakerEntry(paragraphId, ordinal),
        setSpeakerEntry: (paragraphId, ordinal, entry) => editPanel.setSpeakerEntry(paragraphId, ordinal, entry),
        onMessage: (text) => layout.pushMessage(text),
      }).then((choice) => {
        if (choice !== null && typeof utteranceId === "string") {
          showSpeakerNote(pendingSpeakerNoteObjects(choice, utteranceId));
        }
      });
    };

    runAnalysePov = (): void => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void analyseCaretParagraph({ api, editPanel, layout });
    };

    editPanel.onPovProblem = (marked) => {
      const chapterId = editPanel.currentChapter();
      if (chapterId !== null) {
        layout.showMenu(povProblemMenu(chapterId, marked));
      }
    };
    runSetPovIgnored = (choice): void => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void setPovIgnored({ api, onChanged: refreshPovMarks, onList: (objects) => layout.showResponse(objects), onMessage }, choice);
    };

    const chapterPovAnalysis = new ChapterPovAnalysis({ api, editPanel, onMessage });
    runAnalyseChapterPov = (): void => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void chapterPovAnalysis.run();
    };

    runAnalyseVoice = (name): void => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void analyseNamedVoice(voiceDeps, name);
    };

    runAnalyseChapter = (): void => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void analyseOpenChapter({
        api,
        editPanel,
        onMessage: (text) => layout.pushMessage(text),
        onAnalysed: () => {
          const documentId = currentDocumentId();
          if (documentId !== null) {
            loadDocumentMentions(documentId);
            void panel.reload();
          }
        },
      });
    };

    editPanel.onSelectionChange = () => {
      layout.closeMenu();
      refreshMentionTabs();
      related?.caretMoved();
      onCaretMoved();
    };

    if (
      typeof options.api.checkText === "function" &&
      typeof options.api.postGlossary === "function"
    ) {
      proofreading = new ProofreadingController({
        api: options.api,
        target: {
          currentProofreadingParagraph: () => editPanel.proofreadingParagraph(),
          setProofreadingDiagnostics: (context, diagnostics) =>
            editPanel.setProofreadingDiagnostics(context, diagnostics),
          clearProofreadingDiagnostics: () => editPanel.clearProofreadingDiagnostics(),
          applyProofreadingReplacement: (diagnostic, replacement) =>
            editPanel.applyProofreadingReplacement(diagnostic, replacement),
          applyProofreadingPair: (diagnostic) => editPanel.applyProofreadingPair(diagnostic),
        },
        documentId: () => panel.currentDocumentId(),
        language: () => editPanel.getLanguage(),
        onMessage: (text) => layout.pushMessage(text),
        onShowActions: (objects) => {
          layout.showMenu(objects);
        },
        onCloseActions: () => {
          layout.closeMenu();
        },
      });
      editPanel.onDiagnostic = (diagnostic) => proofreading?.showActions(diagnostic);
    }

    if (typeof options.api.getWordNotes === "function") {
      wordNotes = new WordNotesController({
        api: options.api,
        target: editPanel,
        language: () => editPanel.getLanguage(),
        onMessage: (text) => layout.pushMessage(text),
      });
    }

    editPanel.onEditActivity = () => {
      if (connectivity.isOnline()) {
        proofreading?.schedule();
        wordNotes?.schedule();
      }
    };

    /**
     * A reply's highlight button: open the named chapter (saving the dirty open
     * buffer first), then select the named sentences — the whole paragraph when
     * the reply carries no usable `sentence_indices` positions — scrolled into
     * view. The positions come from the tool's own marks, so no second
     * chapter read is ever needed.
     */
    runHighlight = async (rawArgs: unknown): Promise<void> => {
      const args = (typeof rawArgs === "object" && rawArgs !== null ? rawArgs : {}) as {
        chapter_id?: unknown;
        paragraph_id?: unknown;
        sentence_indices?: unknown;
      };
      const chapterId = typeof args.chapter_id === "string" ? args.chapter_id : null;
      const paragraphId = typeof args.paragraph_id === "string" ? args.paragraph_id : null;
      // a lone number instead of an array is accepted as a one-entry list;
      // junk inside the array is skipped, not treated as "highlight nothing"
      const sentenceIndexes = (Array.isArray(args.sentence_indices)
        ? args.sentence_indices
        : [args.sentence_indices]
      )
        .filter((index) => typeof index === "number" && Number.isFinite(index))
        .map(Math.trunc);
      if (!chapterId || !paragraphId || !options.api || !editPanel) {
        layout.pushMessage("The AI's highlight button is missing its chapter or paragraph.");
        return;
      }
      try {
        if (editPanel.currentChapter() !== chapterId) {
          panel.select(chapterId);
          await editPanel.open(chapterId);
        }
        const selected = editPanel.selectSentences(
          paragraphId,
          sentenceIndexes.length > 0 ? sentenceIndexes : null,
        );
        if (!selected) {
          layout.pushMessage("Highlighting works in WYSIWYG chapters.");
        }
      } catch (error) {
        reportError("Highlight", error, (text) => layout.pushMessage(text));
      }
    };

    runQuote = (rawArgs: unknown): void => {
      if (editPanel?.isPreviewing()) {
        return;
      }
      if (!editPanel || !editPanel.applyQuote(rawArgs)) {
        layout.pushMessage("Quoting works in WYSIWYG chapters.");
      }
    };

    runFormat = (rawArgs: unknown): void => {
      if (editPanel?.isPreviewing()) {
        return;
      }
      if (!editPanel || !editPanel.applyFormat(rawArgs)) {
        layout.pushMessage("Formatting works in WYSIWYG chapters.");
      }
    };

    runReadonlyScroll = (rawArgs: unknown): void => {
      const args = (typeof rawArgs === "object" && rawArgs !== null ? rawArgs : {}) as {
        chapter_id?: unknown;
        paragraph_id?: unknown;
      };
      const chapterId = typeof args.chapter_id === "string" ? args.chapter_id : null;
      const paragraphId = typeof args.paragraph_id === "string" ? args.paragraph_id : null;
      if (chapterId === null || paragraphId === null) {
        layout.pushMessage("The read-only button is missing its chapter or paragraph.");
        return;
      }
      const title = panel.titleOf(chapterId);
      if (title === null) {
        layout.pushMessage("That chapter is not in this document.");
        return;
      }
      rightPanel.addWriterChapterAt(chapterId, title, paragraphId);
    };

    runDeleteDocument = () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void openDeleteDocumentPicker(options.api!).then((selection) => {
        if (selection === null) {
          return;
        }
        void confirmModal({
          title: "Delete document",
          message: `Are you sure you want to delete "${selection.title}"?`,
          confirmLabel: "Delete",
        }).then((confirmed) => {
          if (!confirmed) {
            return;
          }
          void (async () => {
            await fileCache.flush();
            await options.api!.deleteDocument(selection.documentId);
            await fileCache.deleteDocument(selection.title);
            layout.pushMessage(`Deleted "${selection.title}".`);
            if (panel.currentDocumentId() === selection.documentId) {
              panel.clear();
              editPanel.clear();
              if (connectivity.isOnline()) {
                void stateController?.saveLastDocument(null);
              }
            }
          })().catch((error) =>
            reportError("Delete document", error, (text) => layout.pushMessage(text)),
          );
        });
      });
    };

    openDocument = () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void openDocumentPickerConfirm(options.api!).then((documentId) => {
        if (documentId === null) {
          return;
        }
        void (async () => {
          await loadDocumentAttrs(documentId);
          await panel.load(documentId);
          loadDocumentMentions(documentId);
          if (connectivity.isOnline()) {
            await controller.saveLastDocument(documentId);
          }
          await reopenLastChapter(panel, editPanel, documentId);
        })();
      });
    };

    runImport = () => {
      void openImportDialog(options.bridge, { onMessage: (text) => layout.pushMessage(text) })
        .then((selection) => {
          if (selection !== null) {
            void sendImport(selection, options.api!, layout);
          }
        })
        .catch((error) => {
          reportError("Import", error, (text) => layout.pushMessage(text));
        });
    };

    let documentSettingsSaved: Promise<void> = Promise.resolve();

    const editDocumentWith = async (
      attrs: DocumentAttrs,
      perspectives: NarrativePerspective[],
    ): Promise<void> => {
      try {
        const values = await editDocumentModal({
          title: attrs.title,
          author: attrs.author,
          narrative_perspective: attrs.narrative_perspective,
          nightly_attribution: attrs.nightly_attribution,
          nightly_pov_analysis: attrs.nightly_pov_analysis,
          nightly_passage_index: attrs.nightly_passage_index,
          nightly_voice_analysis: attrs.nightly_voice_analysis,
          pov_suggestions: attrs.pov_suggestions,
          dialogue_quotes: attrs.dialogue_quotes,
          header_name: attrs.header_name,
          perspectives,
        });
        if (values === null) {
          return;
        }
        const oldTitle = currentDocumentTitle ?? attrs.title;
        const saving = fileCache.flush().then(() => options.api!.updateDocument(attrs.id, {
          title: values.title,
          author: values.author,
          narrative_perspective: values.narrative_perspective,
          nightly_attribution: values.nightly_attribution,
          nightly_pov_analysis: values.nightly_pov_analysis,
          nightly_passage_index: values.nightly_passage_index,
          nightly_voice_analysis: values.nightly_voice_analysis,
          pov_suggestions: values.pov_suggestions,
          dialogue_quotes: values.dialogue_quotes,
          header_name: values.header_name,
        }));
        documentSettingsSaved = saving.then(
          () => undefined,
          () => undefined,
        );
        await saving;
        if (oldTitle !== values.title) {
          await fileCache.renameDocument(oldTitle, values.title);
        }
        currentDocumentTitle = values.title;
        currentDialogueQuotes = values.dialogue_quotes;
        layout.pushMessage(`Updated "${values.title}".`);
        void panel.reload();
        refreshPovMarks();
      } catch (error) {
        reportError("Edit document", error, (text) => layout.pushMessage(text));
      }
    };

    const saveEditsForExport = async (): Promise<boolean> =>
      !editPanel.isDirty() || (await editPanel.save()) !== null;

    /** The export templates dialog, whose previews show the open document. */
    const editExportTemplates = async (): Promise<void> => {
      const documentId = panel.currentDocumentId();
      const chapters = panel.manuscriptChapters();
      const chapter = chapters.find(({ id }) => id === panel.selectedChapter()?.id) ?? chapters[0];
      await openTemplatesDialog({
        api,
        buildPreview:
          documentId === null || chapter === undefined
            ? null
            : async (settings, tab) => {
                if (!(await saveEditsForExport())) {
                  throw new Error("Your unsaved edits could not be saved, so there is no preview.");
                }
                return api.previewExportTemplate(documentId, settings, tab === "title" ? null : chapter.id);
              },
      });
      editPanel.refreshPreview();
    };

    runExportTemplates = () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      void editExportTemplates();
    };

    runExport = (chapterId) => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      const documentId = panel.currentDocumentId();
      if (documentId === null) {
        layout.pushMessage("Open a document first.");
        return;
      }
      const chapters = panel.manuscriptChapters();
      if (chapters.length === 0) {
        layout.pushMessage("This document has no chapters to export.");
        return;
      }
      openExportDialog({
        api,
        documentId,
        documentTitle: currentDocumentTitle ?? "",
        chapters,
        chosenChapterId: chapterId,
        settingsSaved: documentSettingsSaved,
        saveEdits: saveEditsForExport,
        saveFile,
        editTemplates: editExportTemplates,
        onMessage,
      });
    };

    runNewChapter = () => void panel.newChapter();
    runNewCharacter = () => void panel.newCharacter();

    runChapterListSettings = () => {
      void openChapterListSettings(chapterListFields).then((fields) => {
        if (fields === null) {
          return;
        }
        chapterListFields = fields;
        panel.setChapterListFields(fields);
        if (connectivity.isOnline()) {
          void controller.saveChapterListFields(fields);
        }
      });
    };

    runUserSettings = () => {
      const api = options.api!;
      const twoFactorMethod = connectivity.isOnline()
        ? api.getMe().then((session) => (session.twoFactorEnabled ? session.twoFactorMethod : null))
        : Promise.resolve(null);
      const initial = {
        rawMarkdownEnabled: layout.rawMarkdownEnabled,
        afterHoursStart,
        editorFont: layout.editorFont,
        editorFontSize: layout.editorFontSize,
        newDocumentQuotes,
      };
      void userSettingsModal(initial, {
        offline: !connectivity.isOnline(),
        twoFactorMethod,
        onRemoveTwoFactor: (method) => openTwoFactorRemoval(api, method),
        onContactDetails: () => openContactDialog({ api }),
      }).then((chosen) => {
        if (chosen === null) {
          return;
        }
        layout.setRawMarkdownEnabled(chosen.rawMarkdownEnabled);
        layout.setEditorFont(chosen.editorFont);
        layout.setEditorFontSize(chosen.editorFontSize);
        editPanel.remeasureRawText();
        if (!connectivity.isOnline()) {
          return;
        }
        if (chosen.rawMarkdownEnabled !== initial.rawMarkdownEnabled) {
          void stateController?.saveRawMarkdownEnabled(chosen.rawMarkdownEnabled);
        }
        if (chosen.editorFont !== initial.editorFont) {
          void stateController?.saveEditorFont(chosen.editorFont);
        }
        if (chosen.editorFontSize !== initial.editorFontSize) {
          void stateController?.saveEditorFontSize(chosen.editorFontSize);
        }
        if (chosen.afterHoursStart !== initial.afterHoursStart) {
          afterHoursStart = chosen.afterHoursStart;
          void stateController?.saveAfterHoursStart(chosen.afterHoursStart);
        }
        if (chosen.newDocumentQuotes !== initial.newDocumentQuotes) {
          newDocumentQuotes = chosen.newDocumentQuotes;
          void stateController?.saveNewDocumentQuotes(chosen.newDocumentQuotes);
        }
      });
    };

    runDocumentSettings = () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      const documentId = panel.currentDocumentId();
      if (documentId === null) {
        layout.pushMessage("Open a document first.");
        return;
      }
      void Promise.all([
        options.api!.getDocumentAttrs(documentId),
        options.api!.getNarrativePerspectives(),
      ]).then(
        ([attrs, response]) => {
          void editDocumentWith(attrs, response.perspectives);
        },
        (error) => reportError("Edit document", error, (text) => layout.pushMessage(text)),
      );
    };

    runDocumentInfo = () => {
      if (!connectivity.isOnline()) {
        layout.pushMessage("Unavailable offline.");
        return;
      }
      const documentId = panel.currentDocumentId();
      if (documentId === null) {
        layout.pushMessage("Open a document first.");
        return;
      }
      void options.api!.getDocumentInfo(documentId).then(
        (info) => {
          void openModal({
            title: "Document info",
            body: `Word count: ${info.word_count}`,
            buttons: [{ label: "Close", value: "close" }],
          });
        },
        (error) => reportError("Document info", error, (text) => layout.pushMessage(text)),
      );
    };

    void boot(options.api, {
      layout,
      panel,
      controller,
      editPanel,
      fileCache,
      connectivity,
      loadDocumentAttrs,
      signOut,
      loadDocumentMentions,
      restoreChapterListFields: (fields) => {
        chapterListFields = fields;
        panel.setChapterListFields(fields);
      },
      restoreAfterHoursStart: (start) => {
        afterHoursStart = start;
      },
      restoreNewDocumentQuotes: (quotes) => {
        newDocumentQuotes = quotes;
      },
    });
  }

  return layout;
}

/** Open the chapter of *documentId* the writer had open last, when it is still in the document. */
async function reopenLastChapter(panel: LeftPanel, editPanel: EditPanel, documentId: string): Promise<void> {
  const chapterId = editPanel.viewStore?.lastChapter(documentId) ?? null;
  if (chapterId === null || panel.titleOf(chapterId) === null) {
    return;
  }
  panel.select(chapterId);
  await editPanel.open(chapterId);
}

interface BootContext {
  layout: AppLayout;
  panel: LeftPanel;
  controller: AppStateController;
  editPanel: EditPanel;
  fileCache: FileCache;
  connectivity: Connectivity;
  loadDocumentAttrs: (documentId: string) => Promise<void>;
  signOut: SignOutFlow;
  loadDocumentMentions: (documentId: string) => void;
  restoreChapterListFields: (fields: ChapterListField[]) => void;
  restoreAfterHoursStart: (start: string) => void;
  restoreNewDocumentQuotes: (quotes: DialogueQuotes) => void;
}

async function boot(api: ApiClient, ctx: BootContext): Promise<void> {
  const {
    layout,
    panel,
    controller,
    editPanel,
    fileCache,
    connectivity,
    loadDocumentAttrs,
    signOut: signOutFlow,
    loadDocumentMentions,
    restoreChapterListFields,
    restoreAfterHoursStart,
    restoreNewDocumentQuotes,
  } = ctx;
  const onMessage = (text: string): void => layout.pushMessage(text);
  const showSignedIn = ({ user, isAdmin }: import("./api/types").Session): void => {
    layout.setUser(user.username, isAdmin);
    editPanel.viewStore = new ChapterViewStore({ user: user.username });
  };
  window.addEventListener("beforeunload", () => editPanel.rememberView());

  const url = new URL(window.location.href);
  const resetToken = url.searchParams.get("reset-password");
  if (resetToken) {
    url.searchParams.delete("reset-password");
    window.history.replaceState(null, "", `${url.pathname}${url.search}${url.hash}`);
    try {
      const reset = await openPasswordResetDialog(api, resetToken, onMessage);
      if (reset) {
        onMessage("Password changed. Sign in with your new password.");
      }
    } catch (error) {
      reportError("Password reset", error, onMessage);
    }
  }

  let config: import("./api/types").AuthConfig;
  try {
    config = await api.getAuthConfig();
  } catch (error) {
    reportError("Backend config", error, onMessage);
    return;
  }

  if (!config.login_required) {
    // Nobody signed in, so there is no session for File → Sign out to end; the entry
    // keeps the inert handler mountShell gave it.
    let session: import("./api/types").Session | null = null;
    try {
      session = await checkSession(api);
    } catch (error) {
      reportError("Check session", error, onMessage);
    }
    if (session) {
      showSignedIn(session);
    }
    await startUp();
    return;
  }

  // One pass per session. Signing out finishes the pass, and the next one opens the
  // gate again, so the editor never needs a reload to get back to a login it can show.
  for (;;) {
    let resume: () => void = () => {};
    const signedOut = new Promise<void>((resolve) => {
      resume = resolve;
    });

    // One call for the whole gate: an existing session, a sign-in, and a forced
    // password change if one is owed.
    const session = await ensureSignedIn(api, { onMessage });
    if (!session) {
      // The user cancelled, or signed out of the change dialog. Stop here rather than
      // carrying on: every request below needs a session, so continuing would fire a
      // burst of guaranteed 401s at a server the user has just declined to talk to.
      signOutFlow.request = () => {};
      return;
    }
    showSignedIn(session);
    const keeper = new SessionKeeper({ refresh: () => api.refreshSession() });
    if (session.sessionExpiresIn !== undefined) {
      keeper.start(session.sessionExpiresIn);
    }

    // An expired session brings the gate back over the editor rather than tearing it
    // down, so unsaved work survives the sign-in.
    let reauthenticating = false;
    setUnauthorizedHandler(() => {
      if (reauthenticating) {
        return;
      }
      reauthenticating = true;
      keeper.stop();
      void signInAgain(api, { onMessage, currentUsername: session.user.username }).then((outcome) => {
        reauthenticating = false;
        if (outcome.kind === "same") {
          layout.setUser(outcome.session.user.username, outcome.session.isAdmin);
          if (outcome.session.sessionExpiresIn !== undefined) {
            keeper.start(outcome.session.sessionExpiresIn);
          }
          onMessage("You are signed in again. Repeat what you were doing.");
        } else if (outcome.kind === "other") {
          window.location.reload();
        } else {
          onMessage("You are signed out. Sign in again to save your work.");
        }
      });
    });

    let ending = false;
    const requestSignOut = (): void => {
      if (ending) {
        return;
      }
      ending = true;
      void confirmUnsaved({
        isDirty: () => editPanel.isDirty(),
        save: () => editPanel.save(),
        confirmLabel: "Save",
        proceed: () => {
          void finishSignOut();
        },
      }).then((resolved) => {
        if (!resolved) {
          // Cancelled: still signed in, so the entry has to work again.
          ending = false;
          signOutFlow.request = requestSignOut;
        }
      });
    };
    signOutFlow.request = requestSignOut;

    const finishSignOut = async (): Promise<void> => {
      try {
        await signOut(api);
      } catch (error) {
        // The server still holds this session, so the editor stays signed in rather
        // than showing a gate that the next request would walk straight back through.
        reportError("Sign out", error, onMessage);
        ending = false;
        signOutFlow.request = requestSignOut;
        return;
      }
      keeper.stop();
      setUnauthorizedHandler(null);
      panel.clear();
      editPanel.rememberView();
      editPanel.viewStore = null;
      editPanel.clear();
      layout.setUser("");
      signOutFlow.request = () => {};
      resume();
    };

    await startUp();
    await signedOut;
  }

  async function startUp(): Promise<void> {
    await fileCache.restore();
    if (fileCache.enabled && !fileCache.isConfigured()) {
      await openFileCacheModal(fileCache, { onMessage });
    }
    const savedState = await controller.load();
    restoreChapterListFields(savedState.chapter_list_fields ?? DEFAULT_CHAPTER_LIST_FIELDS);
    // Raw markdown must be enabled before the view is restored, or a stored raw edit mode falls back to WYSIWYG.
    layout.setRawMarkdownEnabled(savedState.raw_markdown_enabled === true);
    layout.setEditorFont(savedState.editor_font ?? DEFAULT_EDITOR_FONT);
    layout.setEditorFontSize(savedState.editor_font_size ?? DEFAULT_EDITOR_FONT_SIZE);
    restoreAfterHoursStart(savedState.after_hours_start ?? DEFAULT_AFTER_HOURS_START);
    restoreNewDocumentQuotes(savedState.dialogue_quotes ?? DEFAULT_DIALOGUE_QUOTES);
    void controller.syncTimeZone(savedState);
    const language = await defaultProofreadingLanguage(api);
    if (language !== null) {
      editPanel.setLanguage(language);
    }
    await runStartup({
      savedState,
      restoreView: (panelWidths, editMode) =>
        layout.restoreState({ panel_widths: panelWidths, edit_mode: editMode }),
      pickDocument: () => openDocumentPicker(api),
      loadDocument: async (documentId) => {
        await loadDocumentAttrs(documentId);
        await panel.load(documentId);
        loadDocumentMentions(documentId);
        if (connectivity.isOnline()) {
          await controller.saveLastDocument(documentId);
        }
        await reopenLastChapter(panel, editPanel, documentId);
      },
    });
  }
}
