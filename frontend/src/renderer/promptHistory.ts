/** The prompts and commands submitted since the app was opened, for recalling into the chat box. */
export class PromptHistory {
  private readonly prompts: string[] = [];
  /** The recalled prompt's index; one past the last while the box holds the writer's own text. */
  private position = 0;
  private draft = "";

  add(prompt: string): void {
    if (prompt !== this.prompts.at(-1)) {
      this.prompts.push(prompt);
    }
    this.position = this.prompts.length;
  }

  /** The prompt before the one last recalled, or null when there is none. *current* is what the box holds now. */
  older(current: string): string | null {
    if (this.position === 0) {
      return null;
    }
    if (this.position === this.prompts.length) {
      this.draft = current;
    }
    this.position -= 1;
    return this.prompts[this.position];
  }

  /** The prompt after the one last recalled, then the text the first recall replaced, then null. */
  newer(): string | null {
    if (this.position === this.prompts.length) {
      return null;
    }
    this.position += 1;
    return this.position === this.prompts.length ? this.draft : this.prompts[this.position];
  }
}
