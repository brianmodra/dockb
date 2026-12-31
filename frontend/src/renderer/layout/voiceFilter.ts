import type { CharacterVoice } from "../api/types";

const DAY_MS = 24 * 60 * 60 * 1000;
const STALE_DAYS = 7;

/** What the response area says about a Voice filter for *asked*, or for every character when that is null. */
export function voiceFilterLines(voices: CharacterVoice[], asked: string | null, now: number): string[] {
  if (voices.length === 0) {
    return [
      asked === null
        ? "No character's voice has been analysed yet. Type /analyse-voice to analyse every character."
        : `The voice of ${asked} has not been analysed yet. Right-click their chapter and choose Analyse voice, or type /analyse-voice ${asked}.`,
    ];
  }
  return [
    ...voices.flatMap((voice) => ageWarning(voice, now)),
    ...voices.filter((voice) => asked !== null || voice.wavering.length > 0).map(summary),
    ...(asked === null && voices.every((voice) => voice.wavering.length === 0) ? ["No analysed voice wavers."] : []),
  ];
}

export function noSuchCharacter(name: string): string {
  return `No character is called “${name}”.`;
}

/** The note on each wavering line, by its utterance. */
export function voiceNotes(voices: CharacterVoice[]): Map<string, string> {
  return new Map(voices.flatMap((voice) => voice.wavering.map((line) => [line.utterance_id, line.note] as const)));
}

export function waveringChapters(voices: CharacterVoice[]): Set<string> {
  return new Set(voices.flatMap((voice) => voice.wavering.map((line) => line.chapter_id)));
}

function ageWarning(voice: CharacterVoice, now: number): string[] {
  const days = Math.floor((now - Date.parse(voice.analysed_at)) / DAY_MS);
  if (days < STALE_DAYS) {
    return [];
  }
  const since =
    voice.unscored_lines === 0
      ? "None of their lines have changed since."
      : `${counted(voice.unscored_lines, "line")} ${voice.unscored_lines === 1 ? "is" : "are"} new or changed since.`;
  return [`Warning: the voice of ${voice.title} was last analysed ${days} days ago. ${since}`];
}

function summary(voice: CharacterVoice): string {
  if (voice.wavering.length === 0) {
    return `The voice of ${voice.title} does not waver in any line.`;
  }
  const chapters = counted(waveringChapters([voice]).size, "chapter");
  return `The voice of ${voice.title} wavers in ${counted(voice.wavering.length, "line")} of ${chapters}. Point at a marked line to read how.`;
}

function counted(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}
