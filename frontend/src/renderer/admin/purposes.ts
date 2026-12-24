const PURPOSE_NAMES: Record<string, string> = {
  chat: "Chat",
  pov: "POV",
  attribution: "Attribution",
  pronouns: "Pronouns",
  "mention-judge": "Mention judge",
};

/** What the page calls *purpose*; one that has no name here yet is shown as the server sends it. */
export function purposeName(purpose: string): string {
  return PURPOSE_NAMES[purpose] ?? purpose;
}
