#!/usr/bin/env python3
"""
RAX WebUI — single-file FastAPI server with embedded HTML frontend.

Endpoints:
  GET  /                    → WebUI
  GET  /api/projects        → OFS project list with bidders
  GET  /api/health          → DB mode, model, status
  POST /api/search          → RAG search (query + filters)
  POST /rag/search          → Legacy API (same as /api/search)

Run:
  uv run uvicorn serve_rag:app --host 0.0.0.0 --port 8000 --reload
"""
from __future__ import annotations

import logging
from typing import Optional, Dict, Any, List

from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
import threading

import importlib.metadata as _metadata
import psycopg2
from rax.config import get_db_connection_string
from rax.rag.synthesis import RAGSynthesizer
from rax.embed.embadder import validate_and_normalize_filters
from ragask import parse_filter_string

logger = logging.getLogger(__name__)

try:
    _VERSION = _metadata.version("rax")
except Exception:
    _VERSION = "0.3.2"
app = FastAPI(title="RAX", version=_VERSION)

# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class RagSearchRequest(BaseModel):
    query: str = Field(..., description="User question")
    limit: int = Field(5, ge=1, le=50, description="Max chunks to retrieve")
    filter: Optional[str] = Field(None, description="Filter: project(@bieter)(@doc)")
    scope: str = Field("all", description="Scope: all|project|bidders|document")
    fp: bool = Field(False, description="Alias for scope=project")
    fb: bool = Field(False, description="Alias for scope=bidders")


# ---------------------------------------------------------------------------
# Init synthesizer
# ---------------------------------------------------------------------------

try:
    _synth = RAGSynthesizer()
    _mode = "db"
except Exception as e:
    logger.warning(f"DB credentials not available, running in local-fallback mode: {e}")
    _synth = RAGSynthesizer(None)
    _mode = "local-fallback"


def _resolve_scope(scope: str, fp: bool, fb: bool) -> str:
    """Resolve effective scope from parameters."""
    if fp:
        return "project"
    if fb:
        return "bidders"
    return scope


def _build_filters(filter_str: Optional[str], scope: str = "all", fp: bool = False, fb: bool = False) -> Dict[str, Any]:
    scope = _resolve_scope(scope, fp, fb)
    raw_filters: Dict[str, Any] = {}
    if filter_str:
        raw_filters.update(parse_filter_string(filter_str, scope))
    # Apply scope semantics
    from ragask import _apply_scope
    raw_filters = _apply_scope(raw_filters, scope)
    return validate_and_normalize_filters(raw_filters)


# ---------------------------------------------------------------------------
# API routes
# ---------------------------------------------------------------------------

@app.get("/api/health")
def api_health() -> Dict[str, Any]:
    return {
        "status": "ok",
        "mode": _mode,
        "model": _synth.model_name,
    }


@app.get("/api/projects")
def api_projects() -> List[Dict[str, Any]]:
    """Return projects with their bidders from DB."""
    try:
        conn = psycopg2.connect(get_db_connection_string())
        cur = conn.cursor()
        cur.execute(
            "SELECT projekt_name, bieter_name, COUNT(*) as chunk_count "
            "FROM document_embeddings "
            "GROUP BY projekt_name, bieter_name "
            "ORDER BY projekt_name, bieter_name NULLS FIRST"
        )
        rows = cur.fetchall()
        conn.close()

        # Group: project → list of bidders
        projects: Dict[str, List[str]] = {}
        for proj, bidder, count in rows:
            if proj not in projects:
                projects[proj] = []
            if bidder and bidder not in projects[proj]:
                projects[proj].append(bidder)

        return [{"name": p, "bidders": b} for p, b in sorted(projects.items())]
    except Exception as e:
        logger.warning(f"Failed to load projects from DB: {e}")
        return []


@app.get("/api/documents")
def api_documents() -> List[Dict[str, Any]]:
    """Return all distinct documents with project/bidder info for the document picker."""
    try:
        conn = psycopg2.connect(get_db_connection_string())
        cur = conn.cursor()
        cur.execute(
            "SELECT DISTINCT projekt_name, bieter_name, document_name "
            "FROM document_embeddings "
            "ORDER BY projekt_name, bieter_name NULLS FIRST, document_name"
        )
        rows = cur.fetchall()
        conn.close()

        return [
            {"projekt": r[0], "bieter": r[1], "document_name": r[2]}
            for r in rows
        ]
    except Exception as e:
        logger.warning(f"Failed to load documents from DB: {e}")
        return []


@app.post("/api/search")
@app.post("/rag/search")
def rag_search(req: RagSearchRequest) -> Dict[str, Any]:
    if not req.query or not req.query.strip():
        raise HTTPException(status_code=400, detail="Missing query")
    filters = _build_filters(req.filter, req.scope, req.fp, req.fb)
    try:
        return _synth.retrieve_and_synthesize(
            query=req.query.strip(), max_chunks=req.limit, filters=filters
        )
    except Exception as e:
        logger.exception("RAG search failed")
        raise HTTPException(status_code=500, detail=str(e))


# ---------------------------------------------------------------------------
# Embedded WebUI
# ---------------------------------------------------------------------------

HTML = r"""<!DOCTYPE html>
<html lang="de">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>RAX — RAG Suche</title>
<style>
  :root {
    --bg: #0a0a0b; --surface: #141416; --border: #2a2a2e;
    --text: #e4e4e7; --dim: #71717a; --accent: #22d3ee; --accent2: #06b6d4;
    --green: #4ade80; --red: #f87171; --yellow: #facc15;
  }
  * { margin:0; padding:0; box-sizing:border-box; }
  body { font-family: 'Inter', system-ui, sans-serif; background: var(--bg); color: var(--text); min-height:100vh; }

  /* Header */
  .header { border-bottom:1px solid var(--border); padding:16px 24px; display:flex; align-items:center; gap:16px; }
  .header h1 { font-size:18px; font-weight:600; }
  .header .tag { font-size:11px; padding:2px 8px; border-radius:99px; background:var(--surface); border:1px solid var(--border); color:var(--dim); }
  .header .status { margin-left:auto; display:flex; align-items:center; gap:6px; font-size:12px; color:var(--dim); }
  .header .dot { width:8px; height:8px; border-radius:50%; background:var(--dim); }
  .header .dot.ok { background:var(--green); }

  /* Layout */
  .main { display:grid; grid-template-columns:260px 1fr; height:calc(100vh - 57px); }

  /* Sidebar */
  .sidebar { border-right:1px solid var(--border); overflow-y:auto; padding:12px; }
  .sidebar h2 { font-size:12px; text-transform:uppercase; letter-spacing:0.05em; color:var(--dim); margin-bottom:8px; padding:0 4px; }
  .project { margin-bottom:4px; }
  .project-name { padding:6px 8px; border-radius:6px; cursor:pointer; font-size:13px; font-weight:500; display:flex; align-items:center; gap:6px; }
  .project-name:hover { background:var(--surface); }
  .project-name.active { background:var(--surface); color:var(--accent); }
  .project-name .arrow { transition:transform .15s; font-size:10px; color:var(--dim); }
  .project-name.active .arrow { transform:rotate(90deg); }
  .bidder-list { display:none; padding-left:20px; }
  .bidder-list.open { display:block; }
  .bidder { padding:4px 8px; font-size:12px; color:var(--dim); cursor:pointer; border-radius:4px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
  .bidder:hover { color:var(--text); background:var(--surface); }

  /* Content */
  .content { display:flex; flex-direction:column; overflow:hidden; }

  /* Search bar */
  .search-bar { padding:16px 24px; border-bottom:1px solid var(--border); display:flex; gap:8px; }
  .search-bar input { flex:1; background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:10px 14px; color:var(--text); font-size:14px; outline:none; }
  .search-bar input:focus { border-color:var(--accent); }
  .search-bar input::placeholder { color:var(--dim); }
  .btn { padding:10px 20px; border-radius:8px; border:none; cursor:pointer; font-size:14px; font-weight:500; }
  .btn-primary { background:var(--accent); color:#000; }
  .btn-primary:hover { background:var(--accent2); }
  .btn-primary:disabled { opacity:.5; cursor:not-allowed; }

  .filter-bar { padding:8px 24px; display:flex; align-items:center; gap:8px; font-size:12px; color:var(--dim); border-bottom:1px solid var(--border); }
  .filter-tag { padding:2px 8px; border-radius:4px; background:var(--surface); border:1px solid var(--border); font-size:11px; }
  .filter-tag .remove { cursor:pointer; margin-left:4px; opacity:.6; }
  .filter-tag .remove:hover { opacity:1; }

  /* Results */
  .results { flex:1; overflow-y:auto; padding:24px; }
  .answer-box { background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:20px; margin-bottom:20px; }
  .answer-box .label { font-size:11px; text-transform:uppercase; letter-spacing:.05em; color:var(--accent); margin-bottom:8px; }
  .answer-box .text { font-size:14px; line-height:1.7; white-space:pre-wrap; }
  .answer-box .meta { margin-top:12px; display:flex; gap:16px; font-size:11px; color:var(--dim); }

  .chunk { background:var(--surface); border:1px solid var(--border); border-radius:8px; padding:14px; margin-bottom:8px; }
  .chunk:hover { border-color:var(--accent); }
  .chunk .chunk-head { display:flex; justify-content:space-between; align-items:center; margin-bottom:6px; }
  .chunk .heading { font-size:13px; font-weight:500; }
  .chunk .sim { font-size:11px; padding:2px 6px; border-radius:4px; background:rgba(34,211,238,.1); color:var(--accent); }
  .chunk .source { font-size:11px; color:var(--dim); margin-bottom:6px; }
  .chunk .preview { font-size:12px; color:var(--dim); line-height:1.5; max-height:80px; overflow:hidden; position:relative; }
  .chunk .preview.open { max-height:none; }
  .chunk .more { font-size:11px; color:var(--accent); cursor:pointer; margin-top:4px; display:inline-block; }

  .empty { text-align:center; padding:60px 20px; color:var(--dim); }
  .empty .icon { font-size:40px; margin-bottom:12px; opacity:.3; }
  .loading { text-align:center; padding:40px; color:var(--dim); }
  .loading::after { content:''; animation:dots 1.2s steps(4) infinite; }
  @keyframes dots { 0%{content:''} 25%{content:'.'} 50%{content:'..'} 75%{content:'...'} }
</style>
</head>
<body>

<div class="header">
  <h1>RAX</h1>
  <span class="tag">v{_VERSION}</span>
  <div class="status">
    <span class="dot" id="statusDot"></span>
    <span id="statusText">connecting…</span>
  </div>
</div>

<div class="main">
  <!-- Sidebar -->
  <div class="sidebar">
    <h2>Projekte</h2>
    <div id="projectList"></div>
  </div>

  <!-- Content -->
  <div class="content">
    <div class="search-bar">
      <input id="queryInput" type="text" placeholder="Frage stellen…" autofocus>
      <button class="btn btn-primary" id="searchBtn">Suchen</button>
    </div>
    <div class="filter-bar" id="filterBar" style="display:none">
      <span>Scope:</span>
      <select class="scope-select" id="scopeSelect">
        <option value="all">📁 Alles (Projekt + Bieter)</option>
        <option value="project">📄 Nur Projektdokumente</option>
        <option value="bidders">📋 Nur Bieterangebote</option>
        <option value="document">📑 Einzeldokument</option>
      </select>
      <select class="doc-select" id="docSelect" style="display:none">
        <option value="">— Dokument wählen —</option>
      </select>
      <span style="margin-left:auto">Filter:</span>
      <span class="filter-tag" id="filterTag"></span>
      <span class="filter-tag" style="cursor:pointer" data-action="clear">✕ löschen</span>
    </div>
    <div class="results" id="results">
      <div class="empty">
        <div class="icon">🔍</div>
        <div>Wähle ein Projekt und stelle eine Frage</div>
      </div>
    </div>
  </div>
</div>

<script>
let projects = [];
let documents = [];
let selectedProject = null;
let selectedBidder = null;
let selectedScope = 'all';
let selectedDoc = null;

// --- Init ---
async function init() {
  try {
    const h = await fetch('/api/health').then(r => r.json());
    document.getElementById('statusDot').classList.toggle('ok', h.status === 'ok');
    document.getElementById('statusText').textContent = h.mode === 'db' ? `DB · ${h.model}` : 'local-fallback';
  } catch { document.getElementById('statusText').textContent = 'offline'; }

  try {
    projects = await fetch('/api/projects').then(r => r.json());
    renderProjects();
    try { documents = await fetch('/api/documents').then(r => r.json()); }
    catch(e) { console.warn('Failed to load document list', e); }
  } catch(e) { console.error('Failed to load projects', e); }

  // Event delegation — no inline onclick with user data
  document.getElementById('projectList').addEventListener('click', e => {
    const bidderEl = e.target.closest('.bidder');
    if (bidderEl) { selectBidder(bidderEl.dataset.project, bidderEl.dataset.bidder); return; }
    const projEl = e.target.closest('.project-name');
    if (projEl) { toggleProject(projEl.dataset.project, projEl); return; }
  });
  document.getElementById('searchBtn').addEventListener('click', doSearch);
  document.getElementById('queryInput').addEventListener('keydown', e => { if (e.key === 'Enter') doSearch(); });
  document.getElementById('filterBar').addEventListener('click', e => {
    if (e.target.closest('[data-action=clear]')) clearFilter();
  });
  document.getElementById('scopeSelect').addEventListener('change', e => {
    selectedScope = e.target.value;
    selectedDoc = null;
    updateFilter();
  });
  document.getElementById('docSelect').addEventListener('change', e => {
    selectedDoc = e.target.value || null;
    updateFilter();
  });
}

function renderProjects() {
  const el = document.getElementById('projectList');
  let idx = 0;
  el.innerHTML = projects.map(p => {
    const i = idx++;
    return `
    <div class="project">
      <div class="project-name" data-project="${escAttr(p.name)}">
        <span class="arrow">▶</span> ${esc(p.name)}
        <span style="font-size:11px;color:var(--dim)">${p.bidders.length}</span>
      </div>
      <div class="bidder-list" id="bl-${i}">
        ${p.bidders.map(b => `<div class="bidder" data-project="${escAttr(p.name)}" data-bidder="${escAttr(b)}">${esc(b)}</div>`).join('')}
      </div>
    </div>`;
  }).join('');
}

function toggleProject(name, el) {
  selectedProject = name;
  selectedBidder = null;
  document.querySelectorAll('.project-name').forEach(e => e.classList.remove('active'));
  el.classList.add('active');
  document.querySelectorAll('.bidder-list').forEach(e => e.classList.remove('open'));
  el.nextElementSibling.classList.add('open');
  updateFilter();
}

function selectBidder(project, bidder) {
  selectedProject = project;
  selectedBidder = bidder;
  updateFilter();
}

function clearFilter() {
  selectedProject = null;
  selectedBidder = null;
  document.querySelectorAll('.project-name').forEach(e => e.classList.remove('active'));
  document.querySelectorAll('.bidder-list').forEach(e => e.classList.remove('open'));
  updateFilter();
}

function updateFilter() {
  const bar = document.getElementById('filterBar');
  const tag = document.getElementById('filterTag');
  const docSel = document.getElementById('docSelect');
  if (!selectedProject) { bar.style.display = 'none'; docSel.style.display = 'none'; return; }
  bar.style.display = 'flex';

  let f = selectedProject;
  if (selectedBidder) f += `@${selectedBidder}`;
  if (selectedScope !== 'all') f += ` [${selectedScope}]`;
  if (selectedDoc) f += ` @ ${selectedDoc.split('/').pop()}`;
  tag.textContent = f;

  // Show/hide document picker based on scope
  docSel.style.display = (selectedScope === 'document' && selectedProject) ? 'inline-block' : 'none';
  if (selectedScope === 'document' && selectedProject && docSel.options.length <= 1) {
    populateDocSelect();
  }
}

function populateDocSelect() {
  const sel = document.getElementById('docSelect');
  sel.innerHTML = '<option value="">— Dokument wählen —</option>';
  const docs = documents.filter(d => d.projekt === selectedProject);
  const filtered = selectedBidder ? docs.filter(d => d.bieter === selectedBidder) : docs;
  filtered.forEach(d => {
    const opt = document.createElement('option');
    opt.value = d.document_name;
    const label = d.bieter
      ? `📋 ${d.bieter}/${d.document_name.split('@').pop()}`
      : `📄 ${d.document_name.split('@').pop()}`;
    opt.textContent = label;
    sel.appendChild(opt);
  });
}

// --- Search ---
async function doSearch() {
  const query = document.getElementById('queryInput').value.trim();
  if (!query) return;

  const results = document.getElementById('results');
  const btn = document.getElementById('searchBtn');
  btn.disabled = true;
  results.innerHTML = '<div class="loading">Suche</div>';

  try {
    const body = { query, limit: 5, scope: selectedScope };
    if (selectedProject) {
      body.filter = selectedProject;
      if (selectedBidder) body.filter += `@${selectedBidder}`;
      if (selectedScope === 'bidders') body.fb = true;
      if (selectedScope === 'document' && selectedDoc) {
        body.filter += `@${selectedDoc}`;
      }
    }

    const res = await fetch('/api/search', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(body),
    });
    if (!res.ok) throw new Error(await res.text());
    const data = await res.json();

    renderResults(data);
  } catch(e) {
    results.innerHTML = `<div class="empty"><div class="icon">⚠️</div><div>${esc(e.message)}</div></div>`;
  } finally {
    btn.disabled = false;
  }
}

function renderResults(res) {
  const el = document.getElementById('results');
  const answer = res.synthesized_answer || 'Keine Antwort gefunden.';
  const conf = (res.confidence || 0).toFixed(2);
  const chunks = res.source_chunks || [];
  const tTotal = (res.total_time_seconds || 0).toFixed(1);

  let html = `
    <div class="answer-box">
      <div class="label">Antwort</div>
      <div class="text">${esc(answer)}</div>
      <div class="meta">
        <span>Konfidenz: ${conf}</span>
        <span>${chunks.length} Chunks</span>
        <span>${tTotal}s</span>
      </div>
    </div>
  `;

  if (chunks.length) {
    html += chunks.map((c, i) => `
      <div class="chunk">
        <div class="chunk-head">
          <span class="heading">${esc(c.heading || 'Kein Titel')}</span>
          <span class="sim">${(c.similarity || 0).toFixed(3)}</span>
        </div>
        <div class="source">${esc([c.projekt_name, c.bieter_name, c.document_name].filter(Boolean).join(' / '))}</div>
        <div class="preview" id="prev-${i}">${esc(c.content_preview || '')}</div>
        ${(c.content_preview||'').length > 200 ? `<span class="more" data-chunk="${i}">mehr</span>` : ''}
      </div>
    `).join('');
  }

  el.innerHTML = html;
}

function esc(s) {
  if (!s) return '';
  const d = document.createElement('div');
  d.textContent = s;
  return d.innerHTML;
}

function escAttr(s) {
  return s.replace(/&/g,'&amp;').replace(/"/g,'&quot;').replace(/'/g,'&#39;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

// Event delegation for dynamically rendered chunks
document.getElementById('results').addEventListener('click', e => {
  const more = e.target.closest('[data-chunk]');
  if (more) {
    const el = document.getElementById('prev-' + more.dataset.chunk);
    if (el) el.classList.toggle('open');
  }
});

init();
</script>
</body>
</html>"""


@app.get("/", response_class=HTMLResponse)
def webui() -> HTMLResponse:
    return HTMLResponse(HTML.replace("{_VERSION}", _VERSION), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.get("/favicon.ico")
def favicon():
    return HTMLResponse("", status_code=204)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("serve_rag:app", host="0.0.0.0", port=8000, reload=True)
