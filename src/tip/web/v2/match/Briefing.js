// The naming decision at the start of a match, as the classic name form asks it: a name, and
// (when request.needs asks) a backstory and a secret. The naming rules come from the prompt.
//   <NameForm request onSubmit busy words />
import { html, useState } from "../../vendor/htm-preact-standalone-3.1.1.mjs";
import { Keywords } from "../../components/Keywords.js";
import { Btn } from "../ui/kit.js";

function nameRules(request) {
  const text = `${request.system || ""}\n${request.user || ""}`;
  const at = text.indexOf("Choose it with that in mind:");
  if (at < 0) return [];
  const out = [];
  for (const line of text.slice(at).split("\n").slice(1)) {
    if (!line.startsWith("- ")) break;
    out.push(line.slice(2));
  }
  return out;
}

export function NameForm({ request, onSubmit, busy, words }) {
  const [name, setName] = useState("");
  const [backstory, setBackstory] = useState("");
  const [secret, setSecret] = useState("");
  const rules = nameRules(request);
  const needs = request.needs || [];
  const needBackstory = needs.includes("backstory");
  const needSecret = needs.includes("secret");
  const ready = name.trim() && (!needBackstory || backstory.trim()) && (!needSecret || secret.trim());
  const submit = (e) => {
    e.preventDefault();
    const out = { name: name.trim() };
    if (needBackstory) out.backstory = backstory.trim();
    if (needSecret) out.secret = secret.trim();
    onSubmit(out);
  };
  return html`<form class="ip-nameform" onSubmit=${submit}>
    <p class="ip-hint">Everyone sees this name next to your color for the whole game.</p>
    ${rules.length > 0 && html`<ul class="ip-rules">${rules.map((r, i) => html`<li key=${i}>${r}</li>`)}</ul>`}
    ${Object.keys(words || {}).length > 0 && html`<div class="ip-ideas"><${Keywords} words=${words} heading="Ideas for your character" /></div>`}
    <label class="ip-field"><span class="ip-field-label">Your name</span>
      <input id="ip-name" type="text" value=${name} maxlength="40" autocomplete="off" onInput=${(e) => setName(e.currentTarget.value)} /></label>
    ${needBackstory && html`<label class="ip-field"><span class="ip-field-label">Backstory <span class="ip-dim">(only you see this; about 150 words is plenty)</span></span>
      <textarea rows="5" value=${backstory} onInput=${(e) => setBackstory(e.currentTarget.value)}></textarea></label>`}
    ${needSecret && html`<label class="ip-field"><span class="ip-field-label">Your secret <span class="ip-dim">(why you work against the crew; only you see this)</span></span>
      <textarea rows="3" value=${secret} onInput=${(e) => setSecret(e.currentTarget.value)}></textarea></label>`}
    <div class="ip-stage-actions"><${Btn} type="submit" variant="primary" icon="person" disabled=${busy || !ready}>Use this name</${Btn}></div>
  </form>`;
}
