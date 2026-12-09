/** Commands typed in the prompt box: a prompt starting with `/` runs here and is never sent to the model. */

export interface PromptCommand {
  description: string;
  run: () => void;
}

/** Run the command *prompt* names, or list the commands when there is no such one. False when *prompt* is no command. */
export function runPromptCommand(
  prompt: string,
  commands: ReadonlyMap<string, PromptCommand>,
  onMessage: (text: string) => void,
): boolean {
  if (!prompt.startsWith("/")) {
    return false;
  }
  const typedName = prompt.split(/\s/, 1)[0];
  const command = commands.get(typedName);
  if (command === undefined) {
    const known = Array.from(commands, ([name, { description }]) => `${name} — ${description}`);
    onMessage([`Unknown command "${typedName}". The commands are:`, ...known].join("\n"));
  } else {
    command.run();
  }
  return true;
}
