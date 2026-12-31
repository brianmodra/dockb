import type { ApiClient } from "../api/client";
import type { CharacterVoice } from "../api/types";
import { reportError } from "../log";
import { noSuchCharacter } from "./voiceFilter";

const PROGRESS_INTERVAL_MS = 2000;

export interface AnalyseVoiceDeps {
  api: Pick<ApiClient, "startVoiceAnalysis" | "getVoiceAnalysisProgress" | "getVoices" | "matchCharacter">;
  documentId: () => string | null;
  onMessage: (text: string) => void;
  /** Shows *lines* in the response area. */
  showLines: (lines: string[]) => void;
  /** Waits between two questions about the progress. */
  wait?: () => Promise<void>;
}

interface Character {
  id: string;
  title: string;
}

/** The `/analyse-voice` command: analyse the character called *name*, or everybody when it is blank, and describe them. */
export async function analyseNamedVoice(deps: AnalyseVoiceDeps, name: string): Promise<void> {
  const documentId = deps.documentId();
  if (documentId === null) {
    deps.onMessage("Open a document to analyse its characters' voices.");
    return;
  }
  let character: Character | null = null;
  if (name !== "") {
    try {
      character = await deps.api.matchCharacter(documentId, name);
    } catch (error) {
      reportError("Analyse voice", error, deps.onMessage);
      return;
    }
    if (deps.documentId() !== documentId) {
      return;
    }
    if (character === null) {
      deps.showLines([noSuchCharacter(name)]);
      return;
    }
  }
  const voices = await analyseVoice(deps, character);
  if (voices !== null) {
    deps.showLines(voices.map((voice) => voice.description));
  }
}

/**
 * Analyse how *character* speaks, or every character when it is null, and answer the voices once that is finished.
 * Null when there is none to show: the analysis failed, scored no line, or another document was opened meanwhile.
 */
export async function analyseVoice(deps: AnalyseVoiceDeps, character: Character | null): Promise<CharacterVoice[] | null> {
  const { api, onMessage, showLines } = deps;
  const documentId = deps.documentId();
  if (documentId === null) {
    return null;
  }
  try {
    await api.startVoiceAnalysis(documentId, character?.id ?? null);
    onMessage(`Analysing ${character === null ? "every character's voice" : `the voice of ${character.title}`}. You can go on working.`);
    if (!(await isFinished(deps, documentId))) {
      return null;
    }
    const voices = await api.getVoices(documentId, character?.id ?? null);
    if (deps.documentId() !== documentId) {
      return null;
    }
    if (voices.length === 0) {
      showLines(["No line could be scored, so there is no voice to describe."]);
      return null;
    }
    return voices;
  } catch (error) {
    reportError("Analyse voice", error, onMessage);
    return null;
  }
}

/** Report the progress until the analysis ends. False when it did not finish, or another document was opened. */
async function isFinished(
  { api, documentId: openDocument, onMessage, wait = waitForProgress }: AnalyseVoiceDeps,
  documentId: string,
): Promise<boolean> {
  let reported = 0;
  while (openDocument() === documentId) {
    const { state, done, total } = await api.getVoiceAnalysisProgress(documentId);
    if (state === "finished") {
      onMessage("Voice analysis finished.");
      return true;
    }
    if (state === "failed") {
      onMessage("The voice analysis failed. The scores it had stored are kept, so running it again goes on from there.");
      return false;
    }
    if (state === "none") {
      onMessage("The server restarted during the voice analysis. Run it again to go on from there.");
      return false;
    }
    if (done > reported) {
      reported = done;
      onMessage(`Analysed ${done.toLocaleString()} of ${total.toLocaleString()} lines.`);
    }
    await wait();
  }
  return false;
}

function waitForProgress(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, PROGRESS_INTERVAL_MS));
}
