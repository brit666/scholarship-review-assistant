import { api, describe } from "./api.js";
import { $, clear, h, setStatus, table } from "./dom.js";

async function show(id) {
  const res = await api("GET", "/public/scholarships/" + encodeURIComponent(id) + "/awards", { auth: false });
  const box = $("awards");
  clear(box);
  if (res.awards.length === 0) {
    box.append(h("p", { class: "muted", text: "No awards have been published for this scholarship." }));
    return;
  }
  box.append(h("div", { class: "table-wrap" }, table(
    ["Award reference", "Programme", "Amount"],
    res.awards.map((a) => [a.award_ref, a.programme, a.amount]),
  )));
}

$("lookup").addEventListener("submit", async (e) => {
  e.preventDefault();
  try {
    setStatus("");
    await show($("sid").value.trim());
  } catch (err) {
    setStatus(describe(err), "error");
  }
});

const fromUrl = new URLSearchParams(location.search).get("s");
if (fromUrl) {
  $("sid").value = fromUrl;
  show(fromUrl).catch((err) => setStatus(describe(err), "error"));
}
