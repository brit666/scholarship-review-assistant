// Document upload, extraction review and confirmation (CLAUDE.md 11.2 and 17.5).
// Shared by the applicant and committee pages. Extracted values are advisory: they are used only after a person confirms them.
// All API data is placed with textContent through the dom.js helpers; nothing here uses markup strings.
import { api } from "./api.js";
import { report } from "./auth.js";
import { button, clear, field, guarded, h, renderValue, setStatus, table } from "./dom.js";

const enc = encodeURIComponent;

export const DOC_LABELS = {
  transcript: "Transcript",
  income_certificate: "Income certificate",
  recommendation_letter: "Recommendation letter",
  national_id: "National ID document",
};

const pct = (c) => (typeof c === "number" ? Math.round(c * 100) + "%" : "-");

// Builds the documents section for one application.
// canUpload: applicant only. appStatus: uploads and confirmations are open only while "submitted" (the server enforces this too).
export async function documentsPanel(appId, { canUpload = false, appStatus = "" } = {}) {
  const open = appStatus === "submitted";
  const list = h("div", { "aria-live": "polite" });
  const detail = h("div");

  async function loadList() {
    const docs = await api("GET", "/applications/" + enc(appId) + "/documents");
    clear(list);
    if (docs.length === 0) {
      list.append(h("p", { class: "muted", text: "No documents uploaded yet." }));
      return;
    }
    list.append(h("div", { class: "table-wrap" }, table(
      ["Document", "Upload status", "Extraction", "Pages", "Size (bytes)", ""],
      docs.map((d) => [
        DOC_LABELS[d.doc_type] || d.doc_type,
        h("span", { class: "badge", text: d.status }),
        d.extraction_status || "-",
        d.page_count ?? "-",
        d.size_bytes,
        h("span", {}, d.parse_error ? "Rejected: " + d.parse_error + " " : "",
          d.injection_flagged ? h("span", { class: "flag", text: "Flagged" }) : "",
          d.status === "extracted" || d.status === "manual_route" || d.status === "parsed"
            ? button("Show fields", guarded(() => showExtraction(d.id, d.doc_type), report), "secondary") : ""),
      ]),
    )));
  }

  async function showExtraction(docId, docType) {
    clear(detail);
    const r = await api("GET", "/documents/" + enc(docId) + "/extraction");
    const ex = r.extraction;
    const box = h("section", { class: "panel", "aria-label": "Extracted fields" },
      h("h4", { text: "Fields from " + (DOC_LABELS[docType] || docType) }),
      h("p", { class: "muted", text: "Advisory: these values come from the document and are not used until you confirm them." }));
    detail.append(box);
    if (!ex) {
      box.append(h("p", { class: "muted", text: "No extraction yet (document status: " + r.document_status + ")." }));
      return;
    }
    box.append(h("p", {}, "Provider ", h("code", { text: ex.provider || "-" }), " | model ", h("code", { text: ex.model_version || "-" }),
      " | prompt ", h("code", { text: ex.prompt_version || "-" }), " | confirmation ", h("span", { class: "badge", text: ex.status })));
    if (ex.injection_flagged) {
      box.append(h("p", { class: "flag", text: "Instruction-like text was found in this document. It was flagged for reviewer attention; no result was changed because of it." }));
    }
    if (ex.route_reason) box.append(h("p", { class: "muted", text: "Some fields need manual entry: " + ex.route_reason }));

    const confidence = ex.confidence || {};
    const spans = ex.source_spans || {};
    box.append(h("div", { class: "table-wrap" }, table(
      ["Field", "Suggested value", "Confidence", "Source", "Where in the document", "Status"],
      ex.fields_allowed.map((name) => {
        const f = (ex.fields || {})[name] || {};
        return [name, renderValue(f.value ?? null), pct(confidence[name]), f.source || "-", renderValue(spans[name] ?? null),
          [f.status || "not found", f.reason ? " (" + f.reason + ")" : ""]];
      }),
    )));

    if (!open) {
      box.append(h("p", { class: "muted", text: "Confirmation is closed because the application is no longer in submitted status." }));
      return;
    }
    const inputs = {};
    const form = h("form", { "aria-label": "Confirm extracted fields" });
    for (const name of ex.fields_allowed) {
      const f = (ex.fields || {})[name] || {};
      const input = h("input", { value: f.value == null ? "" : String(f.value), maxlength: 64, autocomplete: "off" });
      inputs[name] = input;
      form.append(field(name, input, "Leave empty to skip. You may type the value by hand."));
    }
    form.append(h("button", { type: "submit", text: "Confirm values" }));
    form.addEventListener("submit", guarded(async (e) => {
      e.preventDefault();
      const values = {};
      for (const [name, input] of Object.entries(inputs)) {
        const v = input.value.trim();
        if (v !== "") values[name] = v;
      }
      if (Object.keys(values).length === 0) return setStatus("Enter at least one value to confirm.", "error");
      await api("POST", "/documents/" + enc(docId) + "/extraction/confirm", { body: { expected_version: ex.version, values } });
      setStatus("Confirmed: " + Object.keys(values).join(", ") + ".", "ok");
      await Promise.all([showExtraction(docId, docType), loadList()]);
    }, report));
    box.append(form);
  }

  const section = h("section", { class: "panel", "aria-label": "Documents" },
    h("h3", { text: "Documents" }));

  if (canUpload) {
    if (open) {
      const sel = h("select", {}, Object.entries(DOC_LABELS).map(([v, t]) => h("option", { value: v, text: t })));
      const file = h("input", { type: "file", accept: "application/pdf,image/png,image/jpeg", required: true });
      const form = h("form", { "aria-label": "Upload a document" },
        field("Document type", sel),
        field("File (PDF, PNG or JPG)", file, "The server checks the file contents, not the file name."),
        h("button", { type: "submit", text: "Upload document" }));
      form.addEventListener("submit", guarded(async (e) => {
        e.preventDefault();
        const chosen = file.files && file.files[0];
        if (!chosen) return setStatus("Choose a file first.", "error");
        const body = new FormData();
        body.append("doc_type", sel.value);
        body.append("file", chosen);
        const r = await api("POST", "/applications/" + enc(appId) + "/documents", { body });
        form.reset();
        setStatus("Upload accepted (" + r.status + "). Processing runs in the background; press Refresh to see progress.", "ok");
        await loadList();
      }, report));
      section.append(form);
    } else {
      section.append(h("p", { class: "muted", text: "Uploads are closed because the application has been validated." }));
    }
  }

  section.append(
    h("p", { class: "muted", text: "Extracted values are advisory suggestions. Eligibility uses a value only after a person confirms it." }),
    h("div", { class: "row" }, button("Refresh list", guarded(loadList, report), "secondary")),
    list, detail);
  await loadList();
  return section;
}
