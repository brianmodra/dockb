import "./styles.css";
import { apiBase } from "./api/base";
import { ApiClient } from "./api/client";
import { mountShell } from "./main";

export function bootRenderer(root: HTMLElement | null): void {
  if (!root) {
    return;
  }
  mountShell(root, { api: new ApiClient(apiBase()), bridge: window.dockb });
}

bootRenderer(document.getElementById("app"));