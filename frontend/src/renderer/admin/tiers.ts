const TIER_NAMES: Record<string, string> = {
  default: "Standard",
  flex: "Flex",
  // A call is stored as `auto` when it asked for no tier and OpenAI did not say which one it used.
  auto: "Not known",
};

/** What the page calls the OpenAI service tier *tier*; one that has no name here is shown as OpenAI names it. */
export function tierName(tier: string): string {
  return TIER_NAMES[tier] ?? tier;
}
