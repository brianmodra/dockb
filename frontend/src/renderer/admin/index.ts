import "../styles.css";
import "./admin.css";
import { apiBase } from "../api/base";
import { ApiClient } from "../api/client";
import { mountAdminPage } from "./adminPage";

const root = document.getElementById("admin");
if (root !== null) {
  void mountAdminPage(root, new ApiClient(apiBase()));
}
