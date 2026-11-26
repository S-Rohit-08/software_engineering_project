let projectId = null;
let authRequired = false;
const API_TOKEN_KEY = "finreq-api-token";
const $ = (selector) => document.querySelector(selector);
const escapeHtml = (value) => String(value ?? "").replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" }[char]));
function toast(message) { const node = $("#toast"); node.textContent = message; node.classList.add("show"); setTimeout(() => node.classList.remove("show"), 3200); }
async function request(url, options = {}) {
  const headers = new Headers(options.headers || {});
  const token = sessionStorage.getItem(API_TOKEN_KEY);
  if (token) headers.set("X-API-Key", token);
  const response = await fetch(url, { ...options, headers });
  if (!response.ok) { const body = await response.json().catch(() => ({})); if (response.status === 401 && authRequired) clearAuthentication(); throw new Error(body.detail || "Request failed"); }
  if (response.status === 204) return null;
  return response.json();
}
function clearAuthentication() { sessionStorage.removeItem(API_TOKEN_KEY); $("#authIdentity").textContent = ""; $("#authLogout").classList.add("is-hidden"); $("#authPanel").classList.remove("is-hidden"); }
function showAuthenticatedUser(user) { $("#authIdentity").textContent = `${user.username} | ${user.role.replaceAll("_", " ")}`; $("#authLogout").classList.toggle("is-hidden", !authRequired); $("#authPanel").classList.add("is-hidden"); }
async function initializeAuthentication() {
  const config = await request("/api/auth/status"); authRequired = config.auth_required;
  if (!authRequired) { $("#authIdentity").textContent = ""; return; }
  $("#authPanel").classList.remove("is-hidden");
  const token = sessionStorage.getItem(API_TOKEN_KEY); if (!token) return;
  try { showAuthenticatedUser(await request("/api/auth/session")); }
  catch (_) { sessionStorage.removeItem(API_TOKEN_KEY); $("#authMessage").textContent = "Your access key is invalid. Please try again."; }
}
async function downloadProtected(event, link) {
  if (!authRequired) return;
  event.preventDefault();
  const token = sessionStorage.getItem(API_TOKEN_KEY);
  if (!token) { toast("Sign in to download this file."); return; }
  try {
    const response = await fetch(link.href, { headers: { "X-API-Key": token } });
    if (!response.ok) { const body = await response.json().catch(() => ({})); if (response.status === 401) clearAuthentication(); throw new Error(body.detail || "Download failed"); }
    const blob = await response.blob(); const url = URL.createObjectURL(blob); const temp = document.createElement("a");
    temp.href = url; temp.download = response.headers.get("content-disposition")?.match(/filename="?([^";]+)"?/i)?.[1] || "finreq-export.json";
    document.body.append(temp); temp.click(); temp.remove(); URL.revokeObjectURL(url);
  } catch (error) { toast(error.message); }
}
function unlockWorkspaceSection(sectionId) { const link = document.querySelector(`.nav-link[data-target="${sectionId}"]`); if (!link) return; link.classList.remove("is-locked"); link.removeAttribute("aria-disabled"); }
function displayDocuments(documents, rag) { $("#documentList").innerHTML = documents.map((doc) => `<div class="doc-row"><strong>${escapeHtml(doc.name)}</strong><small>${escapeHtml(doc.source_type || "Project source")} · ${doc.chunks} source passages${doc.version ? ` · ${escapeHtml(doc.version)}` : ""}</small></div>`).join(""); const drafting = rag.generation_mode?.startsWith("LLM") ? "AI-assisted drafting" : "Evidence-based drafting"; $("#ragSummary").innerHTML = `<span>${rag.indexed_chunks} source passages indexed</span><span>Search model: ${escapeHtml(rag.embedding_model)}</span><span>Project-specific source search</span><span>${drafting}</span>`; $("#documentsPanel").classList.remove("is-hidden"); unlockWorkspaceSection("documentsPanel"); }
function displayRetrievedEvidence(result) { const list = $("#retrievalResults"); list.innerHTML = result.matches.length ? result.matches.map((match) => `<article class="retrieval-match"><div><span class="field-label">Source reference · ${escapeHtml(match.document_name)} / ${escapeHtml(match.id)}</span><p>${escapeHtml(match.text)}</p></div><strong>${Math.round(match.relevance * 100)}%</strong></article>`).join("") : "<p class=\"muted\">No matching source passages found.</p>"; $("#retrievalCount").textContent = `${result.count} result(s)`; }
function displayRequirements(project) { const list = $("#requirementsList"); list.innerHTML = project.requirements.map((req) => `<article class="requirement"><div class="requirement-head"><div><span class="req-id">${escapeHtml(req.id)}</span><h3>${escapeHtml(req.statement)}</h3><div class="tags">${req.categories.map((category) => `<span class="tag">${escapeHtml(category)}</span>`).join("")}</div></div><select class="status" data-id="${escapeHtml(req.id)}" data-saved-status="${escapeHtml(req.approval_status)}" aria-label="Approval status for ${escapeHtml(req.id)}">${["Draft", "Needs review", "Approved", "Rejected"].map((status) => `<option ${req.approval_status === status ? "selected" : ""}>${status}</option>`).join("")}</select></div><div class="requirement-grid"><div><span class="field-label">Business justification</span><p>${escapeHtml(req.business_justification)}</p></div><div><span class="field-label">Draft confidence · risk · priority</span><p>${Math.round(req.confidence * 100)}% confidence · ${escapeHtml(req.risk_level)} risk · ${escapeHtml(req.priority)}</p></div><div><span class="field-label">Acceptance criteria</span><p>${req.acceptance_criteria.map(escapeHtml).join("<br>")}</p></div><div><span class="field-label">Why it was proposed</span><p>${escapeHtml(req.reasoning)}</p></div></div>${req.compliance_mappings?.length ? `<div class="evidence"><span class="field-label">Reviewable control suggestions · confirm applicability</span><p>${req.compliance_mappings.map((mapping) => `${escapeHtml(mapping.control_id)} · ${escapeHtml(mapping.source_title)} · ${escapeHtml(mapping.rationale)} <span class="muted">(${escapeHtml(mapping.jurisdiction)})</span>${mapping.source_url ? ` <a href="${escapeHtml(mapping.source_url)}" target="_blank" rel="noopener">Source</a>` : ""}`).join("<br>")}</p></div>` : ""}${req.evidence.map((evidence) => `<div class="evidence"><span class="field-label">Evidence · ${escapeHtml(evidence.document_name)} / ${escapeHtml(evidence.chunk_id)}${evidence.source_version ? ` · ${escapeHtml(evidence.source_version)}` : ""}</span><p>${escapeHtml(evidence.excerpt)}${evidence.source_url ? ` <a href="${escapeHtml(evidence.source_url)}" target="_blank" rel="noopener">View source</a>` : ""}</p></div>`).join("")}</article>`).join(""); $("#requirementCount").textContent = `${project.requirements.length} requirement(s) · ${project.risks?.length || 0} risk(s) for review`; $("#requirementsPanel").classList.remove("is-hidden"); unlockWorkspaceSection("requirementsPanel"); list.querySelectorAll("select").forEach((select) => select.addEventListener("change", async () => { const data = new FormData(); data.append("status", select.value); try { const result = await request(`/api/projects/${projectId}/requirements/${select.dataset.id}/approval`, { method: "POST", body: data }); select.value = result.requirement.approval_status; select.dataset.savedStatus = result.requirement.approval_status; toast(result.pending_roles.length ? `Approval saved. Pending roles: ${result.pending_roles.join(", ")}.` : "Requirement approval complete."); } catch (error) { select.value = select.dataset.savedStatus; toast(error.message); } })); }
function displayAgentRuns(runs = []) { const panel = $("#agentActivityPanel"); const list = $("#agentRunList"); if (!runs.length) return; list.innerHTML = runs.map((run) => { const provider = run.model?.toLowerCase().startsWith("gemini") ? "Google Gemini" : run.provider === "OpenAI-compatible endpoint" ? "Configured AI provider" : run.provider; const provenance = [provider, run.model ? `Model ${run.model}` : ""].filter(Boolean).join(" · "); const timestamp = run.at ? new Date(run.at).toLocaleString() : ""; return `<article class="agent-run"><span class="run-check" aria-hidden="true">&#10003;</span><div><strong>${escapeHtml(run.agent)}</strong><small>${escapeHtml(run.responsibility)} | ${escapeHtml(run.status)}</small>${provenance ? `<small class="muted">${escapeHtml(provenance)}</small>` : ""}<p>${escapeHtml(run.output)}</p>${timestamp ? `<small class="muted">${escapeHtml(timestamp)}</small>` : ""}</div></article>`; }).join(""); panel.classList.remove("is-hidden"); }
function displaySdlc(sdlc) { $("#sdlcResult").innerHTML = `<div class="sdlc-overview"><div><p class="eyebrow">Recommended delivery model</p><h3>${escapeHtml(sdlc.recommended_sdlc)}</h3><p>${escapeHtml(sdlc.justification)}</p><p id="sdlcApprovalStatus" class="muted">Review status: ${escapeHtml(sdlc.approval_status || "Needs review")}</p><div class="question-actions"><button class="button button-secondary sdlc-decision" data-decision="Approved" type="button">Approve recommendation</button><button class="button button-quiet sdlc-decision" data-decision="Needs review" type="button">Return for review</button></div></div><div class="rankings"><p class="eyebrow">Relative fit score (out of 100)</p>${sdlc.options.map((option) => `<div class="ranking"><span>${escapeHtml(option.name)}</span><div class="bar"><span style="width:${option.score}%"></span></div><strong>${option.score} / 100</strong></div>`).join("")}</div></div><div class="workflow"><p class="eyebrow">Decision factors</p><div class="factor-grid">${sdlc.factors.map((factor) => `<div class="factor"><h4>${escapeHtml(factor.name)}</h4><strong>${escapeHtml(factor.value)}</strong><p>${escapeHtml(factor.rationale)}</p>${factor.requirement_ids.length ? `<small>Linked: ${escapeHtml(factor.requirement_ids.join(", "))}</small>` : ""}</div>`).join("")}</div></div><div class="workflow"><p class="eyebrow">Suggested project workflow</p><div class="workflow-grid">${sdlc.workflow.map((phase) => `<div class="phase"><h4>${escapeHtml(phase.phase)}</h4><p>${escapeHtml(phase.activities.join(" · "))}</p><p><strong>Decision gate:</strong> ${escapeHtml(phase.gate)}</p></div>`).join("")}</div></div>`; unlockWorkspaceSection("sdlcPanel"); document.querySelectorAll(".sdlc-decision").forEach((button) => button.addEventListener("click", async () => { const data = new FormData(); data.append("status", button.dataset.decision); try { const result = await request(`/api/projects/${projectId}/sdlc/approval`, { method: "POST", body: data }); $("#sdlcApprovalStatus").textContent = `Review status: ${result.approval_status}`; toast(result.pending_roles.length ? `Decision saved. Pending roles: ${result.pending_roles.join(", ")}.` : `Delivery approach decision recorded: ${result.approval_status}.`); } catch (error) { toast(error.message); } })); }
$("#projectBriefForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const context = $("#functionality").value.trim();
  if (context.length < 3) { toast("Describe the project in at least three characters."); return; }
  const button = event.currentTarget.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const data = new FormData();
    data.append("functionality", context);
    data.append("sector", "Financial services");
    data.append("jurisdiction", "Cross-jurisdictional");
    data.append("stakeholder_input", JSON.stringify({ "Project context": context }));
    data.append("source_metadata", "[]");
    [...$("#files").files].forEach((file) => data.append("files", file));
    const result = await request("/api/projects", { method: "POST", body: data });
    projectId = result.project_id;
    $("#projectState").innerHTML = "<i></i>Project created";
    $("#projectState").classList.add("is-ready");
    $("#exportLink").href = `/api/projects/${projectId}/export`;
    $("#srsLink").href = `/api/projects/${projectId}/srs.docx`;
    $("#artefactsLink").href = `/api/projects/${projectId}/artefacts`;
    $("#exportLink").classList.remove("is-hidden");
    $("#deleteProject").classList.remove("is-hidden");
    const status = await request("/api/rag/status");
    displayDocuments(result.documents, { ...result.rag, generation_mode: status.generation_mode });
    displayRetrievedEvidence(await request(`/api/projects/${projectId}/retrieval`));
    $("#documentsPanel").scrollIntoView({ behavior: "smooth", block: "start" });
    toast("Project created. Source material is ready for review.");
  } catch (error) { toast(error.message); }
  finally { button.disabled = false; }
});
$("#authForm").addEventListener("submit", async (event) => {
  event.preventDefault(); const token = $("#authToken").value.trim(); sessionStorage.setItem(API_TOKEN_KEY, token); $("#authMessage").textContent = "Checking token...";
  try { showAuthenticatedUser(await request("/api/auth/session")); $("#authToken").value = ""; $("#authMessage").textContent = ""; }
  catch (error) { sessionStorage.removeItem(API_TOKEN_KEY); $("#authMessage").textContent = error.message; }
});
$("#authLogout").addEventListener("click", () => { sessionStorage.removeItem(API_TOKEN_KEY); window.location.reload(); });
$("#exportLink").addEventListener("click", (event) => downloadProtected(event, event.currentTarget));
$("#srsLink").addEventListener("click", (event) => downloadProtected(event, event.currentTarget));
$("#artefactsLink").addEventListener("click", (event) => downloadProtected(event, event.currentTarget));
$("#deleteProject").addEventListener("click", async () => { if (!projectId) return; if (!window.confirm(`Permanently delete project ${projectId}, its source documents, and its search data? This cannot be undone.`)) return; const button = $("#deleteProject"); button.disabled = true; try { await request(`/api/projects/${projectId}`, { method: "DELETE" }); projectId = null; toast("Project and source data deleted."); window.location.reload(); } catch (error) { toast(error.message); button.disabled = false; } });
initializeAuthentication().catch((error) => { $("#authMessage").textContent = error.message; });

$("#retrieveButton").addEventListener("click", async () => { if (!projectId) return; const button = $("#retrieveButton"); button.disabled = true; try { const query = $("#retrievalQuery").value.trim() || $("#functionality").value.trim(); displayRetrievedEvidence(await request(`/api/projects/${projectId}/retrieval?query=${encodeURIComponent(query)}`)); } catch (error) { toast(error.message); } finally { button.disabled = false; } });
$("#generateButton").addEventListener("click", async () => { if (!projectId) return; const button = $("#generateButton"); button.disabled = true; try { const project = await request(`/api/projects/${projectId}/requirements`, { method: "POST" }); displayRequirements(project); displayAgentRuns(project.agent_runs); $("#srsLink").classList.remove("is-hidden"); $("#artefactsLink").classList.remove("is-hidden"); $("#sdlcPanel").classList.remove("is-hidden"); unlockWorkspaceSection("sdlcPanel"); $("#requirementsPanel").scrollIntoView({ behavior: "smooth", block: "start" }); toast("Your SRS and analysis data are ready to download."); } catch (error) { toast(error.message); } finally { button.disabled = false; } });
$("#sdlcButton").addEventListener("click", async () => { if (!projectId) return; const button = $("#sdlcButton"); button.disabled = true; try { displaySdlc(await request(`/api/projects/${projectId}/sdlc`, { method: "POST" })); const project = await request(`/api/projects/${projectId}`); displayAgentRuns(project.agent_runs); toast("Your delivery recommendation is ready for review."); } catch (error) { toast(error.message); } finally { button.disabled = false; } });

function setTheme(theme) { document.documentElement.dataset.theme = theme; const button = $("#themeToggle"); const nextTheme = theme === "dark" ? "light" : "dark"; const label = `Switch to ${nextTheme} mode`; button.setAttribute("aria-label", label); button.setAttribute("title", label); button.setAttribute("aria-pressed", String(theme === "dark")); button.querySelector(".theme-label").textContent = `${nextTheme[0].toUpperCase()}${nextTheme.slice(1)} mode`; try { localStorage.setItem("finreq-theme", theme); } catch (_) { /* The theme still applies for this page view. */ } }
const initialTheme = (() => { try { const saved = localStorage.getItem("finreq-theme"); if (saved === "dark" || saved === "light") return saved; } catch (_) { /* Continue with system preference. */ } return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"; })();
setTheme(initialTheme);
$("#themeToggle").addEventListener("click", () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark"));
document.querySelectorAll(".nav-link").forEach((link) => link.addEventListener("click", (event) => { if (link.getAttribute("aria-disabled") === "true") { event.preventDefault(); return; } document.querySelectorAll(".nav-link").forEach((item) => item.classList.remove("is-current")); link.classList.add("is-current"); }));
