const app = document.querySelector("#app");
const toastRegion = document.querySelector("#toast-region");
const state = { user: null, data: null, walletData: null, accountData: null, accountSection: "overview", agendaFilter: "all", accountPoolFilter: "active", loggedDetailReturnTab: "boloes", liveScores: {}, adminData: null, pixPayment: null, teams: [], tab: "picks", poolSection: "picks", selectedMember: null, playerProfileId: null, selectedStandingRound: null, rankingKind: null, rankingSeason: null, selectedPoolRoundId: null, compareOpen: false, selectedHistory: null, historyQuery: "", historyParticipation: "mine", historySeason: null, historyPoolFilter: "all", historyPage: 1, selectedAdminRound: null, selectedAdminCompetition: "all", adminSeason: null, adminSection: "overview", adminLists: { members: { query: "", page: 1 }, registeredMembers: { query: "", page: 1 }, teams: { query: "", page: 1 }, tournaments: { query: "", page: 1 } }, register: false, publicCatalog: null, loggedCatalog: null, publicFilter: "active", catalogSeason: null, poolSearch: "", publicDetail: null, publicDetailTab: "matches", loggedDetail: false, authVisible: false };
let stateSyncTimer = null;
let stateSyncInProgress = false;
let matchClockTimer = null;
let liveScoreTimer = null;
let liveScoreSyncInProgress = false;
const pickSaveJobs = new Map();
const shownMatchReminderIds = new Set();
const shownWalletActivityIds = new Set();
function observeWalletActivity(events = [], silent = false) {
  const unseen = events.filter(item => !shownWalletActivityIds.has(item.id));
  events.forEach(item => shownWalletActivityIds.add(item.id));
  if (!silent && unseen.length) toast(unseen.slice(0, 4).map(item => item.message).join(" · "));
}

document.addEventListener("load", (event) => {
  if (event.target.matches?.("[data-team-logo]")) {
    event.target.parentElement.classList.add("has-logo");
  }
}, true);
document.addEventListener("error", (event) => {
  if (event.target.matches?.("[data-team-logo]")) {
    event.target.parentElement.classList.remove("has-logo");
  }
}, true);

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });

  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    const error = new Error(payload.error || "Não foi possível concluir a solicitação.");
    error.status = response.status;
    error.code = payload.code;
    error.availability = payload.availability;
    error.conversation = payload.conversation;
    throw error;
  }
  return payload;
}

async function fetchUserState(roundId = state.selectedPoolRoundId, optimized = Boolean(state.data?.optimized), brief = false) {
  const requestedRoundId = roundId;
  const path = roundId === null
    ? "/api/state"
    : `/api/state?roundId=${encodeURIComponent(roundId)}`;
  const data = await api(path + (optimized ? (path.includes("?") ? "&" : "?") + "view=" + (brief ? "brief" : "round") : ""));
  // Dados parciais não substituem o histórico já consultado nem os palpites
  // visíveis. Somente o mesmo usuário pode reutilizar os dados em memória.
  if (data.optimized && state.data?.user?.id === data.user?.id) {
    if (data.brief) {
      const points = new Map((state.data.availableRounds || []).map(item => [item.id, item.points]));
      data.availableRounds = (data.availableRounds || []).map(item => ({...item, points: points.get(item.id)}));
      const {brief: _, ...rest} = data;
      return {...state.data, ...rest};
    }
    data.history = state.data.history || [];
    data.summary = state.data.summary || data.summary;
    data.historySeasons = state.data.historySeasons || [];
    data.loadedHistorySeason = state.data.loadedHistorySeason;
  }
  if (requestedRoundId === null && state.selectedPoolRoundId === null && data.round) {
    state.selectedPoolRoundId = data.round.id ?? null;
  }
  return data;
}

let historyLoadSerial = 0;
async function loadHistorySeason(season, force = false) {
  if (!state.data?.optimized) return true;
  const userId = state.user?.id;
  const chosen = season || currentUserSeason();
  if (!force && state.data.loadedHistorySeason === chosen && Date.now() - (state.historyLoadedAt || 0) < 30_000) return true;
  const serial = ++historyLoadSerial;
  try {
    const data = await api(`/api/state?view=history&season=${encodeURIComponent(chosen)}`);
    if (serial !== historyLoadSerial || state.user?.id !== userId) return false;
    state.data = {...state.data, ...data, loadedHistorySeason: chosen};
    state.historyLoadedAt = Date.now();
    return true;
  } catch(error) {
    if (serial === historyLoadSerial) toast(error.message, true);
    return false;
  }
}

let catalogLoadSerial = 0;
function fetchCatalog(season = state.catalogSeason, compact = true) {
  if (!compact) return api("/api/public/boloes");
  return api(`/api/public/boloes?compact=1&season=${encodeURIComponent(season || currentUserSeason())}`);
}
function fetchCatalogDetail(kind, id, compact) {
  return api(`/api/public/boloes/${kind}/${encodeURIComponent(id)}${compact ? "?compact=1" : ""}`);
}
async function changeCatalogSeason(scope, season) {
  const catalog = scope === "logged" ? state.loggedCatalog : state.publicCatalog;
  if (!catalogSeasonView(catalog || {}).seasons.includes(season)) return;
  if (catalog?.loadedSeason !== undefined) {
    const serial = ++catalogLoadSerial;
    try {
      const data = await fetchCatalog(season);
      if (serial !== catalogLoadSerial || (scope === "logged" && (!state.user || state.tab !== "boloes")) || (scope === "public" && (state.user || state.authVisible))) return;
      if (scope === "logged") state.loggedCatalog = data;
      else state.publicCatalog = data;
      selectCatalogSeason(data, season);
    } catch (error) { toast(error.message, true); }
  } else selectCatalogSeason(catalog || {}, season);
  if (scope === "logged") renderApp();
  else renderPublicHome();
}

function preferredLoggedCompetitionRound(competitionId, status) {
  const rounds = (state.data?.availableRounds || [])
    .filter(round => Number(round.competitionId) === Number(competitionId))
    .sort((a, b) => Number(a.competitionRoundNumber || 0) - Number(b.competitionRoundNumber || 0) || a.id - b.id);
  if (status === "finished") return rounds.at(-1);
  return rounds.find(round => round.preferredInCompetition)
    || rounds.find(round => round.status !== "finished") || rounds.at(-1);
}

function renderPoolSelector() {
  const rounds = state.data.availableRounds || [];
  const activeRound = state.data.round;
  const competitionRounds = activeRound.competitionId
    ? rounds.filter((round) => round.competitionId === activeRound.competitionId)
      .sort((a, b) => (a.competitionRoundNumber || 0) - (b.competitionRoundNumber || 0))
    : [];
  const poolKeys = new Set(rounds.map((round) => round.competitionId || "weekly"));
  const showPoolSelect = poolKeys.size > 1;
  const currentCompetitionRound = activeRound.competitionId
    ? preferredLoggedCompetitionRound(activeRound.competitionId) : null;
  const totalPoints = state.data.competition?.standings?.find(
    (standing) => standing.id === state.user.id,
  )?.points || 0;
  const competitionSwiper = competitionRounds.length > 1
    ? `<div class="pool-round-navigation">
      <div class="pool-round-swiper" aria-label="Rodadas do campeonato">
        <div class="swiper-wrapper">${competitionRounds.map((round) => {
    const isCurrent = round.id === currentCompetitionRound?.id;
    const isSelected = round.id === activeRound.id;
    const points = Number(round.points || 0);
    const secondaryLabel = round.status === "finished" || points > 0
      ? `${points} pts`
      : round.dateRange || "Data a definir";
    return `<button class="swiper-slide pool-round-slide${isSelected ? " selected" : ""}${isCurrent ? " current" : ""}" type="button" data-competition-round="${round.id}" ${isSelected ? 'aria-current="true"' : ""}>
            <span>Rodada ${round.competitionRoundNumber}</span><strong>${escapeText(secondaryLabel)}</strong>
          </button>`;
  }).join("")}</div>
      </div>
      <div class="pool-round-total"><span>Total acumulado</span><strong>${totalPoints} pts</strong></div>
    </div>`
    : "";
  if (!showPoolSelect && !competitionSwiper) return "";
  const options = showPoolSelect ? rounds.map((round) => {
    const label = round.competitionName
      ? `${round.competitionName} · ${round.competitionSeason} · ${round.competitionRoundNumber ? `Rodada ${round.competitionRoundNumber}` : round.name}`
      : `Bolão semanal · ${round.name}`;
    return `<option value="${round.id}" ${round.id === activeRound.id ? "selected" : ""}>${escapeText(label)}${round.status === "finished" ? " · Encerrado" : ""}</option>`;
  }).join("") : "";
  return `<section class="pool-round-picker${showPoolSelect ? "" : " season-round-picker"}">${showPoolSelect ? `<label for="pool-round-select">Bolão para palpitar e acompanhar</label>` : ""}
    ${showPoolSelect ? `<select id="pool-round-select" data-pool-round-select aria-label="Selecionar bolão">${options}</select>` : ""}
    <small>${activeRound.competitionId ? `${escapeText(activeRound.competitionName)} · ${escapeText(activeRound.competitionSeason)} — escolha uma rodada para palpitar ou consultar seus pontos.` : "Palpites, pagamentos e bônus são independentes em cada bolão."}</small>
    ${competitionSwiper}</section>`;
}

// O filtro é apenas de apresentação: nenhum bolão é removido ou encerrado.
function extractCatalogYear(value) {
  return String(value ?? "").match(/(?:^|[^0-9])((?:19|20|21)[0-9]{2})(?![0-9])/)?.[1] || null;
}

function catalogSeasonView(catalog) {
  const current = extractCatalogYear(catalog.currentSeason) || String(Math.max(2027, new Date().getFullYear()));
  const items = [
    ...(catalog.competitions || []).map(item => ({ ...item, kind: "competition" })),
    ...(catalog.weeklyRounds || []).map(item => ({ ...item, kind: "weekly" })),
  ].map(item => {
    const year = extractCatalogYear(item.seasonYear) || (item.kind === "competition"
      ? extractCatalogYear(item.season)
      : extractCatalogYear(item.dateRange) || extractCatalogYear(item.name));
    // Uma nova disputa aberta sem calendário entra provisoriamente na temporada
    // atual. Encerradas sem ano identificável permanecem consultáveis à parte.
    return { ...item, catalogSeason: year || (item.status === "active" ? current : "unknown") };
  });
  const seasons = [...new Set([current, "2026", ...(catalog.seasons || []), ...items.map(item => item.catalogSeason)])]
    .sort((a, b) => a === "unknown" ? 1 : b === "unknown" ? -1 : Number(b) - Number(a));
  const selected = seasons.includes(state.catalogSeason) ? state.catalogSeason : current;
  return { current, seasons, selected, items: items.filter(item => item.catalogSeason === selected) };
}

function catalogSeasonName(season) {
  return season === "unknown" ? "Sem temporada definida" : `Temporada ${season}`;
}

function renderCatalogSeasonFilter(view, scope) {
  const options = view.seasons.map(season => {
    const label = catalogSeasonName(season) + (season === view.current
      ? " · Atual" : season !== "unknown" && Number(season) < Number(view.current) ? " · Arquivada" : "");
    return `<option value="${season}"${season === view.selected ? " selected" : ""}>${escapeText(label)}</option>`;
  }).join("");
  return `<label class="catalog-season-picker"><span>Temporada</span><select data-${scope}-season aria-label="Filtrar por temporada">${options}</select></label>`;
}

function selectCatalogSeason(catalog, season) {
  const view = catalogSeasonView(catalog);
  if (!view.seasons.includes(season)) return;
  state.catalogSeason = season === view.current ? null : season;
  // O arquivo deve abrir mostrando seus resultados, mesmo quando o catálogo
  // atual estava filtrado em Ativos. As abas continuam disponíveis por ano.
  state.publicFilter = season === view.current ? "active" : "all";
}

/* Identidade visual do campeonato, sem expor imagens em base64 na API otimizada. */
function poolTheme(kind, name) {
  if (kind !== "competition") return "pool-theme-weekly";
  const label = String(name || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
  if (/brasileir|copa do brasil|serie [ab]\b/.test(label)) return "pool-theme-brazil";
  if (/libertadores|mundial|intercontinental/.test(label)) return "pool-theme-gold";
  if (/champions|liga dos campeoes|sul.?americana/.test(label)) return "pool-theme-blue";
  if (/europa league|liga europa/.test(label)) return "pool-theme-orange";
  return "pool-theme-competition";
}

function poolLogoUrl(value) {
  if (typeof value !== "string") return "";
  // Only use stored image types and the same-origin logo endpoint.
  return /^\/api\/pool-logo\/(?:competition|weekly)\/\d+$/.test(value) ||
    /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/i.test(value) ? value : "";
}

function registeredPoolLogo(kind, id, direct) {
  if (poolLogoUrl(direct)) return direct;
  const key = kind === "competition" ? "competitions" : "weeklyRounds";
  const item = (state.loggedCatalog?.[key] || []).find(entry => Number(entry.id) === Number(id));
  return poolLogoUrl(item?.logoDataUrl);
}

function poolCoverLogo(logo, name, className = "pool-cover-logo") {
  return logo ? `<img class="${className}" src="${escapeText(logo)}" alt="Logo de ${escapeText(name)}" loading="lazy" decoding="async">` : "";
}

function renderLoggedPoolCatalog() {
  const catalog = state.loggedCatalog || { competitions: [], weeklyRounds: [] };
  const seasonView = catalogSeasonView(catalog);
  const items = seasonView.items;
  const query = String(state.poolSearch || "").trim().toLocaleLowerCase("pt-BR");
  const filtered = items.filter((item) => {
    const statusMatch = state.publicFilter === "all" || item.status === state.publicFilter;
    const title = `${item.name || ""} ${item.season || ""}`.toLocaleLowerCase("pt-BR");
    return statusMatch && (!query || title.includes(query));
  });
  const activeCount = items.filter((item) => item.status === "active").length;
  const finishedCount = items.filter((item) => item.status === "finished").length;
  const availableRounds = state.data.availableRounds || [];
  const cards = filtered.map((item) => {
    const title = item.kind === "competition" ? `${item.name} · ${item.season}` : item.name;
    const fee = item.entryFeeCents ? formatCurrency(item.entryFeeCents) : "A definir";
    const round = item.kind === "weekly"
      ? availableRounds.find((entry) => Number(entry.id) === Number(item.id))
      : preferredLoggedCompetitionRound(item.id, item.status);
    const signup = item.kind === "competition"
      ? (state.data.availableCompetitions || []).find((entry) => Number(entry.id) === Number(item.id))
      : null;
    let action = "";
    if (signup?.status === "open" && signup.entryOpen) {
      action = `<button type="button" class="logged-pool-action" data-logged-join="${item.id}">Solicitar participação</button>`;
    } else if (round) {
      action = `<button type="button" class="logged-pool-action" data-open-pool-round="${round.id}">${item.status === "finished" ? "Ver resultados" : "Acessar bolão"}</button>`;
    } else {
      action = `<span class="logged-pool-unavailable">${item.status === "finished" ? "Temporada encerrada" : "Rodadas em breve"}</span>`;
    }
    const subtitle = item.kind === "competition"
      ? `${item.createdRounds || 0} de ${item.roundCount || 0} rodadas · ${item.participantCount || 0} participantes`
      : `${item.matchCount || 0} jogos · ${item.participantCount || 0} participantes`;
    const initials = String(item.name || "FS").split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
    const logo = poolLogoUrl(item.logoDataUrl);
    return `<article class="logged-pool-card pool-art-card ${poolTheme(item.kind, item.name)} ${item.status === "finished" ? "is-finished" : "is-active"}">
      <div class="logged-pool-logo pool-card-mark">${logo ? poolCoverLogo(logo, title, "pool-card-logo-img") : `<span>${escapeText(initials || "FS")}</span>`}</div>
      <div class="logged-pool-info"><span class="logged-pool-status ${item.status}">${item.status === "finished" ? "Encerrado" : "Em andamento"}</span>
        <h3>${escapeText(title)}</h3><p>${escapeText(subtitle)}</p></div>
      <div class="logged-pool-meta"><span>Inscrição</span><strong>${fee}</strong>${action}<button type="button" class="logged-pool-detail-action" data-logged-pool-detail="${item.kind}:${item.id}">Ver jogos e classificação</button></div>
    </article>`;
  }).join("");
  return `<section class="logged-pools-page">
    <div class="logged-pools-heading"><div><p class="eyebrow">FUTSCORES · COMPETIÇÕES</p><h1>Bolões</h1><p>Escolha uma disputa, acompanhe sua participação e acesse seus palpites.</p></div>
      <div class="logged-pool-counts"><span><strong>${activeCount}</strong> ativos</span><span><strong>${finishedCount}</strong> encerrados</span></div>
    </div>
    <div class="logged-pool-toolbar">${renderCatalogSeasonFilter(seasonView, "logged")}<div class="logged-pool-filters" role="group" aria-label="Filtrar bolões">
      <button type="button" data-logged-pool-filter="all" class="${state.publicFilter === "all" ? "active" : ""}">Todos</button>
      <button type="button" data-logged-pool-filter="active" class="${state.publicFilter === "active" ? "active" : ""}">Ativos</button>
      <button type="button" data-logged-pool-filter="finished" class="${state.publicFilter === "finished" ? "active" : ""}">Encerrados</button>
    </div><label class="logged-pool-search"><span aria-hidden="true">⌕</span><input type="search" data-logged-pool-search placeholder="Pesquisar bolão ou campeonato..." value="${escapeText(state.poolSearch)}"></label></div>
    <div class="logged-pool-section-title"><h2>${escapeText(catalogSeasonName(seasonView.selected))}</h2><span>${filtered.length} bolão(ões)</span></div>
    <div class="logged-pool-grid">${cards || `<div class="logged-pool-empty"><strong>Nenhum bolão encontrado</strong><span>Tente mudar a temporada, o filtro ou a pesquisa.</span></div>`}</div>
  </section>`;
}

function renderCompetitionJoinPanel() {
  const competitions = (state.data.availableCompetitions || []).filter(competition => competition.status !== "paid");
  if (!competitions.length) return "";
  const walletBalance = Number(state.data.walletBalanceCents || 0);
  return `<section class="competition-signup-list" aria-label="Inscrições para campeonatos">
    ${competitions.map((competition) => {
      const stateLabel = {
        open: "Inscrições abertas",
        requested: "Aguardando confirmação da inscrição",
        paid: "Inscrição confirmada",
      }[competition.status];
      const fee = Number(competition.entryFeeCents || 0);
      const enoughBalance = walletBalance >= fee;
      const logo = registeredPoolLogo("competition", competition.id, competition.logoDataUrl);
      const percentages = (competition.payoutPercentages || []).map(percent => `${escapeText(percent)}%`).join(" · ");
      return `<article class="panel competition-signup-card competition-cover pool-art-card ${poolTheme("competition", competition.name)} cover-status-${competition.status}${logo ? " has-cover-logo" : ""}">
        <div class="competition-cover-copy"><p class="eyebrow competition-cover-badge">${stateLabel}</p><h2>${escapeText(competition.name)} · ${escapeText(competition.season)}</h2>
          <p>Pagamento único de <strong>${formatCurrency(fee)}</strong> para toda a temporada.</p>
          <p class="competition-cover-prizes">Premiação: <strong>${percentages}</strong></p>
          <p class="competition-cover-commission">Divisão do prêmio líquido por posição, após a comissão administrativa de 15%.</p>
          ${competition.status === "open" && competition.entryOpen
            ? `<p class="competition-signup-payment-note">Saldo da sua carteira: <strong>${formatCurrency(walletBalance)}</strong>. ${enoughBalance ? "Seu saldo é suficiente; o valor será descontado quando a administração confirmar sua inscrição." : `Faltam ${formatCurrency(fee - walletBalance)} para solicitar participação. Adicione saldo à carteira via Pix.`}</p>`
            : ""}
        </div>
        ${logo ? `<div class="competition-cover-art">${poolCoverLogo(logo, competition.name)}</div>` : ""}
        <div class="competition-cover-action">${competition.status === "open" && competition.entryOpen
          ? enoughBalance
            ? `<button class="save-button" type="button" data-join-competition="${competition.id}">Solicitar participação</button>`
            : `<button class="member-action" type="button" data-tab="wallet">Adicionar saldo</button>`
          : competition.status === "open"
            ? `<span class="competition-signup-status">Inscrições encerradas</span>`
            : `<span class="competition-signup-status">${stateLabel}</span>`}</div>
      </article>`;
    }).join("")}
  </section>`;
}

async function selectPoolRound(roundId, openPicks = false, focusMatchId = null, rankingSelection = false) {
  const previousRoundId = state.selectedPoolRoundId;
  state.selectedPoolRoundId = roundId;
  try {
    const data = await fetchUserState(roundId);
    if (state.selectedPoolRoundId !== roundId) return false;
    if (rankingSelection && state.tab !== "ranking") {
      state.selectedPoolRoundId = state.data.round.id;
      return false;
    }
    if (data.round.id !== roundId) {
      throw new Error("Não foi possível carregar a rodada selecionada.");
    }
    state.data = data;
    state.user = state.data.user;
    state.teams = state.data.teams;
    state.selectedStandingRound = null;
    state.rankingKind = null;
    state.selectedMember = null;
    state.playerProfileId = null;
    state.compareOpen = false;
    if (openPicks) {
      state.tab = "picks";
      state.poolSection = "picks";
    }
    renderApp();
    if (openPicks && Number.isSafeInteger(focusMatchId)) {
      const matchCard = app.querySelector(`.match-card[data-match-id="${focusMatchId}"]`);
      matchCard?.scrollIntoView({ block: "start" });
    }
    return true;
  } catch (error) {
    if (state.selectedPoolRoundId !== roundId) return false;
    state.selectedPoolRoundId = state.data?.round.id ?? previousRoundId;
    toast(error.message, true);
    return false;
  }
}

function escapeText(value) {
  return String(value).replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

const TEAM_PALETTES = {
  "Palmeiras": ["#087a45", "#e8fff2", "PAL"],
  "Flamengo": ["#d71935", "#fff0f2", "FLA"],
  "Corinthians": ["#e7eaf0", "#171b23", "COR"],
  "Ceará": ["#e8eaf0", "#10151d", "CEA"],
  "Fluminense": ["#7c193b", "#16805a", "FLU"],
  "São Paulo/SP": ["#e9e9ed", "#d22135", "SPF"],
  "Internacional": ["#d82032", "#fff0f0", "INT"],
  "Grêmio": ["#1283b3", "#151a24", "GRE"],
  "Santos": ["#f4f3ed", "#20242c", "SAN"],
  "Botafogo": ["#f2f3f5", "#131821", "BOT"],
  "Vasco da Gama": ["#f0f0f2", "#161a23", "VAS"],
  "Fortaleza": ["#174a9b", "#d91d36", "FOR"],
  "Cruzeiro": ["#1461bf", "#fff", "CRU"],
  "Atlético Mineiro": ["#f0f1f4", "#171b23", "CAM"],
  "Bahia": ["#1673c7", "#e22d3b", "BAH"],
  "Vitória/BA": ["#dc2537", "#f4f4f5", "VIT"],
  "RB Bragantino": ["#e32231", "#f0f2f5", "RBB"],
  "Juventude/RS": ["#16844a", "#f3f5f3", "JUV"],
  "Mirassol": ["#e1c530", "#16864f", "MIR"],
  "Arsenal": ["#e8243a", "#fff", "ARS"],
  "Chelsea": ["#1456ab", "#f3f6ff", "CHE"],
  "Liverpool": ["#cf1835", "#fff2e8", "LIV"],
  "Manchester City": ["#69c9ed", "#12305b", "MCI"],
  "Manchester Utd": ["#df2635", "#f4d34e", "MUN"],
  "Barcelona": ["#a82047", "#244a9a", "FCB"],
  "Real Madrid": ["#e8e8f1", "#353c83", "RMA"],
  "Juventus": ["#f0f1f3", "#171b22", "JUV"],
  "Milan": ["#d62436", "#171b22", "MIL"],
  "PSG": ["#17468e", "#eb3b52", "PSG"],
  "Brasil": ["#e3c92e", "#16854c", "BRA"],
};

function crestPalette(team) {
  if (TEAM_PALETTES[team]) return TEAM_PALETTES[team];
  let hash = 0;
  for (const char of team) hash = (hash * 31 + char.codePointAt(0)) >>> 0;
  const hue = hash % 360;
  const initials = team.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
    .split(/[\s/.-]+/).filter(Boolean).slice(0, 3).map((part) => part[0]).join("").toUpperCase();
  return [`hsl(${hue} 62% 34%)`, `hsl(${hue} 80% 92%)`, initials];
}

function teamCrest(team, className = "team-badge", withFallback = false) {
  const [primary, secondary, abbreviation] = crestPalette(team);
  const crestUrl = state.teams.find((item) => item.name === team)?.crestUrl;
  const safeUrl = typeof crestUrl === "string" && /^https?:\/\//i.test(crestUrl) ? crestUrl : "";
  return `<span class="team-crest-wrap ${className}${safeUrl ? " has-logo" : ""}" role="img" aria-label="Escudo do ${escapeText(team)}">
    ${safeUrl ? `<img class="team-logo" data-team-logo src="${escapeText(safeUrl)}" alt="" loading="lazy" referrerpolicy="no-referrer">` : ""}${!safeUrl || withFallback ? `<svg class="team-crest" viewBox="0 0 40 46" aria-hidden="true">
      <path d="M20 2 37 8v13c0 10.7-6.6 18.3-17 23C9.6 39.3 3 31.7 3 21V8L20 2Z" fill="${primary}" stroke="${secondary}" stroke-width="2.5"/>
      <path d="M7 11 20 6l13 5v9c0 8.4-4.9 14.9-13 19.2C11.9 34.9 7 28.4 7 20v-9Z" fill="none" stroke="${secondary}" stroke-opacity=".55" stroke-width="1"/>
      <text x="20" y="26" text-anchor="middle" fill="${secondary}" font-family="Arial,sans-serif" font-size="${abbreviation.length > 3 ? 9 : 11}" font-weight="800">${escapeText(abbreviation)}</text>
    </svg>` : ""}</span>`;
}

function toast(message, isError = false, action = null) {
  const item = document.createElement("div");
  item.className = `toast${isError ? " error" : ""}${action ? " toast-action" : ""}`;
  item.textContent = message;
  if (action) {
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = action.label || "Abrir";
    button.addEventListener("click", () => { item.remove(); void action.run(); });
    item.append(button);
  }
  toastRegion.append(item);
  window.setTimeout(() => item.remove(), action ? 8000 : 3600);
}

function showMatchReminderNotifications(notifications, roundId = state.data.round.id) {
  const pending = notifications.filter((notification) =>
    ["reminder", "round_action"].includes(notification.type) &&
    !shownMatchReminderIds.has(
      `${roundId}:${notification.type}:${notification.matchId ?? notification.id ?? ""}`,
    ));
  if (!pending.length) return;
  for (const notification of pending) {
    shownMatchReminderIds.add(
      `${roundId}:${notification.type}:${notification.matchId ?? notification.id ?? ""}`,
    );
  }
  const actionAlerts = pending
    .filter((notification) => notification.type === "round_action")
    .map((notification) => notification.message);
  const reminders = pending
    .filter((notification) => notification.type === "reminder")
    .map((notification) => notification.message);
  if (reminders.length) {
    actionAlerts.push(reminders.length === 1
      ? `Palpite pendente: ${reminders[0]}.`
      : `Palpites pendentes próximos: ${reminders.join(" · ")}`);
  }
  toast(actionAlerts.join(" · "));
}

const pwaInstallIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v11m-4-4 4 4 4-4M4 16v4h16v-4"/></svg>';

function renderInstitutionalFooter() {
  return `<footer class="footer institutional-footer">
    <a class="brand" href="/">FUT<span>//</span>SCORES</a>
    <nav aria-label="Informações institucionais">
      <a href="/institucional#sobre">Sobre</a>
      <a href="/institucional#regras">Regras do bolão</a>
      <a href="/institucional#termos">Termos de uso</a>
      <a href="/institucional#privacidade">Privacidade</a>
      <a href="/institucional#cookies">Cookies</a>
      <a href="/institucional#responsavel">Participação responsável · 18+</a>
      <a href="/institucional#contato">Contato</a>
      <button type="button" class="pwa-footer-button" data-pwa-install aria-haspopup="dialog">${pwaInstallIcon} Instalar aplicativo</button>
    </nav>
  </footer>`;
}

// The global podium is deliberately independent from the catalog season/filter.
let publicPodiumData = undefined;
let publicPodiumFetchedAt = 0;
let publicPodiumPending = null;
let publicPodiumFailed = false;

const publicPodiumTrophy = '<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M8 21h8m-4-4v4M7 4h10v6a5 5 0 0 1-10 0V4ZM7 6H3v2a5 5 0 0 0 5 5m9-7h4v2a5 5 0 0 1-5 5"/></svg>';

function renderPublicPodium(podium = publicPodiumData) {
  const valid = Boolean(podium && ["weekly", "competition"].includes(podium.kind) &&
    Number.isSafeInteger(Number(podium.id)) && Number(podium.id) > 0);
  const entries = valid && Array.isArray(podium.standings) ? podium.standings.filter(entry =>
    [1, 2, 3].includes(Number(entry.rank))) : [];
  const groups = [1, 2, 3].map(rank => ({rank, members: entries.filter(entry => Number(entry.rank) === rank)}))
    .filter(group => group.members.length > 0);
  const subtitle = valid ? [podium.kind === "competition" ? "Bolão de temporada" : "Bolão semanal",
    podium.name, podium.period, "Encerrado"].filter(Boolean).map(escapeText).join(" · ") : "";
  const positions = ["", "gold", "silver", "bronze"];
  const labels = ["", "Campeão", "Vice-campeão", "Terceiro lugar"];
  const tiers = groups.map(({rank, members}) => '<article class="public-podium-tier public-podium-' + positions[rank] + '">' +
    '<div class="public-podium-tier-label"><span class="public-podium-medal" aria-label="' + rank + 'º lugar">' + rank + 'º</span>' +
    '<span>' + (members.length > 1 ? rank + 'º lugar compartilhado' : labels[rank]) + '</span>' +
    (rank === 1 ? '<span class="public-podium-cup">' + publicPodiumTrophy + '</span>' : '') + '</div>' +
    '<div class="public-podium-members">' + members.map(entry => {
      const team = typeof entry.team === "string" && entry.team.trim() ? entry.team : "Torcedor";
      const name = escapeText(entry.name || "Participante");
      const payout = Math.max(0, Number(entry.payoutCents) || 0);
      return '<div class="public-podium-member">' + teamCrest(team, "public-podium-crest", true) +
        '<h3>' + name + '</h3><div class="public-podium-record"><strong>' + escapeText(Number(entry.points) || 0) +
        ' <small>pts</small></strong><span>' + escapeText(Number(entry.exact) || 0) +
        ' placar(es) exato(s)</span><span>' + escapeText(Number(entry.outcomeCorrect) || 0) +
        ' resultado(s) certo(s)</span></div>' +
        (payout > 0 ? '<div class="public-podium-prize"><span>Premiação registrada</span><strong>' +
          formatCurrency(payout) + '</strong></div>' :
          '<div class="public-podium-prize public-podium-no-prize"><span>Sem prêmio registrado</span></div>') +
        '</div>';
    }).join("") + '</div><div class="public-podium-platform" aria-hidden="true"><span>' + rank + 'º</span></div></article>').join("");
  const detailButton = valid ? '<button type="button" class="public-podium-link" data-public-podium-detail="' +
    podium.kind + ':' + Number(podium.id) + '">Ver classificação completa <span aria-hidden="true">→</span></button>' : "";
  const empty = publicPodiumFailed ? "Não foi possível consultar o último pódio agora." :
    podium === undefined ? "Consultando a classificação do último bolão…" :
    valid ? "O último bolão encerrado ainda não possui participantes classificados." :
    "O pódio estará disponível após o primeiro bolão com resultados oficiais.";
  return '<section class="public-podium panel" aria-labelledby="public-podium-title">' +
    '<header class="public-podium-header"><div><p class="eyebrow"><span>' + publicPodiumTrophy +
    '</span> Destaque de classificação</p><h2 id="public-podium-title">Os craques do <em>último bolão</em></h2>' +
    (subtitle ? '<p class="public-podium-period">' + subtitle + '</p>' : '') +
    '</div>' + detailButton + '</header>' +
    (groups.length ? '<div class="public-podium-grid" data-positions="' + groups.map(group => group.rank).join("") +
      '">' + tiers + '</div>' : '<p class="public-podium-empty" role="status">' + empty + '</p>') +
    '</section>';
}

async function openPublicPoolDetail(kind, id, compact, tab = "matches") {
  try {
    state.publicDetail = await fetchCatalogDetail(kind, id, compact);
    state.loggedDetail = false;
    state.publicDetailTab = tab;
    state.publicDetailRound = getInitialPublicDetailRound(state.publicDetail);
    renderPublicDetail();
  } catch (error) { toast(error.message, true); }
}

function bindPublicPodium() {
  const slot = app.querySelector("[data-public-podium-slot]");
  if (!slot) return;
  slot.querySelector("[data-public-podium-detail]")?.addEventListener("click", (event) => {
    const [kind, id] = event.currentTarget.dataset.publicPodiumDetail.split(":");
    void openPublicPoolDetail(kind, id, true, "standings");
  });
}

function refreshPublicPodium() {
  if (publicPodiumPending || (publicPodiumFetchedAt && Date.now() - publicPodiumFetchedAt < 60_000)) return;
  publicPodiumPending = api("/api/public/podium").then(payload => {
    publicPodiumData = payload.podium ?? null;
    publicPodiumFailed = false;
  }).catch(() => {
    // An optional display must not break the catalog/login on a failed request.
    publicPodiumData = null;
    publicPodiumFailed = true;
  }).finally(() => {
    publicPodiumFetchedAt = Date.now();
    publicPodiumPending = null;
    const slot = app.querySelector("[data-public-podium-slot]");
    if (slot && !state.user && !state.authVisible) {
      slot.innerHTML = renderPublicPodium();
      bindPublicPodium();
    }
  });
}

function renderPublicHome() {
  stopMatchClockTimer();
  const catalog = state.publicCatalog || { competitions: [], weeklyRounds: [] };
  const seasonView = catalogSeasonView(catalog);
  const allItems = seasonView.items;
  const filtered = allItems.filter((item) => state.publicFilter === "all" || item.status === state.publicFilter);
  const activeCount = allItems.filter((item) => item.status === "active").length;
  const finishedCount = allItems.filter((item) => item.status === "finished").length;
  const cards = filtered.map((item) => {
    const title = item.kind === "competition" ? `${item.name} · ${item.season}` : item.name;
    const subtitle = item.kind === "competition"
      ? `${item.createdRounds} de ${item.roundCount} rodadas cadastradas · ${item.participantCount} participantes`
      : `${item.dateRange} · ${item.matchCount} jogos · ${item.participantCount} participantes`;
    const fee = item.entryFeeCents ? formatCurrency(item.entryFeeCents) : "A definir";
    const detail = item.kind === "competition"
      ? `${item.finishedRounds} rodada(s) encerrada(s) de ${item.roundCount}`
      : item.status === "finished" ? "Bolão encerrado" : "Inscrições e palpites pelo acesso de participante";
    const initials = String(item.name || "FS").split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
    return `<article class="public-pool-card ${item.status === "finished" ? "is-finished" : "is-active"}">
      <div class="public-pool-mark" aria-hidden="true">${item.logoDataUrl ? `<img src="${escapeText(item.logoDataUrl)}" alt="Logo de ${escapeText(title)}" loading="lazy">` : escapeText(initials || "FS")}</div>
      <div class="public-pool-info"><span class="public-pool-status ${item.status}">${item.status === "finished" ? "Encerrado" : "Ativo"}</span>
        <h3>${escapeText(title)}</h3><p>${escapeText(subtitle)}</p><small>${escapeText(detail)}</small></div>
      <div class="public-pool-meta"><span>Entrada</span><strong>${fee}</strong><button type="button" class="public-pool-action" data-public-detail="${item.kind}:${item.id}">${item.status === "finished" ? "Ver resultados" : "Ver bolão"} <span>→</span></button></div>
    </article>`;
  }).join("");
  app.innerHTML = `<header class="public-header"><a class="brand" href="/">FUT<span>//</span>SCORES</a>
    <div class="public-header-actions"><button class="public-login-link" type="button" data-public-auth="login">Entrar</button><button class="primary-button public-register-link" type="button" data-public-auth="register">Criar conta</button></div></header>
    <main class="public-home page-wrap"><section class="public-hero"><div><p class="eyebrow">Temporadas · Campeonatos · Bolões</p>
      <h1>Seu futebol.<br><span>Seu palpite.</span><br>Sua disputa.</h1>
      <p>Acompanhe os bolões ativos, consulte temporadas encerradas e participe das próximas disputas do FUTSCORES.</p>
      <div class="pwa-hero-actions"><button class="hero-cta" type="button" data-public-auth="register">Quero participar <span>→</span></button><button type="button" class="pwa-install-action" data-pwa-install aria-haspopup="dialog">${pwaInstallIcon} Instalar app</button></div></div>
      <div class="public-hero-stats"><div><strong>${activeCount}</strong><span>Ativos · ${escapeText(seasonView.selected === "unknown" ? "Sem ano" : seasonView.selected)}</span></div><div><strong>${finishedCount}</strong><span>Encerrados · ${escapeText(seasonView.selected === "unknown" ? "Sem ano" : seasonView.selected)}</span></div></div></section>
      <div data-public-podium-slot>${renderPublicPodium()}</div>
      <section class="public-catalog"><div class="public-catalog-heading"><div><p class="eyebrow">Explore as disputas</p><h2>Bolões do FUTSCORES</h2><p>Escolha um campeonato ou consulte os resultados de temporadas anteriores.</p></div>
      <div class="public-catalog-controls">${renderCatalogSeasonFilter(seasonView, "public")}<div class="public-filters" role="group" aria-label="Filtrar bolões">
        <button type="button" data-public-filter="active" class="${state.publicFilter === "active" ? "active" : ""}">Ativos</button>
        <button type="button" data-public-filter="finished" class="${state.publicFilter === "finished" ? "active" : ""}">Encerrados</button>
        <button type="button" data-public-filter="all" class="${state.publicFilter === "all" ? "active" : ""}">Todos</button></div></div></div>
      <div class="public-pool-list">${cards || `<div class="public-empty"><strong>Nenhum bolão encontrado</strong><span>Não há bolões nesta temporada e categoria no momento.</span></div>`}</div></section>
      <section class="public-bottom-cta"><div><p class="eyebrow">Faça parte da disputa</p><h2>Entre para o FUTSCORES</h2><p>Crie seu perfil para enviar palpites, acompanhar sua pontuação e disputar premiações.</p></div><button class="primary-button" type="button" data-public-auth="register">Criar meu perfil</button></section>
    </main>${renderInstitutionalFooter()}`;
  app.querySelector("[data-public-season]")?.addEventListener("change", event => {
    void changeCatalogSeason("public", event.currentTarget.value);
  });
  app.querySelectorAll("[data-public-filter]").forEach((button) => button.addEventListener("click", () => {
    state.publicFilter = button.dataset.publicFilter;
    renderPublicHome();
  }));
  app.querySelectorAll("[data-public-auth]").forEach((button) => button.addEventListener("click", () => {
    state.register = button.dataset.publicAuth === "register";
    state.authVisible = true;
    renderAuth();
  }));
  app.querySelectorAll("[data-public-detail]").forEach((button) => button.addEventListener("click", async () => {
    const [kind, id] = button.dataset.publicDetail.split(":");
    await openPublicPoolDetail(kind, id, catalog.loadedSeason !== undefined);
  }));
  bindPublicPodium();
  refreshPublicPodium();
}

// A consulta de jogos (com ou sem login) começa pela próxima rodada pendente,
// e não pela última rodada cadastrada. O filtro manual continua independente.
function getInitialPublicDetailRound(detail) {
  if (detail?.kind !== "competition") return "1";
  const rounds = [...(detail.rounds || [])].sort((a, b) =>
    Number(a.number || 1) - Number(b.number || 1));
  const lastRound = rounds[rounds.length - 1];
  if (detail.initialRoundNumber != null && rounds.some(round => Number(round.number) === Number(detail.initialRoundNumber))) {
    return String(detail.initialRoundNumber);
  }
  if (detail.status === "finished") return String(lastRound?.number || 1);

  const matchesByRound = new Map();
  for (const match of detail.matches || []) {
    const number = String(match.roundNumber || 1);
    if (!matchesByRound.has(number)) matchesByRound.set(number, []);
    matchesByRound.get(number).push(match);
  }
  const openRounds = rounds.filter(round => round.status !== "finished");
  const matchesInRound = round => matchesByRound.get(String(round.number || 1)) || [];
  const nextRound = openRounds.find(round => matchesInRound(round).some(match =>
    match.roundStatus !== "finished" && !match.cancelled &&
    (match.homeResult == null || match.awayResult == null)
  ));
  // Sem jogos pendentes cadastrados, mostrar a primeira rodada aberta sem jogos.
  // Se todo o calendário estiver concluído, mostrar a última rodada.
  const selected = nextRound || openRounds.find(round => matchesInRound(round).length === 0) || lastRound;
  return String(selected?.number || 1);
}

function renderPublicDetail() {
  stopMatchClockTimer();
  const detail = state.publicDetail;
  if (!detail) return renderPublicHome();
  const matches = detail.matches || [];
  const rounds = detail.rounds || [];
  const visibleMatches = state.publicDetailRound === "all"
    ? matches
    : matches.filter((match) => String(match.roundNumber || 1) === String(state.publicDetailRound));
  const matchCards = visibleMatches.map((match) => {
    const hasResult = match.homeResult !== null && match.homeResult !== undefined && match.awayResult !== null && match.awayResult !== undefined;
    const countdown = !match.cancelled && !hasResult && detail.status !== "finished" && match.roundStatus !== "finished"
      ? getMatchCountdown(match.startsAt, Date.now(), "Jogo começa em") : null;
    const score = match.cancelled ? "Anulado" : hasResult ? `${match.homeResult} × ${match.awayResult}` : "Aguardando resultado";
    const scoreMarkup = countdown && !countdown.closed
      ? `<span class="match-countdown public-match-countdown" data-match-countdown data-countdown-mode="kickoff" data-countdown-deadline="${escapeText(match.startsAt)}">${escapeText(countdown.label)}</span>`
      : `<strong class="${match.cancelled || hasResult ? "round-result-final-score" : "public-match-pending"}">${escapeText(score)}</strong>`;
    return `<article class="round-result-match public-detail-match">
      <div class="round-result-match-title"><div class="round-result-teams">
        <span class="round-result-team">${match.homeCrestUrl && /^https?:\/\//i.test(match.homeCrestUrl) ? `<img class="team-crest round-result-crest" src="${escapeText(match.homeCrestUrl)}" alt="Escudo do ${escapeText(match.home)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(document.createTextNode('⚽'))">` : teamCrest(match.home, "round-result-crest")}<strong>${escapeText(match.home)}</strong></span>
        ${scoreMarkup}
        <span class="round-result-team">${match.awayCrestUrl && /^https?:\/\//i.test(match.awayCrestUrl) ? `<img class="team-crest round-result-crest" src="${escapeText(match.awayCrestUrl)}" alt="Escudo do ${escapeText(match.away)}" loading="lazy" referrerpolicy="no-referrer" onerror="this.replaceWith(document.createTextNode('⚽'))">` : teamCrest(match.away, "round-result-crest")}<strong>${escapeText(match.away)}</strong></span>
      </div></div>
      <small class="round-result-match-meta">${escapeText(formatKickoff(match.startsAt))}${match.tournament ? ` · ${escapeText(match.tournament)}` : ""}${match.roundName ? ` · ${escapeText(match.roundName)}` : ""}</small>
    </article>`;
  }).join("");
  const standings = (detail.standings || []).map((entry) => {
    const podiumClass = entry.rank <= 3 ? ` public-standing-podium-${["", "gold", "silver", "bronze"][entry.rank]}` : "";
    const payout = Number(entry.payoutCents || 0) > 0
      ? `<span class="public-standing-prize">${detail.prizePoolIsActual ? "Recebido" : "Previsto"}: <strong>${formatCurrency(entry.payoutCents)}</strong></span>`
      : "";
    return `<div class="public-standing-row${podiumClass}"><span class="public-standing-rank">${entry.rank}º</span>${entry.teamCrestUrl ? `<img class="public-standing-crest" src="${escapeText(entry.teamCrestUrl)}" alt="Escudo do time de ${escapeText(entry.name)}" loading="lazy" onerror="this.style.display='none'">` : `<span class="public-standing-crest-fallback" aria-hidden="true">⚽</span>`}<div class="public-standing-info"><strong>${escapeText(entry.name)}</strong><div class="standing-details">${renderStandingRecord(entry, false)}${payout}</div></div><b>${entry.points} pts</b></div>`;
  }).join("");
  const prizeRows = (detail.positionPrizes || []).map((prize) => `<span>${prize.place}º lugar<strong>${formatCurrency(prize.amountCents || 0)}</strong></span>`).join("");
  const roundOptions = rounds.map((round) => `<option value="${round.number || 1}" ${String(state.publicDetailRound) === String(round.number || 1) ? "selected" : ""}>${escapeText(round.name)}</option>`).join("");
  app.innerHTML = `<header class="public-header"><a class="brand" href="/" ${state.loggedDetail ? 'data-logged-detail-home' : 'data-public-home'}>FUT<span>//</span>SCORES</a>
    ${state.loggedDetail ? `<div class="public-header-actions">${renderGlobalNoticeBell()}<span class="logged-detail-user">${escapeText(state.user?.name || "Minha conta")}</span></div>` : `<div class="public-header-actions"><button class="public-login-link" type="button" data-public-auth="login">Entrar</button><button class="primary-button public-register-link" type="button" data-public-auth="register">Criar conta</button></div>`}</header>
    <main class="public-home page-wrap public-detail-page${state.loggedDetail ? " logged-public-detail" : ""}">
      <button type="button" class="auth-back-home" ${state.loggedDetail ? 'data-logged-detail-home' : 'data-public-home'}>← ${state.loggedDetail ? "Voltar aos bolões" : "Voltar aos bolões"}</button>
      <section class="public-detail-hero">${detail.logoDataUrl ? `<img class="public-pool-detail-logo" src="${escapeText(detail.logoDataUrl)}" alt="Logo de ${escapeText(detail.name)}">` : ""}<p class="eyebrow">${detail.status === "finished" ? "Bolão encerrado" : "Bolão disponível"}</p><h1>${escapeText(detail.name)}${detail.kind === "competition" ? ` · ${escapeText(detail.season)}` : ""}</h1>
      <p>${detail.rounds.length} rodada(s) · ${detail.participantCount} participante(s)</p>
      <div class="public-detail-stats"><span>Inscrição<strong>${formatCurrency(detail.entryFeeCents || 0)}</strong></span><span>Premiação total${detail.prizePoolIsActual ? " (apurada)" : " (prevista)"}<strong>${formatCurrency(detail.prizePoolCents || 0)}</strong></span><span>Jogos<strong>${matches.length}</strong></span></div>
      <div class="public-prize-breakdown"><h3>Premiação por posição${detail.prizePoolIsActual ? " · valores registrados" : " · previsão"}</h3>${prizeRows || "<span>Premiação ainda não definida.</span>"}</div>
      ${state.loggedDetail ? "" : `<button class="primary-button" type="button" data-public-auth="${detail.status === "finished" ? "login" : "register"}">${detail.status === "finished" ? "Entrar para acompanhar" : "Quero participar"}</button>`}</section>
      <nav class="public-detail-tabs" aria-label="Informações do bolão"><button type="button" data-public-detail-tab="matches" class="${state.publicDetailTab === "matches" ? "active" : ""}">Jogos e resultados</button><button type="button" data-public-detail-tab="standings" class="${state.publicDetailTab === "standings" ? "active" : ""}">Classificação</button></nav>
      ${state.publicDetailTab === "matches" ? `<section class="public-detail-content"><div class="public-round-filter"><label for="public-round-select">Rodada</label><select id="public-round-select">${detail.kind !== "competition" ? "" : ""}${roundOptions}</select></div><div class="round-result-matches">${matchCards || `<div class="public-empty">Nenhum jogo cadastrado nesta rodada.</div>`}</div></section>` : `<section class="public-detail-content"><h2>Classificação</h2><p class="subtle">Pontuação dos participantes elegíveis. Palpites individuais permanecem privados.</p><div class="public-standing-list">${standings || `<div class="public-empty">A classificação estará disponível após os primeiros resultados.</div>`}</div></section>`}
    </main>${renderInstitutionalFooter()}`;
  app.querySelectorAll("[data-public-home]").forEach((button) => button.addEventListener("click", () => { state.publicDetail = null; state.publicDetailRound = "all"; renderPublicHome(); }));
  app.querySelectorAll("[data-logged-detail-home]").forEach((button) => button.addEventListener("click", () => { state.publicDetail = null; state.loggedDetail = false; state.tab = state.loggedDetailReturnTab || "boloes"; renderApp(); }));
  app.querySelectorAll("[data-public-auth]").forEach((button) => button.addEventListener("click", () => { state.register = button.dataset.publicAuth === "register"; state.authVisible = true; renderAuth(); }));
  app.querySelectorAll("[data-public-detail-tab]").forEach((button) => button.addEventListener("click", () => { state.publicDetailTab = button.dataset.publicDetailTab; renderPublicDetail(); }));
  app.querySelector("#public-round-select")?.addEventListener("change", (event) => { state.publicDetailRound = event.target.value; renderPublicDetail(); });
  if(state.loggedDetail) bindGlobalNoticeEvents();
  startMatchClockTimer(false);
}

function accountPasswordField(id, name, label, autocomplete = "new-password") {
  return `<div class="field"><label for="${id}">${label}</label><div class="password-input-wrap">
    <input id="${id}" name="${name}" type="password" autocomplete="${autocomplete}" required minlength="8" maxlength="1024" placeholder="${autocomplete === "new-password" ? "Mínimo de 8 caracteres" : "Sua senha atual"}">
    <button class="password-visibility-toggle" type="button" aria-label="Mostrar senha" aria-pressed="false"><svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="password-eye-slash" d="m3 3 18 18"/></svg></button>
  </div></div>`;
}

function bindPasswordVisibility() {
  app.querySelectorAll(".password-visibility-toggle").forEach(button => {
    button.addEventListener("click", () => {
      const input = button.closest(".password-input-wrap")?.querySelector("input");
      if (!input) return;
      const visible = input.type === "password";
      input.type = visible ? "text" : "password";
      button.classList.toggle("is-visible", visible);
      button.setAttribute("aria-label", visible ? "Ocultar senha" : "Mostrar senha");
      button.setAttribute("aria-pressed", String(visible));
    });
  });
}

function openPasswordRecovery(email = "") {
  stopStateSync();
  state.recoveryMode = "forgot";
  state.recoveryToken = null;
  state.recoveryEmail = email;
  state.recoveryNotice = "";
  state.authNotice = "";
  renderAuth();
}

function renderPasswordResetSuccess() {
  app.innerHTML = `<main class="auth-recovery-page">
    <a class="brand" href="/" aria-label="Fut Scores — início">FUT<span>//</span>SCORES</a>
    <section class="auth-card auth-recovery-card auth-recovery-success" aria-labelledby="reset-success-title">
      <div class="auth-reset-success-icon" aria-hidden="true">✓</div>
      <p class="eyebrow">Segurança da conta</p>
      <h2 id="reset-success-title" tabindex="-1">Senha redefinida com sucesso!</h2>
      <p class="auth-recovery-description" role="status">Sua nova senha já está válida. Seu cadastro, saldo, palpites e histórico foram mantidos.</p>
      <p class="auth-reset-success-note">Por segurança, suas sessões anteriores foram encerradas. Entre novamente com sua nova senha.</p>
      <button class="primary-button" type="button" data-reset-success-login>Voltar para o login</button>
    </section>
  </main>${renderInstitutionalFooter()}`;
  app.querySelector("#reset-success-title")?.focus();
  app.querySelector("[data-reset-success-login]")?.addEventListener("click", () => {
    state.recoveryMode = null;
    state.recoveryToken = null;
    state.register = false;
    renderAuth();
  });
}

function openEmailVerification(email = "", notice = "") {
  stopStateSync();
  state.recoveryMode = "verify-pending";
  state.recoveryToken = null;
  state.recoveryEmail = email;
  state.recoveryNotice = notice;
  state.authNotice = "";
  renderAuth();
}

function renderEmailVerification() {
  const confirmed = state.recoveryMode === "verify-success";
  const verifying = state.recoveryMode === "verify-link";
  app.innerHTML = `<main class="auth-recovery-page">
    <a class="brand" href="/" aria-label="Fut Scores — início">FUT<span>//</span>SCORES</a>
    <section class="auth-card auth-recovery-card${confirmed ? " auth-recovery-success" : ""}">
      ${confirmed ? '<div class="auth-reset-success-icon" aria-hidden="true">✓</div>' : '<button type="button" class="auth-back-home" data-verification-login>← Voltar para o login</button>'}
      <p class="eyebrow">Segurança da conta</p>
      <h2 id="verify-email-title" tabindex="-1">${confirmed ? "E-mail confirmado com sucesso!" : verifying ? "Confirme seu cadastro" : "Confirme seu e-mail"}</h2>
      <p class="auth-recovery-description">${confirmed ? "Sua conta está pronta. Entre usando o e-mail e a senha escolhidos no cadastro." : verifying ? "Por segurança, informe a senha escolhida no cadastro para confirmar sua conta." : "Seu cadastro só será ativado após a confirmação pelo link de e-mail. O link é válido por 24 horas."}</p>
      ${state.recoveryNotice ? `<p class="account-security-notice" role="status">${escapeText(state.recoveryNotice)}</p>` : ""}
      ${confirmed ? '<button class="primary-button" type="button" data-verification-login>Voltar para o login</button>' : `
        <form id="email-verification-form">
          ${verifying ? "" : `<div class="field"><label for="verification-email">E-mail do cadastro</label><input id="verification-email" name="email" type="email" autocomplete="email" maxlength="254" required value="${escapeText(state.recoveryEmail || "")}"></div>`}
          ${accountPasswordField("verification-password", "password", "Senha escolhida no cadastro", "current-password")}
          <p class="auth-form-feedback" role="alert" hidden></p>
          <button class="primary-button" type="submit">${verifying ? "Confirmar meu e-mail" : "Reenviar confirmação"}</button>
        </form>
        ${verifying ? '<button type="button" class="auth-recovery-link" data-verification-resend>Solicitar outro link</button>' : '<p class="demo-note">Confira também a caixa de spam. Se o prazo expirou, <button type="button" class="auth-recovery-link verification-register-link" data-verification-register>faça o cadastro novamente</button>.</p>'}
      `}
    </section>
  </main>${renderInstitutionalFooter()}`;
  app.querySelector("#verify-email-title")?.focus();
  bindPasswordVisibility();
  app.querySelectorAll("[data-verification-login]").forEach(button => button.addEventListener("click", () => {
    state.recoveryMode = null;
    state.recoveryToken = null;
    state.recoveryNotice = "";
    state.register = false;
    renderAuth();
  }));
  app.querySelector("[data-verification-resend]")?.addEventListener("click", () => openEmailVerification());
  app.querySelector("[data-verification-register]")?.addEventListener("click", async () => {
    state.recoveryMode = null;
    state.recoveryToken = null;
    state.recoveryNotice = "";
    state.register = true;
    if (!state.teams.length) {
      try { state.teams = (await api("/api/teams")).teams || []; }
      catch (error) { toast(error.message, true); }
    }
    renderAuth();
  });
  app.querySelector("#email-verification-form")?.addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    if (button.disabled) return;
    const feedback = form.querySelector(".auth-form-feedback");
    const payload = Object.fromEntries(new FormData(form).entries());
    feedback.hidden = true;
    button.disabled = true;
    try {
      if (verifying) {
        payload.token = state.recoveryToken;
        await api("/api/email/verify", {method:"POST", body:JSON.stringify(payload)});
        clearAuthenticatedState();
        state.recoveryMode = "verify-success";
      } else {
        const result = await api("/api/email/resend", {method:"POST", body:JSON.stringify(payload)});
        state.recoveryEmail = payload.email;
        state.recoveryNotice = result.message;
      }
      renderAuth();
    } catch (error) {
      feedback.textContent = error.message;
      feedback.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}

function renderRecoveryAuth() {
  const resetting = state.recoveryMode === "reset";
  app.innerHTML = `<main class="auth-recovery-page">
    <a class="brand" href="/" aria-label="Fut Scores — início">FUT<span>//</span>SCORES</a>
    <section class="auth-card auth-recovery-card">
      <button class="auth-back-home" type="button" data-recovery-back>← Voltar para o login</button>
      <p class="eyebrow">Segurança da conta</p>
      <h2>${resetting ? "Crie sua nova senha" : "Esqueceu sua senha?"}</h2>
      <p class="auth-recovery-description">${resetting ? "Sua conta, saldo, palpites e histórico serão mantidos. Por segurança, você sairá de todos os dispositivos." : "Informe o e-mail do seu cadastro para recuperar o acesso sem criar outra conta."}</p>
      ${state.recoveryNotice ? `<p class="account-security-notice" role="status">${escapeText(state.recoveryNotice)}</p>` : ""}
      <form id="password-recovery-form">
        ${resetting ? accountPasswordField("reset-password", "newPassword", "Nova senha") + accountPasswordField("reset-confirm", "confirmPassword", "Confirme a nova senha") : `<div class="field"><label for="recovery-email">E-mail cadastrado</label><input id="recovery-email" name="email" type="email" autocomplete="email" maxlength="254" required value="${escapeText(state.recoveryEmail || "")}" placeholder="voce@email.com"></div>`}
        <p class="auth-form-feedback" role="alert" hidden></p>
        <button class="primary-button" type="submit">${resetting ? "Redefinir senha" : "Enviar link de recuperação"}</button>
      </form>
      ${resetting ? '<button type="button" class="auth-recovery-link" data-recovery-new>Solicitar um novo link</button>' : '<p class="demo-note">O link expira em 30 minutos. Verifique a caixa de spam. Se não tiver acesso ao seu e-mail, fale com <a href="mailto:bolaofutscores@gmail.com">bolaofutscores@gmail.com</a>.</p>'}
    </section>
  </main>${renderInstitutionalFooter()}`;
  bindPasswordVisibility();
  app.querySelector("[data-recovery-back]")?.addEventListener("click", () => {
    state.recoveryMode = null;
    state.recoveryToken = null;
    state.register = false;
    renderAuth();
  });
  app.querySelector("[data-recovery-new]")?.addEventListener("click", () => openPasswordRecovery());
  app.querySelector("#password-recovery-form")?.addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button[type=submit]");
    const feedback = form.querySelector(".auth-form-feedback");
    if (button.disabled) return;
    const payload = Object.fromEntries(new FormData(form).entries());
    feedback.hidden = true;
    if (resetting && payload.newPassword !== payload.confirmPassword) {
      feedback.textContent = "As senhas não coincidem.";
      feedback.hidden = false;
      return;
    }
    button.disabled = true;
    try {
      if (resetting) {
        payload.token = state.recoveryToken;
        await api("/api/password/reset", {method: "POST", body: JSON.stringify(payload)});
        clearAuthenticatedState();
        state.recoveryMode = "success";
        renderAuth();
      } else {
        const result = await api("/api/password/forgot", {method: "POST", body: JSON.stringify(payload)});
        state.recoveryEmail = payload.email;
        state.recoveryNotice = result.message;
        renderAuth();
      }
    } catch (error) {
      feedback.textContent = error.message;
      feedback.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}

function renderAccountSecurity() {
  if (state.user.role !== "player") return "";
  return `<section class="panel account-security-panel">
    <div class="panel-heading"><div><h2>Segurança da conta</h2><span class="subtle">Proteja seu cadastro e suas movimentações.</span></div></div>
    <div class="account-security-grid">
      <form class="account-security-form" data-account-security="change">
        <h3>Alterar minha senha</h3>
        <p>Depois da alteração, será necessário entrar novamente em todos os dispositivos.</p>
        ${accountPasswordField("current-password", "currentPassword", "Senha atual", "current-password")}
        ${accountPasswordField("change-password", "newPassword", "Nova senha")}
        ${accountPasswordField("change-confirm", "confirmPassword", "Confirme a nova senha")}
        <p class="auth-form-feedback" role="alert" hidden></p>
        <button class="save-button" type="submit">Alterar senha</button>
      </form>
      <form class="account-security-form" data-account-security="logout-all">
        <h3>Encerrar todas as sessões</h3>
        <p>Saia da sua conta em todos os dispositivos, inclusive neste, e invalide links de recuperação pendentes.</p>
        ${accountPasswordField("logout-password", "currentPassword", "Confirme sua senha", "current-password")}
        <p class="auth-form-feedback" role="alert" hidden></p>
        <button type="submit" class="member-action">Sair de todos os dispositivos</button>
      </form>
    </div>
  </section>`;
}

function bindAccountSecurity() {
  bindPasswordVisibility();
  app.querySelectorAll("[data-account-security]").forEach(form => form.addEventListener("submit", async event => {
    event.preventDefault();
    if (state.securitySubmitting) return;
    const action = form.dataset.accountSecurity;
    const feedback = form.querySelector(".auth-form-feedback");
    const button = form.querySelector("button[type=submit]");
    const payload = Object.fromEntries(new FormData(form).entries());
    feedback.hidden = true;
    if (action === "change" && payload.newPassword !== payload.confirmPassword) {
      feedback.textContent = "As senhas não coincidem.";
      feedback.hidden = false;
      return;
    }
    state.securitySubmitting = true;
    button.disabled = true;
    try {
      await api("/api/password/" + action, {method: "POST", body: JSON.stringify(payload)});
      clearAuthenticatedState();
      state.authNotice = action === "change" ? "Senha alterada com sucesso. Entre com sua nova senha." : "Todas as sessões foram encerradas.";
      renderAuth();
    } catch (error) {
      feedback.textContent = error.message;
      feedback.hidden = false;
    } finally {
      state.securitySubmitting = false;
      button.disabled = false;
    }
  }));
}

function securityFormEditing() {
  return state.securitySubmitting || (state.tab === "account" && Array.from(app.querySelectorAll(".account-security-form input")).some(input => Boolean(input.value)));
}

function renderAuth() {
  stopMatchClockTimer();
  if (state.recoveryMode === "success") { renderPasswordResetSuccess(); return; }
  if (state.recoveryMode?.startsWith("verify-")) { renderEmailVerification(); return; }
  if (state.recoveryMode) { renderRecoveryAuth(); return; }
  const register = state.register;
  const policyVersion = register ? String(document.querySelector('meta[name="futscores-policy-version"]')?.content || "") : "";
  const policyAvailable = /^[a-f0-9]{64}$/.test(policyVersion);
  const policyReviewed = register && document.querySelector('meta[name="futscores-policy-reviewed"]')?.content === "1";
  app.innerHTML = `
    <main class="auth-page">
      <section class="auth-hero">
        <a class="brand" href="/" aria-label="Fut Scores — início">FUT<span>//</span>SCORES</a><button class="auth-back-home" type="button" data-back-public>← Ver bolões disponíveis</button>
        <div class="hero-copy">
          <p class="eyebrow">Seu futebol vale mais</p>
          <h1>Palpite.<br><span>Pontue.</span><br><em>E ganhe.</em></h1>
          <p>Junte a galera, dê seus palpites e mostre quem realmente entende de futebol. Acerte, some pontos e concorra a prêmios em dinheiro a cada rodada.</p>
          <div class="hero-steps" aria-label="Como funciona o bolão">
            <div class="hero-step"><span>01</span><strong>Dê seu palpite</strong><small>Escolha os placares</small></div>
            <div class="hero-step"><span>02</span><strong>Some pontos</strong><small>Suba no ranking</small></div>
            <div class="hero-step"><span>03</span><strong>Concorra</strong><small>Dispute o prêmio</small></div>
          </div>
          <button class="hero-cta" type="button" data-mode="register">Quero participar <span aria-hidden="true">→</span></button>
        </div>
      </section>
      <section class="auth-side">
        <form class="auth-card" id="auth-form">
          <p class="eyebrow">${register ? "Faça parte do bolão" : "Entre para jogar"}</p>
          <h2>${register ? "Entre para o time" : "A bola está rolando"}</h2>
          ${state.authNotice ? `<p class="account-security-notice" role="status">${escapeText(state.authNotice)}</p>` : ""}
          <div class="auth-tabs" role="tablist">
            <button type="button" data-mode="login" class="${register ? "" : "active"}">Entrar</button>
            <button type="button" data-mode="register" class="${register ? "active" : ""}">Criar cadastro</button>
          </div>
          ${register ? `<div class="field"><label for="name">Nome</label><input id="name" name="name" autocomplete="name" placeholder="Como a galera te chama?" required minlength="2" maxlength="60"></div>` : ""}
          <div class="field"><label for="email">E-mail</label><input id="email" name="email" type="email" autocomplete="email" maxlength="254" placeholder="voce@email.com" required></div>
          <div class="field"><label for="password">Senha</label><div class="password-input-wrap">
            <input id="password" name="password" type="password" autocomplete="${register ? "new-password" : "current-password"}" placeholder="${register ? "Mínimo de 8 caracteres" : "Sua senha"}" required minlength="8" maxlength="1024">
            <button class="password-visibility-toggle" type="button" aria-label="Mostrar senha" aria-pressed="false">
              <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="password-eye-slash" d="m3 3 18 18"/></svg>
            </button>
          </div></div>
          ${register ? accountPasswordField("register-confirm", "passwordConfirmation", "Confirme a senha") : ""}
          <button type="button" class="auth-recovery-link" data-forgot-password>${register ? "Já tem conta? Recupere sua senha" : "Esqueci minha senha"}</button>
          ${register ? `<div class="field"><label for="team">Time do coração</label><select id="team" name="team" required><option value="">Escolha seu time</option>${state.teams.map((team) => `<option value="${escapeText(team.name)}">${escapeText(team.name)}</option>`).join("")}</select></div>` : ""}
          ${register ? `<div class="field"><label for="phone">Telefone (opcional)</label><input id="phone" name="phone" type="tel" autocomplete="tel" maxlength="30" placeholder="(11) 99999-9999"></div>
          <div class="field"><label for="pixKey">Chave Pix (opcional)</label><input id="pixKey" name="pixKey" maxlength="140" placeholder="CPF, e-mail, telefone ou chave aleatória"></div>` : ""}
          ${register ? `<div class="auth-policy-note">
            <label class="auth-age-confirmation"><input type="checkbox" name="adultConfirmed" required><span>Declaro ter 18 anos completos ou mais.</span></label>
            <fieldset class="auth-policy-acceptance">
              <legend>Termos e políticas</legend>
              <p class="auth-policy-links"><a href="/institucional#termos" target="_blank" rel="noopener noreferrer">Termos de uso</a><a href="/institucional#regras" target="_blank" rel="noopener noreferrer">Regulamento dos bolões</a><a href="/institucional#privacidade" target="_blank" rel="noopener noreferrer">Política de privacidade</a><a href="/institucional#cookies" target="_blank" rel="noopener noreferrer">Política de cookies</a><a href="/institucional#responsavel" target="_blank" rel="noopener noreferrer">Participação responsável</a></p>
              <label class="auth-policy-confirmation"><input type="checkbox" name="termsAccepted" required><span>Li e aceito os Termos de uso e o Regulamento dos bolões.</span></label>
              <label class="auth-policy-confirmation"><input type="checkbox" name="privacyAcknowledged" required><span>Li e estou ciente das políticas de privacidade, cookies e participação responsável.</span></label>
              <input type="hidden" name="policyVersion" value="${policyAvailable ? escapeText(policyVersion) : ""}">
              ${policyAvailable ? `<p class="auth-policy-version">Versão: ${escapeText(policyVersion.slice(0, 12))}${policyReviewed ? "" : " · Documento em revisão"}</p>` : '<p class="auth-policy-unavailable" role="alert">Documentos indisponíveis. Recarregue a página para continuar.</p>'}
            </fieldset>
          </div>` : ""}
          ${register ? '<p class="demo-note">Você receberá um link de confirmação de e-mail para ativar seu cadastro.</p>' : '<button type="button" class="auth-recovery-link" data-email-resend>Reenviar confirmação de e-mail</button>'}
          <button class="primary-button" type="submit"${register && !policyAvailable ? " disabled" : ""}>${register ? "Criar meu perfil" : "Entrar no bolão"} <span aria-hidden="true">→</span></button>
          ${register ? "" : `<p class="demo-note">No site publicado, crie seu perfil pelo cadastro. A conta demo existe apenas no ambiente local.</p>`}
        </form>
      </section>
    </main>${renderInstitutionalFooter()}`;

  bindPhoneMask(app);
  app.querySelector("[data-back-public]")?.addEventListener("click", async () => {
    state.authVisible = false;
    if (!state.publicCatalog) {
      try {
        const [catalog, teams] = await Promise.all([fetchCatalog(null), api("/api/teams")]);
        state.publicCatalog = catalog;
        state.teams = teams.teams || [];
      } catch (error) { toast(error.message, true); return; }
    }
    if (!state.recoveryMode) renderPublicHome();
  });
  app.querySelectorAll("[data-mode]").forEach((button) => {
    button.addEventListener("click", async () => {
      state.register = button.dataset.mode === "register";
      if (state.register && !state.teams.length) {
        try {
          const teams = await api("/api/teams");
          state.teams = teams.teams || [];
        } catch (error) { toast(error.message, true); }
      }
      renderAuth();
    });
  });
  bindPasswordVisibility();
  app.querySelector("[data-forgot-password]")?.addEventListener("click", () => openPasswordRecovery(app.querySelector("#email")?.value || ""));
  app.querySelector("[data-email-resend]")?.addEventListener("click", () => openEmailVerification(app.querySelector("#email")?.value || ""));
  app.querySelector("#auth-form").addEventListener("submit", submitAuth);
}

async function openInitialPlayerCatalog() {
  const [pixPayment, catalog] = await Promise.all([
    api("/api/payment-info"), fetchCatalog(null, Boolean(state.data?.optimized)),
  ]);
  state.pixPayment = pixPayment;
  state.loggedCatalog = catalog;
  state.catalogSeason = null;
  state.publicFilter = "active";
  state.poolSearch = "";
  state.publicDetail = null;
  state.loggedDetail = false;
  state.tab = "boloes";
  state.poolSection = "picks";
  startStateSync();
}

async function submitAuth(event) {
  event.preventDefault();
  const button = event.currentTarget.querySelector?.("button[type=submit]");
  if (button?.disabled) return;
  const form = new FormData(event.currentTarget);
  const payload = Object.fromEntries(form.entries());
  if (state.register) {
    if (typeof payload.passwordConfirmation === "string" && payload.password !== payload.passwordConfirmation) {
      toast("As senhas não coincidem.", true);
      return;
    }
    payload.adultConfirmed = payload.adultConfirmed === "on";
    payload.termsAccepted = payload.termsAccepted === "on";
    payload.privacyAcknowledged = payload.privacyAcknowledged === "on";
    payload.policyVersion = typeof payload.policyVersion === "string" ? payload.policyVersion : "";
  }
  if (button) button.disabled = true;
  try {
    const result = await api(state.register ? "/api/register" : "/api/login", {
      method: "POST", body: JSON.stringify(payload),
    });
    if (result.verificationRequired) {
      openEmailVerification(payload.email, result.emailSent
        ? "Enviamos o link de confirmação. Confira sua caixa de entrada."
        : "Seu cadastro está pendente, mas o envio falhou. Aguarde um minuto e solicite um novo link.");
      return;
    }
    state.user = result.user;
    state.authNotice = "";
    state.adminSection = "overview";
    resetAdminSeason();
    state.register = false;
    state.selectedPoolRoundId = null;
    state.manualCreditAttempt = null;
    state.rankingKind = null;
    state.rankingSeason = null;
    clearRankingSelection();
    state.historySeason = null;
    state.historyParticipation = "mine";
    state.historyPoolFilter = "all";
    state.historyPage = 1;
    state.selectedHistory = null;
    state.historyQuery = "";
    state.data = await fetchUserState(null, true);
    state.teams = state.data.teams || state.teams;
    shownWalletActivityIds.clear();
    observeWalletActivity(state.data.walletActivity || [], true);
    state.withdrawalRequestKey = null;
    state.withdrawalSubmitting = false;
    if (state.user.role === "admin") {
      state.adminData = await fetchAdminData();
      state.tab = "admin";
    } else {
      await openInitialPlayerCatalog();
    }
    renderApp();
    toast(`Bem-vindo(a), ${result.user.name}!`);
  } catch (error) {
    if (error.code === "EMAIL_VERIFICATION_REQUIRED") {
      openEmailVerification(payload.email, error.message);
      return;
    }
    toast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
}

function initials(name) {
  return name.split(/\s+/).slice(0, 2).map((part) => part[0] || "").join("").toUpperCase();
}

function formatKickoff(iso) {
  const date = new Date(iso);
  return `${date.toLocaleDateString("pt-BR", { weekday: "short", day: "2-digit", month: "2-digit" })} · ${date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" })}`;
}

function formatMatchCardDate(iso) {
  const dateParts = new Intl.DateTimeFormat("pt-BR", {
    weekday: "long",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  }).formatToParts(new Date(iso)).reduce((parts, part) => {
    parts[part.type] = part.value;
    return parts;
  }, {});
  return `${dateParts.weekday.toLocaleUpperCase("pt-BR")} ${dateParts.day}.${dateParts.month}.${dateParts.year}`;
}

function formatMatchCardTime(iso) {
  return new Date(iso).toLocaleTimeString("pt-BR", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

// Apresentação compacta, mantendo o horário local e a contagem existente.
function formatPickGameDate(iso) {
  const parts = new Intl.DateTimeFormat("pt-BR", {
    weekday: "short", day: "2-digit", month: "short", year: "numeric",
  }).formatToParts(new Date(iso)).reduce((result, part) => {
    result[part.type] = part.value;
    return result;
  }, {});
  return `${parts.weekday.replace(/\./g, "")}, ${parts.day} ${parts.month.replace(/\./g, "")} ${parts.year} · ${formatMatchCardTime(iso)}`.toLocaleUpperCase("pt-BR");
}

function formatPickCountdown(label) {
  return label.replace(/^Palpites fecham em /, "Fecha em ").replace(/(\d+) dias?\b/, "$1d").replace(/(\d+)min\b/, "$1m");
}

function readPoolLogo(file) {
  if (!file) return Promise.resolve(null);
  if (!/[.]?(png|jpe?g|webp)$/i.test(file.name) && !["image/png", "image/jpeg", "image/webp"].includes(file.type)) {
    return Promise.reject(new Error("A logo deve ser PNG, JPG ou WebP."));
  }
  if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 512000) {
    return Promise.reject(new Error("Selecione uma imagem PNG, JPG ou WebP de até 500 KB."));
  }
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error("Não foi possível ler a imagem selecionada."));
    reader.readAsDataURL(file);
  });
}

function formatCurrency(cents) {
  return new Intl.NumberFormat("pt-BR", {
    style: "currency",
    currency: "BRL",
  }).format(cents / 100);
}

function formatBrazilianPhone(value) {
  const digits = String(value).replace(/\D/g, "").slice(0, 11);
  if (digits.length <= 2) return digits ? `(${digits}` : "";
  const areaCode = digits.slice(0, 2);
  const subscriber = digits.slice(2);
  if (digits.length <= 6) return `(${areaCode}) ${subscriber}`;
  const subscriberPrefixLength = digits.length === 11 ? 5 : 4;
  return `(${areaCode}) ${subscriber.slice(0, subscriberPrefixLength)}-${subscriber.slice(subscriberPrefixLength)}`;
}

function bindPhoneMask(root) {
  root.querySelectorAll('input[type="tel"][name="phone"]').forEach((input) => {
    const applyMask = () => {
      const cursor = input.selectionStart;
      const digitsBeforeCursor = input.value.slice(0, cursor ?? input.value.length).replace(/\D/g, "").length;
      const formatted = formatBrazilianPhone(input.value);
      if (formatted === input.value) return;
      input.value = formatted;
      if (cursor === null) return;
      let digitCount = 0;
      let nextCursor = 0;
      while (nextCursor < formatted.length && digitCount < digitsBeforeCursor) {
        if (/\d/.test(formatted[nextCursor])) digitCount += 1;
        nextCursor += 1;
      }
      input.setSelectionRange(nextCursor, nextCursor);
    };
    input.addEventListener("input", applyMask);
    applyMask();
  });
}

function roundOverviewMetrics(round) {
  const matches = Array.isArray(round.matches) ? round.matches : [];
  const count = round.matchCount ?? matches.length;
  const saved = matches.filter(match => match.pick).length;
  return { count, saved, paid: round.paidCount ?? 0, percent: count ? Math.min(100, Math.round(saved / count * 100)) : 0 };
}

function updateRoundOverviewMetrics(round) {
  if (!round) return;
  const hero = app.querySelector(".player-round-hero");
  if (!hero) return;
  const {count, saved, paid, percent} = roundOverviewMetrics(round);
  const setText = (selector, value) => {
    const element = hero.querySelector(selector);
    if (element) element.textContent = String(value);
  };
  setText("[data-round-game-count]", count);
  setText("[data-round-saved-count]", saved + "/" + count);
  setText("[data-round-paid-count]", paid);
  setText("[data-round-progress-label]", saved + "/" + count);
  setText("[data-round-progress-percent]", percent + "%");
  const bar = hero.querySelector("[data-round-progress-bar]");
  if (bar) { bar.value = percent; bar.textContent = percent + "%"; }
}

function renderRoundHero() {
  if (state.user.role === "admin") {
    const { selected } = adminRoundSelection(adminSeasonView());
    return renderAdminRoundHero(selected);
  }
  const round = state.data.round;
  const matches = Array.isArray(round.matches) ? round.matches : [];
  const matchCount = round.matchCount ?? matches.length;
  const paidCount = round.paidCount ?? 0;
  const isCompetition = Boolean(round.competitionId);
  const fee = formatCurrency(round.prizeCents);
  const userPaid = formatCurrency(round.userPaidCents);
  const totalCollected = formatCurrency(round.totalCollectedCents || 0);
  const paid = round.paymentPaid;
  const metrics = roundOverviewMetrics(round);
  const kind = isCompetition ? "competition" : "weekly";
  const logo = registeredPoolLogo(kind, isCompetition ? round.competitionId : round.id, round.logoDataUrl || (isCompetition ? state.data.competition?.logoDataUrl : ""));
  return `
    <section class="round-hero player-round-hero pool-art-card ${poolTheme(kind, round.competitionName || round.name)}${paid ? " payment-paid" : ""}">
      <div class="round-hero-main">
        <div class="round-overview-heading">
          <div class="round-overview-title"><p class="eyebrow">${escapeText(round.dateRange)}</p><h1>${escapeText(round.name)}</h1></div>
          ${logo ? poolCoverLogo(logo, round.competitionName || round.name, "round-overview-logo") : ""}
        </div>
        <div class="round-subtitle round-metrics">
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="m12 7 3 2v4l-3 2-3-2V9l3-2Z M9 9l-5-1m8 7v6m3-8 5 4"/></svg><strong data-round-game-count>${matchCount}</strong> jogos</span>
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="3" width="18" height="18" rx="4"/><path d="m7 12 3 3 7-7"/></svg><strong data-round-saved-count>${metrics.saved}/${matchCount}</strong> palpites</span>
          <span><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="8" r="3"/><path d="M2 20v-2a7 7 0 0 1 14 0v2m1-15a3 3 0 0 1 0 6m1 3a5 5 0 0 1 4 5v1"/></svg><strong data-round-paid-count>${paidCount}</strong><span class="round-metric-participants"> participantes confirmados</span></span>
        </div>
        <div class="round-overview-progress">
          <div><span>Palpites: <strong data-round-progress-label>${metrics.saved}/${matchCount}</strong></span><strong data-round-progress-percent>${metrics.percent}%</strong></div>
          <progress max="100" value="${metrics.percent}" class="pick-progress-bar" data-round-progress-bar aria-label="Progresso total de palpites salvos">${metrics.percent}%</progress>
        </div>
        <p class="round-eligibility${paid ? " eligible" : " ineligible"}"><span class="round-eligibility-icon" aria-hidden="true">${paid ? "✓" : "!"}</span><span>${paid ? `Você está confirmado(a) e concorrendo ${isCompetition ? "nesta temporada." : "nesta rodada."}` : "Pagamento pendente: seus palpites não entram na disputa nem na classificação."}</span></p>
        <div class="round-alerts" data-round-alerts role="status" aria-live="polite">${renderRoundActionAlerts(round)}</div>
      </div>
      <aside class="fee-card" data-fee-card>
        <div class="fee-head"><p class="fee-caption">Premiação até o momento</p><span class="fee-pill${paid ? " paid" : ""}">${paid ? "Pago" : "Pendente"}</span></div>
        <strong class="fee-total" data-fee-total>${formatCurrency(round.prizePoolCents || 0)}</strong>
        <div class="fee-details">
          <span><small>${isCompetition ? "Inscrição única da temporada" : "Participação por pessoa"}</small><strong data-fee-weekly>${fee}</strong></span>
          <span><small>${isCompetition ? "Sua inscrição" : "Sua participação"}</small><strong data-fee-user-paid>${userPaid}</strong></span>
          <span><small>Total arrecadado</small><strong data-fee-gross>${totalCollected}</strong></span>
          <span class="fee-deadline"><small>Fechamento · início do 1º jogo</small><strong data-fee-deadline>${formatRoundDeadline(round.paymentDeadline)}</strong></span>
        </div>
        <p class="fee-participants"><span data-fee-paid-count>${paidCount}</span> inscrição(ões) confirmada(s) · comissão administrativa de ${round.adminFeePercent || 0}%${isCompetition ? " sobre o total da temporada" : ""}</p>
      </aside>
    </section>`;
}

// Uma única mensagem de saldo para a inscrição semanal ainda aberta.
function getWeeklyWalletShortfall(round) {
  if (state.user?.role !== "player" || !round?.id || round.competitionId ||
      round.status !== "active" || round.paymentPaid || !round.paymentOpen || round.picksLocked) return 0;
  return Math.max(0, Number(round.prizeCents || 0) - Number(state.data?.walletBalanceCents || 0));
}

function renderPaymentOptions() {
  if (state.user.role === "admin") return "";
  const round = state.data.round;
  if (round.competitionId) return "";
  if (!round.id || round.status !== "active" || round.paymentPaid || !round.paymentOpen) {
    return "";
  }
  const balance = Number(state.data.walletBalanceCents || 0);
  const fee = Number(round.prizeCents || 0);
  const enoughBalance = balance >= fee;
  if (!enoughBalance) {
    const shortfall = getWeeklyWalletShortfall(round);
    if (!shortfall) return "";
    return `<section class="panel wallet-entry-panel wallet-entry-shortfall" aria-labelledby="wallet-entry-shortfall-title">
      <div class="wallet-entry-shortfall-heading">
        <span class="wallet-entry-shortfall-icon" aria-hidden="true">!</span>
        <div><h2 id="wallet-entry-shortfall-title">Saldo insuficiente</h2><p>Adicione saldo para liberar os palpites desta rodada.</p></div>
      </div>
      <div class="wallet-entry-amounts">
        <div><span>Inscrição</span><strong>${formatCurrency(fee)}</strong></div>
        <div><span>Seu saldo</span><strong>${formatCurrency(balance)}</strong></div>
        <div class="wallet-entry-amount-missing"><span>Falta</span><strong>${formatCurrency(shortfall)}</strong></div>
      </div>
      <button class="save-button wallet-entry-shortfall-action" type="button" data-tab="wallet">Adicionar saldo via Pix</button>
    </section>`;
  }
  return `<section class="panel pix-payment-panel wallet-entry-panel">
    <div class="panel-heading"><div><h2>Inscrição pela carteira</h2>
      <span class="subtle">Valor desta rodada: <strong>${formatCurrency(fee)}</strong></span></div></div>
    <p>Saldo disponível: <strong>${formatCurrency(balance)}</strong>.</p>
    <p class="wallet-entry-available">Seu saldo é suficiente. Ao confirmar sua participação, a administração descontará automaticamente o valor da inscrição.</p>
    <button class="save-button" type="button" data-tab="wallet">Ver minha carteira</button>
  </section>`;
}

function renderRoundParticipants() {
  const round = state.data.round;
  const participants = Array.isArray(round.participants) ? round.participants : [];
  const eligibleParticipants = participants.filter((participant) => participant.paid);
  const { paymentDeadline, paymentOpen } = round;
  if (!round.id || !eligibleParticipants.length) return "";
  const deadlineLabel = paymentDeadline
    ? new Date(paymentDeadline).toLocaleString("pt-BR", {
      day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit",
    })
    : "aguardando o primeiro jogo válido";
  return `<section class="panel round-participants">
    <div class="panel-heading"><div><h2>Participantes elegíveis</h2>
      <span class="subtle">${eligibleParticipants.length} participante(s) confirmado(s) · prazo: ${deadlineLabel}${paymentOpen ? "" : " · encerrado"}</span></div></div>
    <div class="round-participant-list">${eligibleParticipants.map((participant) => `
      <div class="round-participant">
        <span><strong>${escapeText(participant.name)}</strong><small>${escapeText(participant.team)}</small></span>
        <b class="participant-paid">Confirmado · concorrendo</b>
      </div>`).join("")}</div>
  </section>`;
}

const ACTIVE_POOL_SECTIONS = [
  ["picks", "Palpites"],
  ["ranking", "Classificação"],
  ["participants", "Participantes"],
  ["prizes", "Premiação"],
];

function hasActivePoolNavigation() {
  return state.user?.role === "player" && Boolean(state.data?.round?.id)
    && state.data.round.status === "active";
}

function activePoolSection() {
  if (state.tab === "ranking") return "ranking";
  return ["participants", "prizes"].includes(state.poolSection) ? state.poolSection : "picks";
}

function renderActivePoolNavigation() {
  if (!hasActivePoolNavigation()) return "";
  const selected = activePoolSection();
  return `<nav class="active-pool-nav" aria-label="Navegação do bolão">
    ${ACTIVE_POOL_SECTIONS.map(([key, label]) => `<button type="button" data-pool-section="${key}" class="${selected === key ? "active" : ""}" ${selected === key ? 'aria-current="page"' : ""}>${label}</button>`).join("")}
  </nav>`;
}

function selectActivePoolSection(section) {
  if (!hasActivePoolNavigation() || !ACTIVE_POOL_SECTIONS.some(([key]) => key === section)) return;
  if (activePoolSection() === section) return;

  // Uma mudança de aba não pode descartar um palpite ainda em edição ou salvando.
  if (state.tab === "picks" && hasUnsubmittedPicks()) {
    toast("Conclua os placares e aguarde a confirmação de salvamento antes de trocar de aba. Se desistir de um palpite incompleto, volte os campos ao último valor salvo.");
    return;
  }

  state.selectedMember = null;
  state.playerProfileId = null;
  state.compareOpen = false;
  if (section === "ranking") {
    state.poolSection = "picks";
    return openRankingForCurrentPool(true);
  } else {
    state.tab = "picks";
    state.poolSection = section;
  }
  renderApp();
  app.querySelector(`[data-pool-section="${section}"]`)?.focus({ preventScroll: true });
}

function renderActivePoolParticipants() {
  const round = state.data.round;
  const eligible = (round.participants || []).filter(participant => participant.paid);
  const label = round.competitionId ? "Temporada" : "Rodada";
  return `<section class="panel active-pool-participants">
    <div class="panel-heading"><div><h2>Participantes elegíveis</h2>
      <span class="subtle">${eligible.length} participante(s) confirmado(s) · ${label}</span></div></div>
    ${eligible.length ? `<div class="round-participant-list active-pool-participant-list">${eligible.map(participant =>
      `<article class="round-participant">
        <div class="active-pool-participant-identity">${teamCrest(participant.team || "Time não informado", "standing-crest")}<div>
          <strong>${escapeText(participant.name)}${participant.id === state.user.id ? " (você)" : ""}</strong>
          <small>${escapeText(participant.team || "Time não informado")}</small>
        </div></div>
        <b class="participant-paid">Confirmado</b>
      </article>`).join("")}</div>`
      : '<p class="empty-note">Ainda não há participantes elegíveis neste bolão.</p>'}
  </section>`;
}

function basePositionPrizes(poolCents, percentages) {
  if (!Number.isSafeInteger(poolCents) || poolCents < 0 ||
      !Array.isArray(percentages) || !percentages.length || percentages.length > 10 ||
      percentages.some(percent => !Number.isInteger(percent) || percent < 1 || percent > 100) ||
      percentages.reduce((total, percent) => total + percent, 0) !== 100) return [];
  // Mesma regra de centavos da distribuição base no servidor (sem empates).
  const pool = BigInt(poolCents);
  const amounts = percentages.map(percent => Number(pool * BigInt(percent) / 100n));
  amounts[0] += poolCents - amounts.reduce((total, amount) => total + amount, 0);
  return percentages.map((percent, index) => ({place: index + 1, percent, amountCents: amounts[index]}));
}

function renderActivePoolPrizes() {
  const round = state.data.round;
  const isCompetition = Boolean(round.competitionId);
  const competition = isCompetition && Number(state.data.competition?.id) === Number(round.competitionId)
    ? state.data.competition : null;
  const net = Number(competition?.prizePoolCents ?? round.prizePoolCents ?? 0);
  const gross = Number(competition?.grossCents ?? round.grossCollectedCents ?? round.totalCollectedCents ?? 0);
  const adminFee = Number(competition?.adminFeeCents ?? round.adminFeeCents ?? 0);
  const participationFee = Number(competition?.entryFeeCents ?? round.prizeCents ?? 0);
  const distribution = basePositionPrizes(net, competition?.payoutPercentages ?? round.payoutPercentages);
  return `<section class="panel active-pool-prize">
    <div class="panel-heading"><div><h2>${isCompetition ? "Premiação da temporada" : "Premiação da rodada"}</h2>
      <span class="subtle">Valores de referência com a arrecadação atual.</span></div></div>
    <div class="active-pool-prize-summary">
      <div class="active-pool-prize-net"><span>Premiação líquida prevista</span><strong>${formatCurrency(net)}</strong></div>
      <div class="active-pool-prize-metrics">
        <div><span>${isCompetition ? "Inscrição única" : "Inscrição por pessoa"}</span><strong>${formatCurrency(participationFee)}</strong></div>
        <div><span>Arrecadação confirmada</span><strong>${formatCurrency(gross)}</strong></div>
        <div><span>Comissão administrativa (${Number(round.adminFeePercent || 0)}%)</span><strong>${formatCurrency(adminFee)}</strong></div>
      </div>
    </div>
    <div class="active-pool-prize-breakdown">
      <h3>Distribuição base por posição</h3>
      ${distribution.length ? `<div class="active-pool-prize-list">${distribution.map(prize => `<article class="active-pool-prize-row">
          ${renderStandingRank(prize.place)}
          <div><strong>${prize.place}º lugar</strong><span>${prize.percent}% do prêmio líquido</span></div>
          <b>${formatCurrency(prize.amountCents)}</b>
        </article>`).join("")}</div>
        <p class="subtle">Valores sem empates e com arrecadação atual. A distribuição final segue os critérios de desempate e a classificação ao encerramento ${isCompetition ? "da temporada" : "da rodada"}. Inscrições confirmadas compõem a premiação mesmo sem palpite. Se faltarem posições premiadas, a parcela restante será redistribuída proporcionalmente entre os palpiteiros classificados.</p>`
        : '<p class="empty-note">Distribuição ainda não disponível.</p>'}
    </div>
  </section>`;
}

function renderActivePoolContent() {
  const section = activePoolSection();
  if (section === "participants") return renderActivePoolParticipants();
  if (section === "prizes") return renderActivePoolPrizes();
  return `${renderPaymentOptions()}${renderPicks()}`;
}

function renderRules(scoringVersion = state.data.round.scoringVersion) {
  const legacy = scoringVersion < 2;
  return `<aside class="panel rule-card"><h3>✳ &nbsp;Regra do jogo</h3>
    ${legacy ? `<div class="rule-row"><span class="rule-value">10</span><span>Placar exato</span></div>
      <div class="rule-row"><span class="rule-value">3</span><span>Vencedor / empate</span></div>
      <div class="rule-row"><span class="rule-value">1</span><span>Gols do mandante</span></div>
      <div class="rule-row"><span class="rule-value">1</span><span>Gols do visitante</span></div>
      <div class="rule-row"><span class="rule-value">1</span><span>Diferença de gols</span></div>
      <p class="rule-note">Esta rodada mantém a regra de pontuação anterior.</p>` : `
      <div class="rule-row"><span class="rule-value">3</span><span>Acertar vitória ou empate</span></div>
      <div class="rule-row"><span class="rule-value">2</span><span>Gols do mandante</span></div>
      <div class="rule-row"><span class="rule-value">2</span><span>Gols do visitante</span></div>
      <div class="rule-row"><span class="rule-value">3</span><span>Diferença de gols</span></div>
      <div class="rule-row"><span class="rule-value">5</span><span>Resultado azarão: menos de 10% dos outros participantes elegíveis</span></div>
      <div class="rule-row"><span class="rule-value">2×</span><span>Escolha um jogo por rodada; dobra também o bônus azarão</span></div>
      <p class="rule-note">No bônus do azarão, seu palpite não entra na conta: com 12 outros participantes elegíveis, 1 acerto representa 8,3% e dá o bônus se o resultado estiver correto. Sem outros palpites elegíveis, não há bônus. A escolha do 2× fica travada quando a partida começa, e o dobro só entra após o resultado oficial. Vale o placar dos 90 minutos (ou 120 com prorrogação); pênaltis contam como empate e seus gols não entram.</p>`}
  </aside>`;
}

async function fetchLiveScoreEvent(eventId) {
  return api(`/api/live-score/${encodeURIComponent(eventId)}`);
}

async function syncLiveScoreEvents() {
  if (!state.user || state.tab !== "picks" || activePoolSection() !== "picks" || state.loggedDetail || state.data?.round?.status !== "active" || !state.data?.round?.matches || liveScoreSyncInProgress) return;
  if (document.visibilityState === "hidden") return;
  const matches = state.data.round.matches.filter((match) => match.sofascoreId && match.started && !match.cancelled && (match.homeResult == null || match.awayResult == null) && !(["finished", "cancelled"].includes(state.liveScores?.[match.id]?.statusType)));
  if (!matches.length) return;
  liveScoreSyncInProgress = true;
  try {
    const results = await Promise.all(matches.map(async (match) => {
      try {
        return [match.id, await fetchLiveScoreEvent(match.sofascoreId)];
      } catch (error) {
        console.warn(`FUTSCORES: falha ao consultar API-Football para a partida ${match.sofascoreId}.`, error);
        return [match.id, null];
      }
    }));
    let changed = false;
    for (const [matchId, liveData] of results) {
      if (!liveData) continue;
      const previous = state.liveScores[matchId];
      if (JSON.stringify(previous) !== JSON.stringify(liveData)) {
        state.liveScores[matchId] = liveData;
        changed = true;
      }
    }
    if (changed && state.tab === "picks" && !hasUnsubmittedPicks()) renderApp();
  } finally {
    liveScoreSyncInProgress = false;
  }
}

function startLiveScoreSync() {
  if (liveScoreTimer !== null) window.clearInterval(liveScoreTimer);
  void syncLiveScoreEvents();
  // API-Football recommends at most one livescore request per minute.
  liveScoreTimer = window.setInterval(syncLiveScoreEvents, 60_000);
}

function renderPickGameCompetition(match) {
  return `<header class="pick-game-competition"><svg class="pick-game-trophy" viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M8 21h8m-4-4v4m-5-17h10v5a5 5 0 0 1-10 0V4Z"/><path d="M7 6H4v2a4 4 0 0 0 4 4m9-6h3v2a4 4 0 0 1-4 4"/></svg><span class="match-tournament">${escapeText(match.tournament || "Torneio não informado")}</span></header>`;
}

function renderPickGameKickoff(match) {
  return `<span class="match-kickoff"><span class="pick-game-calendar" aria-hidden="true"></span><strong>${formatPickGameDate(match.startsAt)}</strong></span>`;
}

function renderMatches() {
  const matches = state.data.round.matches;
  if (!matches.length) return `<p class="empty-note">Ainda não há jogos para esta rodada.</p>`;
  return `<div class="match-list">${matches.map((match) => {
    const round = state.data.round;
    const started = match.started;
    const needsWeeklyWalletEntry = state.user.role !== "admin"
      && !round.competitionId && !round.paymentPaid && Number(round.prizeCents || 0) > 0;
    const walletInsufficient = needsWeeklyWalletEntry
      && Number(state.data.walletBalanceCents || 0) < Number(round.prizeCents || 0);
    const locked = match.cancelled || state.data.round.status === "finished" || started || state.data.round.picksLocked || walletInsufficient;
    const hasFinalScore = !match.cancelled && match.homeResult !== null && match.awayResult !== null;
    const showLiveScore = started && !match.cancelled;
    const liveData = state.liveScores?.[match.id] || null;
    const liveInProgress = liveData?.statusType === "inprogress";
    const liveFinished = liveData?.statusType === "finished";
    const liveUnavailable = liveData?.statusType === "cancelled";
    const liveClock = match.live ? getMatchClock(match.startsAt) : null;
    const countdownDeadline = match.startsAt;
    const showCountdown = !locked && !match.cancelled && !started
      && state.data.round.status === "active" && Boolean(countdownDeadline);
    const countdown = showCountdown ? getMatchCountdown(countdownDeadline) : null;
    const matchStatus = match.cancelled
      ? { label: "Anulado", className: "cancelled" }
      : hasFinalScore || liveFinished
      ? { label: "Finalizado", className: "finished" }
      : liveUnavailable
        ? { label: liveData.clockLabel || "Partida indisponível", className: "closed" }
      : liveInProgress
        ? { label: liveData.clockLabel === "Intervalo" ? "Intervalo" : `Ao vivo · ${liveData.clockLabel || liveClock?.label || ""}`, className: liveData.clockLabel === "Intervalo" ? "halftime" : "live" }
      : match.live
        ? liveClock?.halftime
          ? { label: "Intervalo", className: "halftime" }
          : { label: liveClock ? `Ao vivo · ${liveClock.label}` : "Ao vivo", className: "live" }
        : walletInsufficient
          ? { label: "Saldo insuficiente", className: "closed" }
        : state.data.round.picksLocked
          ? { label: "Fora da disputa", className: "closed" }
        : locked
          ? { label: "Palpite fechado", className: "closed" }
          : { label: "Palpite aberto", className: "open" };
    const [homePick, awayPick] = match.pick || ["", ""];
    const exactPick = !match.cancelled && match.pick !== null && match.homeResult !== null &&
      match.awayResult !== null && match.pick[0] === match.homeResult &&
      match.pick[1] === match.awayResult;
    // Pontuação exclusivamente fornecida pelo servidor após o resultado oficial.
    const earnedPoints = hasFinalScore && round.eligible && match.pick
      ? renderFinalPickPoints(match.pickPoints ?? 0, match.pickBreakdown, exactPick, match.pickBoosted)
      : "";
    const earnedExact = Boolean(earnedPoints && exactPick && Number(match.pickPoints) > 0);
    const resultLine = match.cancelled
      ? '<span class="match-result-note">Partida anulada. Os palpites foram preservados, mas este jogo não soma pontos.</span>'
      : hasFinalScore
        ? !round.eligible
          ? '<span class="match-criteria">Fora da disputa por falta de pagamento confirmado</span>'
          : '<span class="match-criteria">Você não enviou palpite para este jogo</span>'
        : `<span class="match-result-note">${escapeText(match.pick
          ? "Placar e pontos serão exibidos após o resultado oficial."
          : "Você não enviou palpite para este jogo.")}</span>`;
    const canChooseBoost = round.status === "active"
      && !round.boostLocked
      && !match.started
      && !walletInsufficient
      && (round.paymentOpen || round.eligible);
    const boostControl = round.scoringVersion >= 2
      ? match.pickBoosted
        ? match.cancelled
          ? `<span class="match-boost-tag">★ 2× travado · partida anulada</span>`
          : round.boostLocked || round.status === "finished"
              ? `<span class="match-boost-tag">★ ${hasFinalScore ? "Bônus 2× aplicado neste jogo" : "Sua pontuação será dobrada neste jogo"}</span>`
            : `<button class="match-boost-button selected" type="button" data-boost-match="${match.id}" aria-pressed="true">★ 2× escolhido · remover</button>`
        : !match.cancelled && canChooseBoost
          ? `<button class="match-boost-button" type="button" data-boost-match="${match.id}" aria-pressed="false">${round.boostMatchId ? "☆ Mover bônus 2× para cá" : "☆ Escolher este jogo para 2×"}</button>`
          : ""
      : "";
    const pickStatus = match.cancelled
      ? "Jogo anulado · palpites preservados"
      : started ? ""
      : match.pick
      ? "Palpite salvo"
      : walletInsufficient
        ? "Adicione saldo à carteira para participar desta rodada"
      : state.data.round.picksLocked
        ? "Prazo de pagamento encerrado · não elegível nesta rodada"
      : locked ? "Sem palpite neste jogo"
        : "Preencha os dois placares para salvar";
    return `<article class="match-card status-${matchStatus.className}${exactPick ? " exact-hit" : ""} pick-game-card${earnedExact ? " match-points-exact" : ""}" data-match-id="${match.id}">
      ${renderPickGameCompetition(match)}
      <div class="pick-game-body">
        <div class="match-meta">
          ${renderPickGameKickoff(match)}
          <div class="match-meta-top${started ? " match-meta-live" : " match-meta-scheduled"}">
            <span class="match-status ${matchStatus.className}"${match.live && !hasFinalScore && !liveFinished && !liveUnavailable && !(liveInProgress && liveData.clockLabel) ? ` data-match-clock data-starts-at="${escapeText(match.startsAt)}"` : ""}>${escapeText(matchStatus.label)}</span>
            ${countdown ? `<span class="match-countdown${countdown.closed ? " closed" : ""}" data-match-countdown data-countdown-style="compact" data-countdown-deadline="${escapeText(countdownDeadline)}">${formatPickCountdown(countdown.label)}</span>` : ""}
          </div>
        </div>
        ${boostControl ? `<div class="match-boost-controls">${boostControl}</div>` : ""}
        <div class="match-row${showLiveScore || hasFinalScore ? " match-row-started" : ""}">
          <div class="team"><span class="team-crest-slot">${teamCrest(match.home)}</span><span class="team-name">${escapeText(match.home)}</span></div>
          ${hasFinalScore
            ? `<div class="match-final-score pick-game-score"><strong>${match.homeResult} <i>×</i> ${match.awayResult}</strong></div>`
            : showLiveScore
              ? `<div class="match-live-score pick-game-score${liveFinished ? " is-final" : ""}">
                  <strong>${liveData && liveData.homeScore != null && liveData.awayScore != null ? `${liveData.homeScore} <i>×</i> ${liveData.awayScore}` : "– × –"}</strong>
                  ${!liveData || liveData.homeScore == null || liveData.awayScore == null ? `<span class="pick-game-score-pending">Aguardando placar</span>` : ""}
                </div>`
              : `<div class="pick-score-fields">
                  <input class="score-input" type="number" min="0" max="20" inputmode="numeric" aria-label="Palpite de gols do ${escapeText(match.home)}" value="${homePick}" ${locked ? "disabled" : ""}>
                  <span class="score-separator">×</span>
                  <input class="score-input" type="number" min="0" max="20" inputmode="numeric" aria-label="Palpite de gols do ${escapeText(match.away)}" value="${awayPick}" ${locked ? "disabled" : ""}>
                </div>`}
          <div class="team"><span class="team-crest-slot">${teamCrest(match.away)}</span><span class="team-name">${escapeText(match.away)}</span></div>
        </div>
        ${showLiveScore || hasFinalScore ? `<div class="match-pick-recap"><span>Seu palpite</span><strong>${match.pick ? `${match.pick[0]} × ${match.pick[1]}` : "Não enviado"}</strong></div>` : ""}
        ${pickStatus ? `<p class="pick-save-status${match.pick && !started && !match.cancelled ? " saved" : ""}" data-pick-status aria-live="polite">${pickStatus}</p>` : ""}
        ${earnedPoints}
        ${renderMatchPickDistribution(match)}
        ${earnedPoints ? "" : `<p class="match-points">${resultLine}</p>`}
      </div></article>`;
  }).join("")}</div>`;
}

// Graphic treatments do not recalculate scores, bonuses or eligibility.
const finalPointIcons = {
  trophy: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M8 21h8m-4-4v4m-5-17h10v5a5 5 0 0 1-10 0V4Z"/><path d="M7 6H4v2a4 4 0 0 0 4 4m9-6h3v2a4 4 0 0 1-4 4"/></svg>',
  target: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/><path d="M12 1v4m0 14v4M1 12h4m14 0h4"/></svg>',
  check: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16 9"/></svg>',
  people: '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><circle cx="9" cy="8" r="3"/><path d="M3 20v-2a6 6 0 0 1 12 0v2H3Zm13-15a3 3 0 0 1 0 6m2 3a5 5 0 0 1 3 4v2h-3"/></svg>'
};
function renderFinalPickPoints(points, breakdown, exact, boosted) {
  // The total and each criterion are already calculated (including 2×) by the API.
  const total = Number(points);
  const hasPoints = Number.isFinite(total) && total > 0;
  const isExact = Boolean(hasPoints && exact);
  const criteria = Array.isArray(breakdown) ? breakdown : [];
  const single = criteria.length === 1 && !isExact && !boosted;
  return `<section class="match-earned-points${isExact ? " is-exact" : hasPoints ? " is-partial" : " is-zero"}${single ? " is-single" : ""}" aria-label="Pontuação neste jogo">
    <div class="match-earned-heading">
      <div class="match-earned-total">${finalPointIcons[isExact ? "trophy" : "target"]}<strong>${hasPoints ? "+" : ""}${escapeText(Number.isFinite(total) ? total : 0)} <span>pts</span></strong></div>
      ${boosted ? '<span class="match-earned-boost" aria-label="Bônus 2 vezes">★ 2×</span>' : ""}
      ${isExact ? `<span class="match-earned-exact">${finalPointIcons.check} Placar exato</span>` : ""}
    </div>
    ${criteria.length ? `<ul class="match-earned-criteria" aria-label="Critérios acertados">${criteria.map(item =>
      `<li>${finalPointIcons.check}<span>${escapeText(item.label)} <b>+${escapeText(item.points)}</b></span></li>`
    ).join("")}</ul>` : '<p class="match-earned-empty">Nenhum critério pontuado</p>'}
  </section>`;
}

function renderMatchPickDistribution(match) {
  if (!match.started || match.cancelled) return "";
  const picks = (match.otherPicks || []).map((item) => item.pick);
  if (state.data.round.eligible && match.pick) picks.push(match.pick);
  const counts = new Map();
  for (const pick of picks) {
    const key = `${pick[0]}-${pick[1]}`;
    counts.set(key, (counts.get(key) || 0) + 1);
  }
  const distribution = [...counts.entries()]
    .map(([score, count]) => ({ score, count }))
    .sort((a, b) => b.count - a.count || a.score.localeCompare(b.score, undefined, { numeric: true }));

  return `<section class="match-pick-distribution" aria-label="Distribuição dos palpites revelados">
    <div class="match-pick-distribution-heading"><strong>${finalPointIcons.people} Palpites da galera</strong>
      <span>${picks.length} ${picks.length === 1 ? "palpite revelado" : "palpites revelados"}</span></div>
    ${distribution.length ? `<div class="match-pick-share-list">${distribution.map(({ score, count }) => {
      const percent = Math.round(count / picks.length * 100);
      return `<div class="match-pick-share">
        <strong>${score.replace("-", " × ")}</strong>
        <progress class="match-pick-share-track" aria-label="${score.replace("-", " a ")}: ${percent}%" max="100" value="${percent}"></progress>
        <b>${percent}%</b><small aria-label="${count} ${count === 1 ? "palpite" : "palpites"}">${count}</small>
      </div>`;
    }).join("")}</div>` : `<p class="match-pick-distribution-empty">Ainda não há palpites elegíveis registrados neste jogo.</p>`}
  </section>`;
}

function getMatchClock(startsAt, now = Date.now()) {
  const kickoff = Date.parse(startsAt);
  if (!Number.isFinite(kickoff) || now < kickoff) return null;
  const elapsedMinutes = Math.floor((now - kickoff) / 60_000);
  if (elapsedMinutes < 48) {
    return { label: `${elapsedMinutes + 1} min · 1º tempo`, halftime: false };
  }
  if (elapsedMinutes < 63) return { label: "Intervalo", halftime: true };
  const secondHalfMinute = 45 + elapsedMinutes - 63;
  return {
    label: `${Math.min(secondHalfMinute, 90)}${secondHalfMinute > 90 ? "+" : ""} min · 2º tempo`,
    halftime: false,
  };
}

function getMatchCountdown(deadline, now = Date.now(), prefix = "Palpites fecham em") {
  const deadlineTime = Date.parse(deadline);
  if (!Number.isFinite(deadlineTime)) return null;
  // Preserve o contador dos palpites; o contador do jogo termina exatamente no início.
  const remainingSeconds = prefix === "Jogo começa em"
    ? Math.ceil((deadlineTime - now) / 1_000)
    : Math.floor((deadlineTime - now) / 1_000);
  if (remainingSeconds <= 0) return { label: "", closed: true };

  const days = Math.floor(remainingSeconds / 86_400);
  const hours = Math.floor((remainingSeconds % 86_400) / 3_600);
  const minutes = Math.floor((remainingSeconds % 3_600) / 60);
  const seconds = remainingSeconds % 60;
  const parts = [];
  if (days) parts.push(`${days} ${days === 1 ? "dia" : "dias"}`);
  if (days || hours) parts.push(`${hours}h`);
  if (days || hours || minutes) parts.push(`${minutes}min`);
  parts.push(`${seconds}s`);
  return { label: `${prefix} ${parts.join(" ")}`, closed: false };
}

function updateMatchClocks() {
  app.querySelectorAll("[data-match-clock]").forEach((clock) => {
    const matchClock = getMatchClock(clock.dataset.startsAt);
    if (!matchClock) return;
    clock.textContent = matchClock.halftime ? "Intervalo" : `Ao vivo · ${matchClock.label}`;
    clock.classList.toggle("halftime", matchClock.halftime);
    clock.classList.toggle("live", !matchClock.halftime);
  });
  app.querySelectorAll("[data-match-countdown]").forEach((countdown) => {
    const isKickoff = countdown.dataset.countdownMode === "kickoff";
    const timeLeft = getMatchCountdown(countdown.dataset.countdownDeadline, Date.now(),
      isKickoff ? "Jogo começa em" : "Palpites fecham em");
    if (isKickoff && (!timeLeft || timeLeft.closed)) {
      countdown.textContent = "Aguardando resultado";
      countdown.classList.remove("match-countdown", "public-match-countdown");
      countdown.classList.add("public-match-pending");
      countdown.removeAttribute("data-match-countdown");
      return;
    }
    if (!timeLeft) return;
    countdown.hidden = timeLeft.closed;
    if (timeLeft.closed) return;
    countdown.textContent = countdown.dataset.countdownStyle === "compact" ? formatPickCountdown(timeLeft.label) : timeLeft.label;
    countdown.classList.remove("closed");
  });
  if (!app.querySelector("[data-match-clock], [data-match-countdown]")) stopMatchClockTimer();
}

function renderPointBreakdown(breakdown) {
  if (!Array.isArray(breakdown) || !breakdown.length) return "";
  return `<small class="round-result-breakdown">${breakdown.map((item) =>
    `${escapeText(item.label)} +${item.points}`
  ).join(" · ")}</small>`;
}

function stopMatchClockTimer() {
  if (matchClockTimer !== null) window.clearInterval(matchClockTimer);
  matchClockTimer = null;
}

function startMatchClockTimer(syncLiveScores = true) {
  stopMatchClockTimer();
  updateMatchClocks();
  if (app.querySelector("[data-match-clock], [data-match-countdown]")) {
    matchClockTimer = window.setInterval(updateMatchClocks, 1_000);
  }
  if (syncLiveScores) startLiveScoreSync();
}

function renderRoundWinnerCard(winner, matches) {
  const standoutMatches = matches.flatMap((match) => {
    const pick = match.winnerPicks.find((item) => item.userId === winner.id);
    return pick && !match.cancelled ? [{ match, pick }] : [];
  }).sort((a, b) => b.pick.points - a.pick.points || Number(b.pick.exact) - Number(a.pick.exact))
    .filter((item) => item.pick.points > 0);
  const topMatches = standoutMatches.slice(0, 2);

  return `<div class="round-winner"><strong>${winner.id === state.user.id ? "Você — campeão" : escapeText(winner.name)}</strong>
    <span>${winner.points} pontos na rodada · ${winner.exact} placar(es) exato(s)</span>
    ${topMatches.length ? `<div class="round-winner-highlights"><span>Onde mais pontuou</span>${topMatches.map(({ match, pick }) => `
      <p><strong>${escapeText(match.home)} ${match.homeResult} × ${match.awayResult} ${escapeText(match.away)}</strong>
        <small>Palpite ${pick.pick ? `${pick.pick[0]} × ${pick.pick[1]}` : "não enviado"} · +${pick.points} ponto(s)${pick.boosted ? " · bônus 2×" : ""}${pick.exact ? " · placar exato" : ""}</small>${renderPointBreakdown(pick.breakdown)}</p>`).join("")}
      ${standoutMatches.length > topMatches.length ? `<small>e mais ${standoutMatches.length - topMatches.length} jogo(s) com pontuação</small>` : ""}</div>`
      : `<span class="round-winner-no-highlight">Não pontuou individualmente em nenhum jogo válido.</span>`}
    <b>${winner.paidAt ? "Creditado" : "Recebe"} ${formatCurrency(winner.payoutCents)}</b></div>`;
}

function renderFinishedRoundAnnouncement() {
  const finishedRound = state.data.finishedRound;
  if (!finishedRound) return "";
  const isCompetition = Boolean(finishedRound.competitionId);
  const champions = finishedRound.winners;
  const championNames = champions.map((winner) => winner.name).join(", ");
  const heading = finishedRound.isWinner
    ? isCompetition
      ? "🏆 Você foi premiado no campeonato!"
      : "🏆 Você está entre os premiados da rodada!"
    : champions.length
      ? isCompetition
        ? `Campeonato encerrado · premiados: ${championNames}`
        : `Rodada encerrada · premiados: ${championNames}`
      : isCompetition ? "Campeonato encerrado" : "Rodada encerrada";
  const summary = finishedRound.isWinner
    ? `Parabéns! Você ficou na posição ${finishedRound.userRank}, marcou ${finishedRound.userPoints} pontos e ${finishedRound.settlement ? "recebeu na carteira" : "receberá"} ${formatCurrency(finishedRound.userPayoutCents)}.`
    : champions.length
      ? `Você marcou ${finishedRound.userPoints} pontos e terminou na posição ${finishedRound.userRank || "não classificado"}. ${championNames} ${finishedRound.settlement ? (champions.length === 1 ? "recebeu" : "receberam") : (champions.length === 1 ? "recebe" : "recebem")} a premiação conforme a classificação final.`
      : isCompetition ? "Não houve participantes elegíveis na classificação final." : "Nenhum participante enviou palpites nesta rodada.";

  return `<section class="round-result-announcement" role="status" aria-live="polite">
    <div class="round-result-heading"><div><p class="eyebrow">${escapeText(isCompetition ? `${finishedRound.competitionName} · ${finishedRound.competitionSeason}` : finishedRound.dateRange)}</p>
      <h2>${escapeText(heading)}</h2><p>${escapeText(isCompetition ? "Classificação geral da temporada" : finishedRound.name)} · ${summary}</p>
      <p class="round-user-position">Sua posição final: <strong>${finishedRound.userRank ? `#${finishedRound.userRank}` : "Não classificado"}</strong></p></div>
      <span class="round-result-pool">Prêmio total <strong>${formatCurrency(finishedRound.poolCents)}</strong></span>
    </div>
    ${finishedRound.settlement ? '<p class="round-eligibility eligible">Premiação distribuída automaticamente nas carteiras dos vencedores.</p>' : ""}
    ${finishedRound.isWinner && finishedRound.userVerificationCode && !finishedRound.settlement ? `<div class="winner-verification" role="note">
      <span>Código de confirmação do campeão</span>
      <strong>${escapeText(finishedRound.userVerificationCode)}</strong>
      <small>Informe este código ao administrador do torneio para confirmar sua vitória.</small>
    </div>` : ""}
    ${champions.length ? `<div class="round-winners">${champions.map((winner) => renderRoundWinnerCard(winner, finishedRound.matches)).join("")}</div>` : ""}
    <div class="round-result-matches">${finishedRound.matches.map((match) => {
      const exactClass = match.userExact && !match.cancelled ? " exact-hit" : "";
      const userPick = match.userPick
        ? `${match.userPick[0]} × ${match.userPick[1]}`
        : "Sem palpite";
      const reportScoreAvailable = !match.cancelled && match.homeResult != null && match.awayResult != null;
      const reportPoints = reportScoreAvailable && match.userPick && state.data.round?.eligible !== false
        ? renderFinalPickPoints(match.userPoints ?? 0, match.userBreakdown, match.userExact, match.userBoosted)
        : "";
      const reportExact = Boolean(reportPoints && match.userExact && Number(match.userPoints) > 0);
      const championPicks = match.winnerPicks
        .filter((winner) => !finishedRound.isWinner || winner.userId !== state.user.id)
        .map((winner) => {
          const pick = winner.pick ? `${winner.pick[0]} × ${winner.pick[1]}` : "Sem palpite";
          return `<div class="round-result-pick${winner.exact ? " exact-pick" : ""}">
            <span>${escapeText(winner.name)}</span><strong>${pick}</strong>
            <small>${match.cancelled ? "Jogo anulado · 0 pontos" : `${winner.points} pt${winner.boosted ? " · bônus 2×" : ""}${winner.exact ? " · Placar exato" : ""}`}</small>${renderPointBreakdown(winner.breakdown)}</div>`;
        }).join("");
      return `<article class="round-result-match${exactClass}${match.cancelled ? " match-cancelled status-cancelled" : " status-finished"} pick-game-card${reportExact ? " match-points-exact" : ""}">
        ${renderPickGameCompetition(match)}
        <div class="pick-game-body">
          <div class="match-meta">
            ${renderPickGameKickoff(match)}
            <div class="match-meta-top"><span class="match-status ${match.cancelled ? "cancelled" : "finished"}">${match.cancelled ? "Anulado" : "Finalizado"}</span></div>
          </div>
          <div class="match-row match-row-started">
            <div class="team"><span class="team-crest-slot">${teamCrest(match.home)}</span><span class="team-name">${escapeText(match.home)}</span></div>
            <div class="match-final-score pick-game-score"><strong>${match.cancelled || match.homeResult == null || match.awayResult == null ? "– × –" : `${match.homeResult} <i>×</i> ${match.awayResult}`}</strong></div>
            <div class="team"><span class="team-crest-slot">${teamCrest(match.away)}</span><span class="team-name">${escapeText(match.away)}</span></div>
          </div>
          <div class="match-pick-recap"><span>Seu palpite</span><strong>${userPick}</strong></div>
          ${reportPoints || `<p class="match-points"><span class="match-result-note">${match.cancelled
            ? "Jogo anulado · 0 pontos"
            : !match.userPick ? "Sem palpite · 0 pontos"
            : state.data.round?.eligible === false ? `Fora da disputa por falta de pagamento confirmado · ${match.userPoints ?? 0} pt`
            : `${match.userPoints} pt${match.userBoosted ? " · bônus 2×" : ""}${match.userExact ? " · Placar exato" : ""}`}</span>${renderPointBreakdown(match.userBreakdown)}</p>`}
          ${championPicks ? `<div class="round-result-picks">${championPicks}</div>` : ""}
        </div></article>`;
    }).join("")}</div>
  </section>`;
}

function renderPicks() {
  const round = state.data.round;
  const weeklyWalletInsufficient = getWeeklyWalletShortfall(round) > 0;
  const openMatches = round.matches.filter((match) =>
    round.status === "active" && !round.picksLocked && !match.started && !match.cancelled);
  const completed = openMatches.filter((match) => match.pick).length;
  const progress = openMatches.length ? Math.round(completed / openMatches.length * 100) : 0;
  const progressLabel = round.status === "finished"
    ? "Rodada encerrada"
    : round.picksLocked
      ? "Prazo de pagamento encerrado · palpites bloqueados"
    : openMatches.length
      ? `${completed} de ${openMatches.length} jogos com palpite salvo`
      : round.matches.length && round.matches.every((match) => match.cancelled)
        ? "Todos os jogos desta rodada foram anulados"
        : "Não há jogos abertos para palpites";
  return `<div>
    ${round.picksLocked ? `<p class="round-picks-locked" role="status">O prazo de pagamento terminou no início do primeiro jogo válido. Você pode acompanhar a rodada e a classificação, mas não pode palpitar nesta rodada.</p>` : ""}
    <div class="content-grid">
      <section class="panel pick-games-panel">
        <div class="panel-heading pick-panel-heading"><div><h2>Meus palpites</h2><span class="subtle">${weeklyWalletInsufficient ? "Confira os jogos desta rodada." : "Cada jogo é salvo automaticamente quando os dois placares forem preenchidos."}</span>
          <div class="pick-progress">
            <progress class="pick-progress-bar" data-pick-progress-bar max="100" value="${progress}" aria-label="Progresso dos palpites">${progress}%</progress>
            <div class="pick-progress-details"><small data-pick-progress-label>${progressLabel}</small><strong data-pick-progress-percent${openMatches.length ? "" : " hidden"}>${progress}%</strong></div>
          </div>
        </div></div>
      ${renderMatches()}</section>${renderRules()}</div>
    <section class="panel payout-profile">
      <div class="panel-heading"><div><h2>Dados para premiação</h2><span class="subtle">Opcional. Só a administração verá estes dados se você vencer uma rodada.</span></div></div>
      <form class="profile-form" id="profile-form">
        <label>Telefone<input name="phone" type="tel" autocomplete="tel" maxlength="30" value="${escapeText(state.data.user.phone || "")}" placeholder="(11) 99999-9999"></label>
        <label>Chave Pix<input name="pixKey" maxlength="140" value="${escapeText(state.data.user.pixKey || "")}" placeholder="CPF, e-mail, telefone ou chave aleatória"></label>
        <button class="save-button" type="submit">Salvar dados</button>
      </form>
    </section>
  </div>`;
}

function renderCompare() {
  const round = getSelectedRankingRound();
  if (!round) return "";
  const other = round.standings.find((member) => member.id === state.selectedMember);
  if (!other) return "";
  const ownStanding = round.standings.find((member) => member.id === state.user.id);
  return `<dialog class="compare-dialog" aria-labelledby="compare-dialog-title">
    <header class="compare-dialog-header">
      <button class="compare-dialog-close" type="button" data-close-compare aria-label="Fechar comparação">×</button>
      <p class="eyebrow">${escapeText(round.name)}</p>
      <h2 id="compare-dialog-title">Comparação de palpites</h2>
      <div class="compare-scoreboard">
        <div class="compare-player">
          ${teamCrest(state.user.team, "compare-crest")}
          <strong>${ownStanding?.points ?? 0}</strong>
          <span>Você</span><small>${escapeText(state.user.team)}</small>
        </div>
        <span class="compare-versus">VS</span>
        <div class="compare-player">
          ${teamCrest(other.team, "compare-crest")}
          <strong>${other.points}</strong>
          <span>${escapeText(other.name)}</span><small>${escapeText(other.team)}</small>
        </div>
      </div>
    </header>
    <div class="compare-dialog-body">
      ${round.matches.length ? round.matches.map((match) => {
        const otherPick = (match.otherPicks || []).find((item) => item.userId === other.id);
        const homeResult = match.homeResult;
        const awayResult = match.awayResult;
        const hasResult = !match.cancelled && homeResult !== null && awayResult !== null;
        const ownPick = match.pick;
        const ownText = ownPick ? `${ownPick[0]} × ${ownPick[1]}` : "Sem palpite";
        const otherText = otherPick ? `${otherPick.pick[0]} × ${otherPick.pick[1]}` : "Sem palpite";
        const boostedUserIds = new Set(match.boostedUserIds || []);
        const ownBoosted = match.pickBoosted || boostedUserIds.has(state.user.id);
        const otherBoosted = otherPick?.boosted || boostedUserIds.has(other.id);
        return `<article class="compare-game">
          <div class="compare-game-heading">
            <span class="compare-game-team"><span>${escapeText(match.home)}</span>${teamCrest(match.home, "compare-game-crest")}</span>
            ${match.cancelled ? `<strong class="compare-game-cancelled">Anulado</strong>` : hasResult ? `<strong>${homeResult} – ${awayResult}</strong>` : `<span class="compare-game-vs">×</span>`}
            <span class="compare-game-team">${teamCrest(match.away, "compare-game-crest")}<span>${escapeText(match.away)}</span></span>
          </div>
          <small class="compare-game-meta">${formatKickoff(match.startsAt)} · ${escapeText(match.tournament || "Torneio não informado")}</small>
          ${match.started || round.id !== state.data.round.id ? `<div class="compare-picks">
            <div class="compare-pick-row"><span>Você</span><strong>${ownText}${ownBoosted ? `<span class="compare-boost-badge" aria-label="Bônus de pontuação em dobro">★ 2×</span>` : ""}</strong><small>${match.cancelled ? "Jogo anulado · 0 pontos" : hasResult ? `${ownPick ? match.pickPoints ?? 0 : 0} ponto(s)` : "Aguardando resultado"}</small>${renderPointBreakdown(ownPick ? match.pickBreakdown : [])}</div>
            <div class="compare-pick-row"><span>${escapeText(other.name)}</span><strong>${otherText}${otherBoosted ? `<span class="compare-boost-badge" aria-label="Bônus de pontuação em dobro">★ 2×</span>` : ""}</strong><small>${match.cancelled ? "Jogo anulado · 0 pontos" : hasResult ? `${otherPick?.points ?? 0} ponto(s)` : "Aguardando resultado"}</small>${renderPointBreakdown(otherPick?.breakdown)}</div>
          </div>` : `<p class="compare-hidden-picks">${match.cancelled ? "Palpites revelados após o horário marcado" : "Palpites revelados após o início do jogo"}</p>`}
        </article>`;
      }).join("") : `<p class="empty-note">Ainda não há jogos nesta rodada.</p>`}
    </div>
  </dialog>`;
}

// Perfil do palpiteiro: as cores personalizam apenas a apresentação.
const PLAYER_PROFILE_CLUB_COLORS = {
  "Alemanha": ["#e8e8e8", "#171717"], "América/MG": ["#16834c", "#111a16"],
  "Arsenal": ["#c82032", "#f5f4f0"], "Atalanta": ["#175aab", "#10151f"],
  "Athletic Club": ["#cf2435", "#f5f5f5"], "Athletico/PR": ["#c82032", "#111219"],
  "Atlético Mineiro": ["#ededee", "#111319"], "Atlético/GO": ["#c92837", "#111319"],
  "Auxerre": ["#184da9", "#f4f4f4"], "Avaí": ["#1866ba", "#f2f5fa"],
  "Bahia": ["#1566b2", "#d92342"], "Barcelona": ["#a82047", "#244a9a"],
  "Botafogo": ["#eeeeef", "#111319"], "Botafogo/PB": ["#ededee", "#111319"],
  "Botafogo/SP": ["#c62435", "#12141a"], "Brasil": ["#e4c331", "#16854c"],
  "Brusque": ["#e0bb30", "#187447"], "Bétis": ["#16834d", "#f0f5ed"],
  "CRB": ["#d22438", "#f5f4f3"], "Cagliari": ["#ba293c", "#163455"],
  "Ceará": ["#e8eaf0", "#10151d"], "Chapecoense": ["#177b43", "#edf4ed"],
  "Chelsea": ["#1857b0", "#f2f5fa"], "Chéquia": ["#c82435", "#2152a4"],
  "Como": ["#1f6fbc", "#e8f1f9"], "Corinthians": ["#e7eaf0", "#111319"],
  "Coritiba": ["#16804a", "#f1f3ef"], "Criciúma": ["#e1b831", "#161616"],
  "Cruzeiro": ["#1461bf", "#f6f6f6"], "Crystal Palace": ["#1d55a6", "#c7253d"],
  "Cuiabá": ["#d9b92d", "#167449"], "Dinamarca": ["#c92b3e", "#f3f4f5"],
  "Escócia": ["#204879", "#f0f4f6"], "Eslovênia": ["#34964c", "#2157a8"],
  "Espanha": ["#c72735", "#e3b82b"], "Ferroviária/SP": ["#83314d", "#e8e5e2"],
  "Flamengo": ["#d71935", "#15151a"], "Fluminense": ["#7c193b", "#16805a"],
  "Fortaleza": ["#174a9b", "#d91d36"], "Goiás": ["#16794b", "#eaf3ed"],
  "Grécia": ["#2165b1", "#f2f5f5"], "Grêmio": ["#1283b3", "#151a24"],
  "Holanda": ["#e8812b", "#151722"], "Internacional": ["#d82032", "#f5f2f0"],
  "Juventude/RS": ["#16844a", "#f3f5f3"], "Juventus": ["#f0f1f3", "#171b22"],
  "Liverpool": ["#cf1835", "#f3e9e4"], "Londrina": ["#80c6e6", "#f4f6f8"],
  "Manchester City": ["#69c9ed", "#12305b"], "Manchester Utd": ["#df2635", "#e0bd4f"],
  "Marseille": ["#53b8d8", "#f1f4f6"], "Milan": ["#d62436", "#171b22"],
  "Mirassol": ["#e1c530", "#16864f"], "Monaco": ["#d9283b", "#f3f3f3"],
  "Náutico/PE": ["#d32637", "#f1f1f1"], "Noruega": ["#c72b3d", "#1c437a"],
  "Nottingham Forest": ["#d12b37", "#f2f3f2"], "Palmeiras": ["#087a45", "#e8fff2"],
  "Paysandu/PA": ["#6ac1e3", "#f0f6f9"], "Portugal": ["#c92336", "#177e4f"],
  "PSG": ["#17468e", "#eb3b52"], "RB Bragantino": ["#e32231", "#f0f2f5"],
  "Real Madrid": ["#e8e8f1", "#353c83"], "Santos": ["#f4f3ed", "#20242c"],
  "Sevilla": ["#cf2737", "#f5f4f4"], "Sport/PE": ["#d52538", "#151519"],
  "São Paulo/SP": ["#d22135", "#151519"], "Vasco da Gama": ["#f0f0f2", "#161a23"],
  "Vila Nova/GO": ["#ce2737", "#f5f2f1"], "Vitória/BA": ["#dc2537", "#151519"],
  // Nomes alternativos usados por alguns cadastros.
  "Vasco": ["#f0f0f2", "#161a23"], "São Paulo": ["#d22135", "#151519"],
  "Sport": ["#d52538", "#151519"], "Vitória": ["#dc2537", "#151519"],
  "Manchester United": ["#df2635", "#e0bd4f"], "Ceará Sporting Club": ["#e8eaf0", "#10151d"],
  "Newcastle": ["#e9ebed", "#111319"], "Hull City": ["#d9a542", "#181819"],
  "Tottenham": ["#eeeeee", "#192848"], "Bayern de Munique": ["#d2253d", "#2364a4"],
  "Borussia Dortmund": ["#e0c32d", "#181819"], "Inter de Milão": ["#2159aa", "#15151a"],
};
const PLAYER_PROFILE_PALETTE_BY_NAME = new Map(Object.entries(PLAYER_PROFILE_CLUB_COLORS)
  .map(([name, colors]) => [historySearchText(name), colors]));
const PLAYER_PROFILE_RECENT_LIMIT = 5;

function playerProfilePalette(team) {
  // Clubes adicionados pelo administrador sem paleta conhecida mantêm seu
  // escudo cadastrado e um fundo neutro; não atribuímos cores aleatórias.
  return PLAYER_PROFILE_PALETTE_BY_NAME.get(historySearchText(team)) || ["#a8b4c4", "#17242d"];
}

function playerProfileRoundTimestamp(round) {
  const times = (round.matches || []).map(match => Date.parse(match.startsAt)).filter(Number.isFinite);
  return times.length ? Math.max(...times) : null;
}

function playerProfileRoundOrder(a, b) {
  const yearA = Number(a.seasonYear) || (a.timestamp == null ? 0 : new Date(a.timestamp).getUTCFullYear());
  const yearB = Number(b.seasonYear) || (b.timestamp == null ? 0 : new Date(b.timestamp).getUTCFullYear());
  if (yearA && yearB && yearA !== yearB) return yearB - yearA;
  if (a.timestamp != null && b.timestamp != null && a.timestamp !== b.timestamp) return b.timestamp - a.timestamp;
  return Number(b.id) - Number(a.id);
}

function summarizePlayerProfile(participant, rounds) {
  const completedPicks = rounds.reduce((sum, round) => sum + round.completedPicks, 0);
  const outcomeHits = rounds.reduce((sum, round) => sum + round.outcomeHits, 0);
  const exactHits = rounds.reduce((sum, round) => sum + round.exactHits, 0);
  const points = rounds.reduce((sum, round) => sum + round.points, 0);
  const paidPrizes = rounds.filter((round) => round.payoutCents > 0);

  return {
    participant, rounds, points, completedPicks, exactHits, outcomeHits,
    wins: rounds.filter((round) => round.rank === 1).length,
    bestRank: rounds.reduce(
      (best, round) => round.rank > 0 && (best === null || round.rank < best) ? round.rank : best,
      null,
    ),
    outcomePercent: completedPicks ? Math.round(outcomeHits / completedPicks * 100) : 0,
    exactPercent: completedPicks ? Math.round(exactHits / completedPicks * 100) : 0,
    pointsPerPick: completedPicks ? (points / completedPicks).toFixed(1) : "0.0",
    paidPrizes,
    paidPrizeCents: paidPrizes.reduce((sum, round) => sum + round.payoutCents, 0),
  };
}

function getPlayerProfileStats(userId) {
  const currentRound = { ...state.data.round, standings: state.data.standings };
  const history = state.profileHistory || state.data.history || [];
  const byId = new Map(history.filter(round => round.id != null).map(round => [round.id, round]));
  // A cópia arquivada conserva os pagamentos efetivamente registrados.
  // Ao abrir uma rodada encerrada, não a duplicar ou perder a premiação.
  const currentHasArchive = currentRound.status === "finished" && byId.has(currentRound.id);
  if (currentRound.id != null && !currentHasArchive) {
    byId.set(currentRound.id, { ...byId.get(currentRound.id), ...currentRound });
  }
  const rounds = [...byId.values()];
  const participant = (currentRound.standings || []).find(member => member.id === userId) ||
    rounds.map(round => (round.standings || []).find(member => member.id === userId)).find(Boolean);
  const performances = rounds.flatMap((round) => {
    const standing = (round.standings || []).find((member) => member.id === userId);
    if (!standing) return [];
    let completedPicks = 0;
    let outcomeHits = 0;
    let exactHits = 0;
    for (const match of round.matches || []) {
      if (match.cancelled || match.homeResult == null || match.awayResult == null) continue;
      if (round.id === currentRound.id && !currentHasArchive && !match.started) continue;
      const otherPick = (match.otherPicks || []).find((item) => item.userId === userId);
      const prediction = userId === state.user.id ? match.pick : otherPick?.pick;
      if (!prediction) continue;
      completedPicks += 1;
      if (prediction[0] === match.homeResult && prediction[1] === match.awayResult) exactHits += 1;
      if (Math.sign(prediction[0] - prediction[1]) === Math.sign(match.homeResult - match.awayResult)) outcomeHits += 1;
    }
    return [{
      id: round.id,
      name: round.name,
      dateRange: round.dateRange,
      competitionId: round.competitionId,
      competitionName: round.competitionName,
      competitionSeason: round.competitionSeason,
      seasonYear: round.seasonYear,
      timestamp: playerProfileRoundTimestamp(round),
      rank: standing.rank,
      points: standing.points,
      exact: standing.exact,
      payoutCents: (round.payouts || []).find((payout) => payout.userId === userId)?.amountCents || 0,
      completedPicks, outcomeHits, exactHits,
      outcomePercent: completedPicks ? Math.round(outcomeHits / completedPicks * 100) : 0,
    }];
  }).sort(playerProfileRoundOrder);
  return summarizePlayerProfile(participant, performances);
}

function filterPlayerProfile(profile, scope) {
  return summarizePlayerProfile(profile.participant, profile.rounds.filter(round =>
    scope === "weekly" ? round.competitionId == null :
    scope === "competition" ? round.competitionId != null : true
  ));
}

function playerProfileRoundLabel(round) {
  const year = round.seasonYear || round.competitionSeason;
  const competition = round.competitionId != null ? round.competitionName || "Campeonato" : "";
  return [competition, round.name, round.dateRange, year].filter(Boolean).join(" · ");
}

function playerProfileVisibleRounds(profile, selectedRoundId) {
  return selectedRoundId === "" || selectedRoundId == null
    ? profile.rounds.slice(0, PLAYER_PROFILE_RECENT_LIMIT)
    : profile.rounds.filter(round => String(round.id) === String(selectedRoundId));
}

function renderPlayerProfileRing(percent, label, detail) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  return `<article class="player-profile-stat player-profile-stat-rate">
    <span>${label}</span><div class="player-profile-rate-content"><div class="player-profile-ring" data-profile-percent="${value}" role="img" aria-label="${value}%"><strong>${value}%</strong></div><small>${escapeText(detail)}</small></div>
  </article>`;
}

function renderPlayerProfileRoundList(profile, selectedRoundId = "") {
  const rounds = playerProfileVisibleRounds(profile, selectedRoundId);
  return rounds.length ? rounds.map((round) => `<article class="player-profile-round">
    <div class="player-profile-round-heading"><span><strong>${escapeText(round.name)}</strong><small>${escapeText(round.dateRange || "")}${round.competitionName ? ` · ${escapeText(round.competitionName)}` : ""}${round.seasonYear ? ` · ${escapeText(round.seasonYear)}` : ""}</small></span>
      <b>${round.points} pts · #${round.rank || "—"}</b></div>
    <progress class="player-profile-round-bar" max="100" value="${round.outcomePercent}" aria-label="Acerto de resultados em ${escapeText(round.name)}">${round.outcomePercent}%</progress>
    <small>${round.exact} placar(es) exato(s) · ${round.outcomePercent}% de acerto em resultados</small>
  </article>`).join("") : `<p class="empty-note">Ainda não há rodadas com classificação neste filtro.</p>`;
}

function renderPlayerProfileContent(profile, selectedRoundId = "") {
  const outcomeLabel = profile.completedPicks
    ? `${profile.outcomeHits} de ${profile.completedPicks} resultados`
    : "Aguardando placares oficiais";
  const exactLabel = profile.completedPicks
    ? `${profile.exactHits} placar(es) exato(s)`
    : "Sem jogos concluídos";
  return `
    <div class="player-profile-stats">
      <article class="player-profile-stat"><span>Pontos acumulados</span><strong>${profile.points}</strong></article>
      ${renderPlayerProfileRing(profile.outcomePercent, "Acerto de resultado", outcomeLabel)}
      ${renderPlayerProfileRing(profile.exactPercent, "Placar exato", exactLabel)}
      <article class="player-profile-stat"><span>Média por jogo</span><strong>${profile.pointsPerPick.replace(".", ",")}</strong><small>pontos por palpite com resultado</small></article>
    </div>
    <section class="player-profile-insights">
      <div><span>Melhor colocação</span><strong>${profile.bestRank ? `#${profile.bestRank}` : "—"}</strong></div>
      <div><span>Jogos pontuados</span><strong>${profile.completedPicks}</strong></div>
      <p>O aproveitamento considera apenas palpites elegíveis em partidas com resultado oficial. Palpites de jogos ainda não iniciados não entram nos índices.</p>
    </section>
    <section class="player-profile-prizes">
      <div class="player-profile-prizes-heading"><h3>Prêmios recebidos</h3><span>Total pago <strong>${formatCurrency(profile.paidPrizeCents)}</strong></span></div>
      ${profile.paidPrizes.length ? `<div class="player-profile-prize-list">${profile.paidPrizes.map((round) => `
        <div class="player-profile-prize"><span><strong>${escapeText(round.competitionName || round.name)}</strong><small>${escapeText(round.dateRange || "")}${round.seasonYear ? ` · ${escapeText(round.seasonYear)}` : ""}</small></span><b>${formatCurrency(round.payoutCents)}</b></div>
      `).join("")}</div>` : `<p class="empty-note">Nenhum prêmio pago registrado ainda.</p>`}
    </section>
    <section class="player-profile-rounds">
      <div class="player-profile-section-heading"><h3>Desempenho por rodada</h3>
        <button type="button" class="player-profile-filter-button" data-profile-filter-toggle aria-expanded="false" aria-controls="player-profile-round-filter" ${profile.rounds.length ? "" : "disabled"}>Filtrar rodada</button>
      </div>
      <div id="player-profile-round-filter" class="player-profile-round-filter" hidden>
        <label for="player-profile-round-select">Escolher rodada</label>
        <select id="player-profile-round-select" data-profile-round-select>
          <option value="">Últimas ${PLAYER_PROFILE_RECENT_LIMIT} participações</option>
          ${profile.rounds.map(round => `<option value="${escapeText(round.id)}"${String(round.id) === String(selectedRoundId) ? " selected" : ""}>${escapeText(playerProfileRoundLabel(round))}</option>`).join("")}
        </select>
      </div>
      <small class="player-profile-round-count" data-profile-round-count aria-live="polite">${selectedRoundId ? "Rodada selecionada" : `Últimas ${Math.min(PLAYER_PROFILE_RECENT_LIMIT, profile.rounds.length)} de ${profile.rounds.length} participações`}</small>
      <div class="player-profile-round-list" data-profile-round-list>${renderPlayerProfileRoundList(profile, selectedRoundId)}</div>
    </section>`;
}

function renderPlayerProfile() {
  if (state.playerProfileId === null) return "";
  const profile = getPlayerProfileStats(state.playerProfileId);
  if (!profile.participant) return "";
  const scope = state.playerProfileScope || "all";
  const scoped = filterPlayerProfile(profile, scope);
  const selected = scoped.rounds.some(round => String(round.id) === state.playerProfileRoundFilter) ? state.playerProfileRoundFilter : "";
  return `<dialog class="player-profile-dialog" aria-labelledby="player-profile-title">
    <div class="player-profile-close-row"><button class="compare-dialog-close" type="button" data-close-player-profile aria-label="Fechar perfil">×</button></div>
    <header class="player-profile-header">
      <div class="player-profile-watermark" aria-hidden="true">${teamCrest(profile.participant.team, "player-profile-watermark-crest", true)}</div>
      <div class="player-profile-identity">
        ${teamCrest(profile.participant.team, "player-profile-crest", true)}
        <p class="eyebrow">Perfil do palpiteiro</p>
        <h2 id="player-profile-title">${escapeText(profile.participant.name)}</h2>
        <span>${escapeText(profile.participant.team)}</span>
        <small>${profile.rounds.length} participação(ões) · ${profile.wins} liderança(s) de rodada</small>
      </div>
    </header>
    <div class="player-profile-body">
      <div class="player-profile-scopes" role="group" aria-label="Tipo de bolão">
        ${[["all","Geral"],["weekly","Semanal"],["competition","Temporada"]].map(([key,label]) => `<button type="button" data-profile-scope="${key}" aria-pressed="${scope === key}" class="${scope === key ? "active" : ""}">${label}</button>`).join("")}
      </div>
      <div class="player-profile-content" data-profile-content>${renderPlayerProfileContent(scoped, selected)}</div>
    </div>
  </dialog>`;
}

function stylePlayerProfileRings(dialog) {
  dialog.querySelectorAll("[data-profile-percent]").forEach(ring => {
    // CSSOM: não há atributo style interpolado, nem alteração da CSP.
    const value = Math.max(0, Math.min(100, Number(ring.dataset.profilePercent) || 0));
    ring.style.setProperty("--profile-percent", `${value}%`);
  });
}

function bindPlayerProfileControls(dialog) {
  const profile = getPlayerProfileStats(state.playerProfileId);
  if (!profile.participant) return;
  const [primary, secondary] = playerProfilePalette(profile.participant.team);
  dialog.style.setProperty("--profile-club-primary", primary);
  dialog.style.setProperty("--profile-club-secondary", secondary);
  stylePlayerProfileRings(dialog);
  dialog.addEventListener("click", event => {
    const scopeButton = event.target.closest("[data-profile-scope]");
    if (scopeButton) {
      state.playerProfileScope = scopeButton.dataset.profileScope;
      state.playerProfileRoundFilter = "";
      dialog.querySelectorAll("[data-profile-scope]").forEach(button => {
        const active = button === scopeButton;
        button.classList.toggle("active", active);
        button.setAttribute("aria-pressed", String(active));
      });
      dialog.querySelector("[data-profile-content]").innerHTML = renderPlayerProfileContent(filterPlayerProfile(profile, state.playerProfileScope));
      stylePlayerProfileRings(dialog);
      return;
    }
    const filterButton = event.target.closest("[data-profile-filter-toggle]");
    if (filterButton && !filterButton.disabled) {
      const filter = dialog.querySelector("#player-profile-round-filter");
      filter.hidden = !filter.hidden;
      filterButton.setAttribute("aria-expanded", String(!filter.hidden));
      if (!filter.hidden) filter.querySelector("select").focus();
    }
  });
  dialog.addEventListener("change", event => {
    if (!event.target.matches("[data-profile-round-select]")) return;
    const scoped = filterPlayerProfile(profile, state.playerProfileScope || "all");
    state.playerProfileRoundFilter = scoped.rounds.some(round => String(round.id) === event.target.value) ? event.target.value : "";
    dialog.querySelector("[data-profile-round-list]").innerHTML = renderPlayerProfileRoundList(scoped, state.playerProfileRoundFilter);
    dialog.querySelector("[data-profile-round-count]").textContent = state.playerProfileRoundFilter
      ? "Rodada selecionada"
      : `Últimas ${Math.min(PLAYER_PROFILE_RECENT_LIMIT, scoped.rounds.length)} de ${scoped.rounds.length} participações`;
    dialog.querySelector("#player-profile-round-filter").hidden = true;
    const filterButton = dialog.querySelector("[data-profile-filter-toggle]");
    filterButton.setAttribute("aria-expanded", "false");
    filterButton.focus();
  });
}

// A classificação tem seu próprio contexto: semanal (uma rodada por bolão)
// ou campeonato (uma temporada, várias rodadas). O histórico fornece os
// semanais antigos que já não estão disponíveis na API de palpites.
function rankingRoundKind(round) {
  return round?.competitionId ? "competition" : "weekly";
}

function getRankingRounds() {
  const byId = new Map();
  for (const round of state.data.history || []) {
    if (round.id != null) byId.set(round.id, round);
  }
  for (const round of state.data.availableRounds || []) {
    if (round.id != null) byId.set(round.id, { ...byId.get(round.id), ...round });
  }
  const current = state.data.round;
  if (current.id != null) {
    byId.set(current.id, { ...byId.get(current.id), ...current });
  }
  return [...byId.values()];
}

function currentUserSeason() {
  return extractCatalogYear(state.data?.currentSeason ?? state.loggedCatalog?.currentSeason)
    || String(Math.max(2027, new Date().getFullYear()));
}

function roundSeasonKey(round, current = currentUserSeason()) {
  let year = extractCatalogYear(round.seasonYear);
  if (!year && round.competitionId) year = extractCatalogYear(round.competitionSeason);
  if (!year && !round.competitionId) {
    year = extractCatalogYear(round.dateRange);
    // Compatibilidade se o navegador ainda recebeu uma resposta da versão
    // anterior. No servidor novo, seasonYear já considera todos os jogos.
    if (!year && round.seasonYear === undefined) {
      const times = (round.matches || []).map(match => Date.parse(match.startsAt)).filter(Number.isFinite);
      if (times.length) {
        year = new Intl.DateTimeFormat("pt-BR", { year: "numeric", timeZone: "America/Sao_Paulo" })
          .format(new Date(Math.min(...times)));
      }
    }
    year ||= extractCatalogYear(round.name);
  }
  return year || (round.status === "active" ? current : "unknown");
}

function roundSeasonView(rounds, chosen) {
  const current = currentUserSeason();
  const years = [...new Set([current, "2026", ...(state.data?.historySeasons || []), ...rounds.map(round => roundSeasonKey(round, current))])]
    .sort((a, b) => a === "unknown" ? 1 : b === "unknown" ? -1 : Number(b) - Number(a));
  const selected = years.includes(chosen) ? chosen : current;
  return { current, seasons: years, selected, items: rounds.filter(round => roundSeasonKey(round, current) === selected) };
}

function rankingSeasonView() {
  return roundSeasonView(getRankingRounds(), state.rankingSeason);
}

function getRankingWeeklyPools() {
  return rankingSeasonView().items.filter(round => !round.competitionId)
    .sort((a, b) => (a.status === "finished") - (b.status === "finished") || b.id - a.id);
}

function getRankingCompetitions() {
  const pools = new Map();
  for (const round of rankingSeasonView().items) {
    if (!round.competitionId) continue;
    const id = round.competitionId;
    if (!pools.has(id)) {
      const current = state.data.competition?.id === id ? state.data.competition : null;
      pools.set(id, {
        id,
        name: round.competitionName || current?.name || round.name,
        season: round.competitionSeason || current?.season || "",
        rounds: [],
      });
    }
    pools.get(id).rounds.push(round);
  }
  for (const pool of pools.values()) {
    pool.rounds.sort((a, b) => (a.competitionRoundNumber || 0) - (b.competitionRoundNumber || 0) || a.id - b.id);
    pool.finished = pool.rounds.every(round => round.status === "finished");
  }
  return [...pools.values()].sort((a, b) => a.finished - b.finished || b.id - a.id);
}

function getPreferredRankingRound(pool) {
  if (!pool?.rounds.length) return null;
  const preferred = preferredLoggedCompetitionRound(pool.id);
  return pool.rounds.find(round => round.id === preferred?.id)
    || pool.rounds.find(round => round.preferredInCompetition)
    || pool.rounds.find(round => round.status !== "finished")
    || pool.rounds.at(-1);
}

function getRankingKind() {
  return state.rankingKind || rankingRoundKind(state.data.round);
}

function getSelectedRankingRound() {
  const currentRound = { ...state.data.round, standings: state.data.standings };
  const round = state.selectedStandingRound === null
    ? currentRound
    : (state.data.history || []).find(item => item.id === state.selectedStandingRound);
  return round?.id != null && rankingRoundKind(round) === getRankingKind()
    && roundSeasonKey(round) === rankingSeasonView().selected ? round : null;
}

function clearRankingSelection() {
  state.selectedStandingRound = null;
  state.selectedMember = null;
  state.playerProfileId = null;
  state.compareOpen = false;
}

async function selectRankingRound(roundId) {
  const round = rankingSeasonView().items.find(item => item.id === roundId);
  if (!round) return false;
  if (roundId === state.data.round.id) {
    state.selectedPoolRoundId = state.data.round.id;
    clearRankingSelection();
    state.rankingKind = rankingRoundKind(round);
    renderApp();
    return true;
  }
  if ((state.data.availableRounds || []).some(item => item.id === roundId)) {
    return selectPoolRound(roundId, false, null, true);
  }
  // Não consulte /api/state para uma rodada semanal antiga: ela já está
  // completa no histórico, inclusive os palpites e a classificação.
  const historic = (state.data.history || []).find(item => item.id === roundId);
  if (!historic || (historic.competitionId && state.data.competition?.id !== historic.competitionId)) return false;
  state.selectedPoolRoundId = state.data.round.id;
  clearRankingSelection();
  state.rankingKind = rankingRoundKind(historic);
  state.selectedStandingRound = roundId;
  renderApp();
  return true;
}

function selectRankingCategory(kind) {
  if (!["weekly", "competition"].includes(kind) || kind === getRankingKind()) return;
  const current = state.data.round;
  const pool = kind === "competition"
    ? getRankingCompetitions().find(item => item.id === current.competitionId) || getRankingCompetitions()[0]
    : null;
  const target = kind === "competition"
    ? (pool && getPreferredRankingRound(pool))
    : getRankingWeeklyPools().find(round => round.id === current.id) || getRankingWeeklyPools()[0];
  if (target) return selectRankingRound(target.id);
  state.selectedPoolRoundId = current.id;
  clearRankingSelection();
  state.rankingKind = kind;
  renderApp();
}

// Escolhe uma disputa dentro do ano selecionado, sem misturar a classificação
// de outro ano. Ao entrar pelo menu global, sempre inicia na temporada atual.
function chooseRankingSeasonTarget(preferredKind) {
  const current = state.data.round;
  const weekly = getRankingWeeklyPools();
  const competitions = getRankingCompetitions();
  const kind = preferredKind === "competition"
    ? competitions.length || !weekly.length ? "competition" : "weekly"
    : weekly.length || !competitions.length ? "weekly" : "competition";
  state.rankingKind = kind;
  const pool = kind === "competition"
    ? competitions.find(item => item.id === current.competitionId) || competitions[0]
    : null;
  return kind === "competition"
    ? (pool && getPreferredRankingRound(pool))
    : weekly.find(round => round.id === current.id) || weekly[0];
}

async function selectRankingSeason(season) {
  const view = rankingSeasonView();
  if (!view.seasons.includes(season) || season === view.selected) return;
  const kind = getRankingKind();
  if (state.data.optimized && !await loadHistorySeason(season)) return;
  if (state.tab !== "ranking") return;
  state.rankingSeason = season === view.current ? null : season;
  // Invalida uma eventual consulta da temporada anterior, inclusive se esta
  // temporada estiver vazia, para evitar que uma resposta tardia mude a seleção.
  state.selectedPoolRoundId = state.data.round.id;
  clearRankingSelection();
  const target = chooseRankingSeasonTarget(kind);
  if (!target) { renderApp(); return; }
  if (!await selectRankingRound(target.id) && state.tab === "ranking") renderApp();
}

async function openRankingForCurrentPool(explicitPool = false) {
  const oldTab = state.tab;
  state.tab = "ranking";
  const current = state.data.round;
  state.rankingSeason = explicitPool && current.id != null ? roundSeasonKey(current) : null;
  if (state.data.optimized && !await loadHistorySeason(state.rankingSeason || currentUserSeason())) { if (state.tab === "ranking") state.tab = oldTab; return; }
  if (state.tab !== "ranking") return;
  state.rankingKind = null;
  clearRankingSelection();
  const target = chooseRankingSeasonTarget(rankingRoundKind(current));
  if (target && target.id !== current.id) {
    if (!await selectRankingRound(target.id) && state.tab === "ranking") renderApp();
    return;
  }
  if (target?.id === current.id) state.rankingKind = null;
  renderApp();
  app.querySelector('[data-pool-section="ranking"]')?.focus({ preventScroll: true });
}

function renderRankingFilters() {
  const kind = getRankingKind();
  const round = getSelectedRankingRound();
  const weekly = getRankingWeeklyPools();
  const competitions = getRankingCompetitions();
  const isWeekly = kind === "weekly";
  const options = isWeekly
    ? weekly.map(item => ({
        id: item.id,
        label: [item.name, item.dateRange, item.status === "finished" ? "Encerrado" : "Ativo"].filter(Boolean).join(" · "),
      }))
    : competitions.map(pool => ({
        id: pool.id,
        label: [pool.name, pool.season].filter(Boolean).join(" · "),
      }));
  const selectedId = isWeekly ? round?.id : round?.competitionId;
  return `<section class="panel ranking-filters" aria-label="Filtros da classificação">
    <h1>Classificação</h1>
    ${renderCatalogSeasonFilter(rankingSeasonView(), "ranking")}
    <div class="ranking-category" role="group" aria-label="Tipo de bolão">
      ${[["weekly", "Bolões semanais"], ["competition", "Campeonatos / Temporadas"]].map(([key, label]) => `<button type="button" data-ranking-kind="${key}" class="${kind === key ? "active" : ""}" aria-pressed="${kind === key}">${label}</button>`).join("")}
    </div>
    ${options.length ? `<label class="ranking-pool-picker"><span>${isWeekly ? "Selecionar bolão semanal" : "Selecionar campeonato"}</span>
      <select data-ranking-pool aria-label="${isWeekly ? "Selecionar bolão semanal" : "Selecionar campeonato"}">
        ${selectedId == null ? '<option value="" selected disabled>Selecione um bolão</option>' : ""}
        ${options.map(item => `<option value="${item.id}" ${item.id === selectedId ? "selected" : ""}>${escapeText(item.label)}</option>`).join("")}
      </select></label>` : ""}
  </section>`;
}

function renderRankingContent() {
  const round = getSelectedRankingRound();
  const empty = getRankingKind() === "weekly"
    ? "Nenhum bolão semanal disponível."
    : "Nenhum campeonato disponível para classificação. Consulte os bolões ativos e encerrados no catálogo.";
  return `${renderRankingFilters()}${round ? `
    ${round.id === state.data.round.id ? renderActivePoolNavigation() : ""}
    <div class="content-grid ranking-content"><div class="ranking-panels">${renderStandings()}</div><div>${renderRules(round.scoringVersion)}</div></div>
    ${renderCompare()}${renderPlayerProfile()}
  ` : `<section class="panel"><p class="empty-note">${empty}</p></section>`}`;
}

function renderStandingRecord(member, includeTeam = true) {
  return `<small class="standing-record">${includeTeam ? `<span class="standing-team-name">${escapeText(member.team)}</span><span class="standing-record-separator"> · </span>` : ""}<span class="standing-record-stat">${member.exact} exato(s)</span><span class="standing-record-separator"> · </span><span class="standing-record-stat">${member.outcomeCorrect || 0} resultado(s) correto(s)</span></small>`;
}

function renderStandingRank(rank, showAwards = true) {
  if (!showAwards || rank > 3) return `<span class="standing-rank">${rank}</span>`;
  const color = ["", "gold", "silver", "bronze"][rank];
  return `<span class="standing-rank standing-award standing-award-${color}" aria-label="${rank}º lugar">
    <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="m3 7 5 4 4-7 4 7 5-4-2 12H5L3 7Zm3 14h12"/></svg><b>${rank}</b>
  </span>`;
}

function renderStandingMovement(change) {
  if (typeof change !== "number" || change === 0) return "";
  const movedUp = change > 0;
  const places = Math.abs(change);
  const label = `${movedUp ? "Subiu" : "Desceu"} ${places} ${places === 1 ? "posição" : "posições"}`;
  return `<span class="standing-movement ${movedUp ? "up" : "down"}" title="${label}" aria-label="${label}">${movedUp ? "↑" : "↓"} ${places}</span>`;
}

function renderStandings() {
  const round = getSelectedRankingRound();
  if (!round) return "";
  const competition = round.competitionId && state.data.competition?.id === round.competitionId
    ? state.data.competition : null;
  const pool = competition && getRankingCompetitions().find(item => item.id === competition.id);
  const preferredRound = pool && getPreferredRankingRound(pool);
  const roundFilter = pool ? `<label class="standing-round-picker"><span>Visualizar rodada</span><select data-standing-round aria-label="Visualizar rodada deste campeonato">
    ${pool.rounds.map(item => `<option value="${item.id}" ${round.id === item.id ? "selected" : ""}>${item.id === preferredRound?.id ? (pool.finished ? "Última rodada · " : "Rodada atual · ") : ""}${escapeText(item.competitionRoundNumber ? `Rodada ${item.competitionRoundNumber} · ${item.dateRange || item.name}` : item.name)}${item.status === "finished" ? " · Encerrada" : ""}</option>`).join("")}
  </select></label>` : "";
  const renderEntries = (standings, {
    showAwards = true,
    payoutLabel = "",
  } = {}) => standings.length ? standings.map((member) => {
    const podium = member.rank <= 3
      ? ` standing-podium-${["", "gold", "silver", "bronze"][member.rank]}`
      : "";
    const userClass = member.id === state.user.id
      ? "current-user"
      : member.points === standings[0].points ? "round-leader" : "";
    return `<div class="standing-row${podium}">
      ${renderStandingRank(member.rank, showAwards)}${teamCrest(member.team, "standing-crest")}
      <div class="standing-copy"><button class="standing-profile-link" type="button" data-player-profile="${member.id}" aria-label="Ver perfil de ${escapeText(member.name)}">
        <strong class="${userClass}">${escapeText(member.name)}${member.id === state.user.id ? " (você)" : ""}</strong></button>
        <div class="standing-details">${renderStandingRecord(member)}${renderStandingMovement(member.positionChange)}
        ${payoutLabel && member.payoutCents > 0 ? `<span class="standing-prize">${payoutLabel}: <strong>${formatCurrency(member.payoutCents)}</strong></span>` : ""}</div></div>
      <span class="standing-points">${member.points}<small>pts</small></span>
      <button class="compare-button${member.id === state.selectedMember ? " selected" : ""}" data-compare="${member.id}" aria-label="Comparar palpites de ${escapeText(member.name)}" title="Comparar palpites" aria-pressed="${member.id === state.selectedMember}" ${member.id === state.user.id ? "disabled" : ""}>
        <svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/></svg><span class="standing-mobile-compare-label" aria-hidden="true">Comparar</span>
      </button>
    </div>`;
  }).join("") : `<p class="empty-note">Ainda não há participantes elegíveis nesta classificação.</p>`;
  const isTournamentRound = Boolean(round.competitionId);
  const payoutLabel = isTournamentRound
    ? ""
    : round.status === "finished" ? "Prêmio" : "Previsto";
  const roundPanel = `<section class="panel">
    <div class="panel-heading standings-heading"><div><h2>Classificação · ${escapeText(round.name)}</h2><span class="subtle">Somente os pontos desta rodada · prêmio total: ${formatCurrency(round.prizePoolCents || 0)}</span></div>
      ${roundFilter}
    </div>
    <div class="standings-rules"><strong>Desempate e movimento na classificação</strong><span>A ordem é: pontos, placares exatos e resultados corretos (vitória, empate ou derrota). Se os três critérios empatarem, a posição e o prêmio são divididos. As setas mostram a mudança após o resultado mais recente.</span></div>
    <div class="standings-list">${renderEntries(round.standings, {
      showAwards: !isTournamentRound || round.status === "finished",
      payoutLabel,
    })}</div></section>`;
  if (!competition) return roundPanel;
  const generalLabel = competition.status === "finished" ? "Prêmio" : "Prêmio final previsto";
  const generalPanel = `<section class="panel competition-standings">
    <div class="panel-heading"><div><h2>Classificação geral · ${escapeText(competition.name)} ${escapeText(competition.season)}</h2>
      <span class="subtle">${competition.rounds.length} de ${competition.roundCount} rodadas · taxa única ${formatCurrency(competition.entryFeeCents)} · premiação líquida ${formatCurrency(competition.prizePoolCents)}</span></div></div>
    <div class="standings-rules"><strong>Acumulado da temporada</strong><span>A classificação geral soma os pontos das rodadas. A inscrição é paga uma única vez; após o desconto da comissão administrativa, o prêmio líquido é distribuído ao fim do campeonato conforme os percentuais por posição. O destaque visual indica as três primeiras posições atuais; a premiação só é definida após o encerramento da temporada.</span></div>
    <div class="standings-list">${renderEntries(competition.standings, {
      showAwards: false,
      payoutLabel: generalLabel,
    })}</div></section>`;
  return `${generalPanel}${roundPanel}`;
}

// Contagem de pendências atuais, não de mensagens "não lidas".
function getParticipantNotices() {
  const data = state.data || {};
  const summary = data.noticeSummary || {};
  const rounds = Array.isArray(summary.rounds) ? summary.rounds : [];
  const entries = (data.availableCompetitions || []).filter(competition =>
    competition.status === "requested" && competition.entryOpen);
  const deposits = Number(summary.pendingDepositCount || 0);
  const reserved = Number(data.walletReservedCents || 0);
  const activity = Array.isArray(data.walletActivity) ? data.walletActivity : [];
  const count = rounds.length + entries.length + deposits + (reserved > 0 ? 1 : 0);
  return { rounds, entries, deposits, reserved, activity, count, available: Boolean(data.noticeSummary) };
}

function renderNoticeBadge(count) {
  return count > 0
    ? `<span class="notice-badge" aria-hidden="true">${count > 99 ? "99+" : count}</span>`
    : "";
}

function formatNoticeDate(value) {
  if (!value) return "";
  // Os registros legados do SQLite não têm sufixo de fuso, mas são UTC.
  const normalized = String(value).trim().replace(" ", "T").replace(/(T.*[+-]\d{2})$/, "$1:00");
  const date = new Date(/^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/.test(normalized) ? normalized + "Z" : normalized);
  return Number.isNaN(date.getTime()) ? "" : date.toLocaleString("pt-BR", {
    day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo",
  });
}

function renderParticipantNotices() {
  const notices = getParticipantNotices();
  const roundCards = notices.rounds.map(round => {
    const title = [round.competitionName, round.competitionSeason, round.name].filter(Boolean).join(" · ");
    const next = formatNoticeDate(round.nextAt);
    const nextMatch = round.nextMatch;
    const missing = Number(round.missingPickCount || 0);
    return `<article class="notice-card notice-round">
      <div class="notice-card-copy">
        <h3>${escapeText(title)}</h3>
        <div class="notice-tags">
          ${missing > 0 ? `<span>${missing} ${missing === 1 ? "palpite pendente" : "palpites pendentes"}</span>` : ""}
          ${round.boostPending ? "<span>Bônus 2× não escolhido</span>" : ""}
          ${round.paymentPending ? "<span>Inscrição não confirmada</span>" : ""}
        </div>
        ${round.paymentPending && next ? `<p>Prazo da inscrição: ${escapeText(next)}</p>`
          : nextMatch ? `<p>Próximo jogo sem palpite: <strong>${escapeText(nextMatch.home)} × ${escapeText(nextMatch.away)}</strong>${next ? ` · ${escapeText(next)}` : ""}</p>`
          : next ? `<p>Próximo jogo: ${escapeText(next)}</p>` : ""}
      </div>
      <button type="button" class="member-action notice-action" data-open-pool-round="${Number(round.roundId)}">${round.paymentPending ? "Ver rodada" : "Ver palpites"}</button>
    </article>`;
  }).join("");
  const entryCards = notices.entries.map(competition => `<article class="notice-card">
    <div class="notice-card-copy"><h3>${escapeText(competition.name)} · ${escapeText(competition.season)}</h3><div class="notice-tags"><span>Inscrição em análise</span></div><p>Aguarde a confirmação da administração.</p></div>
    <button type="button" class="member-action notice-action" data-tab="boloes">Ver bolões</button>
  </article>`).join("");
  const financeCards = `${notices.deposits > 0 ? `<article class="notice-card"><div class="notice-card-copy"><h3>${notices.deposits} ${notices.deposits === 1 ? "depósito Pix em análise" : "depósitos Pix em análise"}</h3><p>Aguardando a conferência da administração.</p></div><button type="button" class="member-action notice-action" data-tab="wallet">Ver carteira</button></article>` : ""}
  ${notices.reserved > 0 ? `<article class="notice-card"><div class="notice-card-copy"><h3>Saque Pix em andamento</h3><p>${formatCurrency(notices.reserved)} reservados até a conclusão do pedido.</p></div><button type="button" class="member-action notice-action" data-tab="wallet">Ver carteira</button></article>` : ""}`;
  const history = notices.activity.map(item => {
    const date = formatNoticeDate(item.createdAt);
    return `<li class="notice-history-row"><span class="notice-history-dot" aria-hidden="true"></span><div><strong>${escapeText(item.message)}</strong>${date ? `<small>${escapeText(date)}</small>` : ""}</div></li>`;
  }).join("");
  return `<section class="account-notices" aria-label="Central de avisos">
    <div class="account-section-title"><div><h2>Central de avisos</h2><p class="subtle notice-intro">Palpites dos próximos 7 dias, inscrições e movimentações da sua carteira.</p></div><button class="member-action" type="button" data-notices-refresh>Atualizar</button></div>
    ${supportUnread() ? renderSupportShortcut() : ""}
    <section class="panel notice-section"><div class="panel-heading"><h2>Palpites e inscrições</h2></div>
      <div class="notice-list">${roundCards || (notices.available ? '<p class="empty-note">Nenhuma pendência de palpites nos próximos 7 dias.</p>' : '<p class="empty-note">Aguardando atualização dos avisos.</p>')}${entryCards}</div>
    </section>
    <section class="panel notice-section"><div class="panel-heading"><h2>Solicitações financeiras</h2></div>
      <div class="notice-list">${financeCards.trim() || '<p class="empty-note">Nenhuma solicitação financeira pendente.</p>'}</div>
    </section>
    <section class="panel notice-section"><div class="panel-heading"><h2>Últimas atualizações da carteira</h2><button class="member-action" type="button" data-tab="wallet">Abrir carteira</button></div>
      ${history ? `<ul class="notice-history">${history}</ul>` : '<p class="empty-note">Nenhuma atualização financeira recente.</p>'}
    </section>
  </section>`;
}

const AGENDA_FILTERS = [["all", "Todos"], ["saved", "Com palpite"], ["missing", "Sem palpite"]];

function agendaDateTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return {
    timestamp: date.getTime(),
    day: date.toLocaleDateString("pt-BR", {
      weekday: "long", day: "2-digit", month: "long", timeZone: "America/Sao_Paulo",
    }),
    time: date.toLocaleTimeString("pt-BR", {
      hour: "2-digit", minute: "2-digit", timeZone: "America/Sao_Paulo",
    }),
  };
}

function renderAgendaMatch(match, time) {
  const roundTitle = [match.competitionName, match.competitionSeason, match.roundName]
    .filter(Boolean).join(" · ");
  const hasPick = Array.isArray(match.pick) && match.pick.length === 2;
  const status = match.paymentPending ? "Inscrição pendente" : hasPick ? "Palpite salvo" : "Sem palpite";
  const action = match.paymentPending ? "Ver rodada" : hasPick ? "Ver jogo" : "Ver palpites";
  return `<article class="agenda-match" data-agenda-game="${Number(match.matchId)}">
    <header class="agenda-match-heading">
      <div><strong>${escapeText(roundTitle)}</strong>${match.tournament && match.tournament !== match.competitionName ? `<small>${escapeText(match.tournament)}</small>` : ""}</div>
      <time datetime="${escapeText(match.startsAt)}">${escapeText(time)}</time>
    </header>
    <div class="agenda-match-body">
      <div class="agenda-teams">
        <div class="agenda-team">${teamCrest(match.home, "agenda-crest")}<strong>${escapeText(match.home)}</strong></div>
        <div class="agenda-team">${teamCrest(match.away, "agenda-crest")}<strong>${escapeText(match.away)}</strong></div>
      </div>
      <div class="agenda-pick">
        ${hasPick ? `<small>Seu palpite</small><strong>${escapeText(match.pick[0])} × ${escapeText(match.pick[1])}</strong>` : ""}
        ${match.boosted ? '<span class="agenda-boost">Bônus 2×</span>' : ""}
      </div>
    </div>
    <div class="agenda-match-actions">
      <span class="agenda-status${!match.paymentPending && hasPick ? " saved" : " pending"}">${status}</span>
      <button type="button" class="member-action" data-open-pool-round="${Number(match.roundId)}" data-agenda-match="${Number(match.matchId)}" aria-label="${escapeText(action + ": " + match.home + " × " + match.away)}">${action}</button>
    </div>
  </article>`;
}

function renderParticipantAgenda() {
  const agenda = state.data?.noticeSummary?.agenda;
  const all = (Array.isArray(agenda) ? agenda : []).map(match => ({match, date: agendaDateTime(match.startsAt)}))
    .filter(item => item.date).sort((a, b) => a.date.timestamp - b.date.timestamp || Number(a.match.roundId) - Number(b.match.roundId) || Number(a.match.matchId) - Number(b.match.matchId));
  const saved = all.filter(item => Array.isArray(item.match.pick) && item.match.pick.length === 2);
  const missing = all.filter(item => !Array.isArray(item.match.pick) || item.match.pick.length !== 2);
  const filter = AGENDA_FILTERS.some(([key]) => key === state.agendaFilter) ? state.agendaFilter : "all";
  const lists = { all, saved, missing };
  const groups = new Map();
  for (const item of lists[filter]) {
    if (!groups.has(item.date.day)) groups.set(item.date.day, []);
    groups.get(item.date.day).push(item);
  }
  return `<section class="account-agenda" aria-label="Agenda dos meus jogos">
    <div class="account-section-title"><div><h2>Minha agenda</h2><p class="subtle notice-intro">Próximos 7 dias · horário de Brasília</p></div><button type="button" class="member-action" data-agenda-refresh>Atualizar</button></div>
    <div class="agenda-filters logged-pool-filters" role="group" aria-label="Filtrar jogos da agenda">${AGENDA_FILTERS.map(([key, label]) =>
      `<button type="button" data-agenda-filter="${key}" class="${filter === key ? "active" : ""}" aria-pressed="${filter === key}">${label}<span>${lists[key].length}</span></button>`).join("")}</div>
    ${groups.size ? [...groups].map(([day, items]) =>
      `<section class="agenda-day"><div class="agenda-day-heading"><h3>${escapeText(day)}</h3><span>${items.length} ${items.length === 1 ? "jogo" : "jogos"}</span></div><div class="agenda-grid">${items.map(({match, date}) => renderAgendaMatch(match, date.time)).join("")}</div></section>`).join("")
      : `<div class="panel agenda-empty"><p>${!Array.isArray(agenda) ? "Aguardando atualização da agenda." : all.length ? "Nenhum jogo corresponde a este filtro." : "Nenhum jogo dos seus bolões está previsto para os próximos 7 dias."}</p>
        ${!all.length && Array.isArray(agenda) ? '<button class="member-action" type="button" data-tab="boloes">Ver bolões</button>' : ""}</div>`}
  </section>`;
}

const SUPPORT_TOPICS = ["Cadastro e acesso", "Inscrições e bolões", "Palpites e classificação", "Depósitos e saques", "Problema técnico", "Outros"];
let supportSession = null;
let supportTimer = null;

function supportContext() {
  if (!state.user) return null;
  if (!supportSession || supportSession.owner !== state.user.id || supportSession.role !== state.user.role) {
    supportSession = {
      owner: state.user.id, role: state.user.role, unread: Number(state.user.role==="admin" && state.adminData?.adminNotifications ? state.adminData.adminNotifications.support?.length || 0 : state.data?.supportUnreadCount || 0),
      latestUnreadId: Number(state.data?.supportLatestUnreadId || 0), adminNotifications:state.user.role==="admin" ? state.adminData?.adminNotifications || null : null,
      conversation:null, lifecycleBusy:false, inboxFilter:"open",
      selected: null, participant: null, messages: [], lastFetchedId: 0, older: false, loaded: false, threadError: "",
      inbox: [], inboxLoaded: false, inboxError: "", query: "", page: 1, moreInbox: false,
      inboxSerial: 0, threadSerial: 0, inboxBusy: false, threadBusy: false,
      drafts: new Map(), topic: SUPPORT_TOPICS[0], mobileChat: false, lastInboxAt: 0, lastStatusAt: Date.now(),
      sending: false, statusBusy: false, readBusy: false, availability: null, agentAliases: null, receiptCursor: 0,
    };
  }
  return supportSession;
}

function resetSupport() {
  if (supportTimer !== null) window.clearInterval?.(supportTimer);
  supportTimer = null;
  supportSession = null;
}

function supportUnread() {
  return Number(supportContext()?.unread || 0);
}

function supportBadge(scope = "support", count = supportUnread()) {
  const total = count + (["combined","notices"].includes(scope) ? getParticipantNotices().count : 0);
  return `<span class="notice-badge support-unread-badge" data-support-badge="${scope}" aria-hidden="true"${total ? "" : " hidden"}>${total > 99 ? "99+" : total}</span>`;
}

function updateSupportUnread(count, notify = false, latestId = undefined) {
  const ctx = supportContext();
  if (!ctx || !Number.isFinite(Number(count))) return;
  const previous = ctx.unread;
  const hasId = latestId !== undefined && Number.isFinite(Number(latestId));
  const isNew = hasId ? Number(latestId) > ctx.latestUnreadId : Number(count) > previous;
  if (hasId) ctx.latestUnreadId = Math.max(ctx.latestUnreadId,Number(latestId));
  ctx.unread = Math.max(0, Number(count));
  if (state.data) state.data.supportUnreadCount = ctx.unread;
  for (const badge of app.querySelectorAll("[data-support-badge]")) {
    const total = ctx.unread + (["combined","notices"].includes(badge.dataset.supportBadge) ? getParticipantNotices().count : 0);
    badge.hidden = total === 0;
    badge.textContent = total > 99 ? "99+" : String(total);
    const button = badge.closest("button");
    if (button) {
      const label = badge.dataset.supportBadge === "combined" ? "Minha conta" : badge.dataset.supportBadge === "notices" ? "Avisos" : "Suporte";
      button.setAttribute("aria-label", total ? `${label} · ${total} ${total === 1 ? "aviso pendente" : "avisos pendentes"}` : label);
    }
  }
  updateGlobalNoticeDOM();
  if (notify && state.tab !== "support" && ctx.unread > 0 && isNew && ctx.role !== "admin") {
    toast("O atendimento FUTSCORES respondeu sua mensagem.", false, {label:"Ver conversa",run:()=>openSupportFromNotice()});
  } else if (notify && state.tab !== "support" && ctx.role === "admin" && !ctx.adminNotifications && ctx.unread > previous) {
    toast("Você recebeu uma nova mensagem no suporte.",false,{label:"Abrir suporte",run:()=>openSupportFromNotice()});
  }
}

// Global, session-scoped notices; no financial details or private chat text in this snapshot.
const ADMIN_NOTICE_TYPES = [
  ["deposits","Depósitos Pix","Novo depósito Pix aguardando aprovação.","wallet","deposits"],
  ["withdrawals","Pedidos de saque","Novo pedido de saque.","wallet","withdrawals"],
  ["weekly","Inscrições semanais","Novo participante aguardando confirmação no bolão semanal.","rounds","participants"],
  ["seasons","Inscrições de temporada","Novo pedido de inscrição em campeonato.","competitions",""],
  ["support","Mensagens de suporte","Nova mensagem no suporte.","support",""],
];
const noticeBellIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 8-3 9h18c0-1-3-2-3-9m-8 12a2 2 0 0 0 4 0"/></svg>';

function adminNoticeCount(key) {
  const snapshot = supportContext()?.adminNotifications;
  if (key === "support") return supportUnread();
  return snapshot ? (snapshot[key] || []).length : 0;
}
function globalNoticeCount() {
  return state.user?.role === "admin" ? ADMIN_NOTICE_TYPES.reduce((total,[key])=>total+adminNoticeCount(key),0) : supportUnread();
}
function noticeCountLabel(count) { return count > 99 ? "99+" : String(count); }
function renderPushShortcut() {
  return `<button class="account-notices-shortcut" type="button" data-push-settings aria-haspopup="dialog"><span class="notice-shortcut-icon" aria-hidden="true">${noticeBellIcon}</span><span><strong>Notificações push</strong><small>Gerencie os avisos no seu dispositivo</small></span><span class="notice-shortcut-arrow" aria-hidden="true">›</span></button>`;
}
function renderGlobalNoticeBell() {
  const count = globalNoticeCount();
  const badge = `<span class="global-notice-badge" data-global-notice-badge${count ? "" : " hidden"}>${noticeCountLabel(count)}</span>`;
  if (state.user?.role !== "admin") return `<button class="global-notice-bell" type="button" data-global-support aria-label="Mensagens do suporte${count ? " · "+count+" não lidas" : ""}" title="Mensagens do suporte">${noticeBellIcon}${badge}</button>`;
  return `<details class="global-notice-center"><summary class="global-notice-bell" aria-label="Notificações da administração${count ? " · "+count+" pendências" : ""}" title="Notificações">${noticeBellIcon}${badge}</summary><section class="global-notice-panel"><h2>Notificações</h2><p>Pendências de todas as temporadas</p>${ADMIN_NOTICE_TYPES.map(([key,label])=>`<button type="button" data-admin-notice-target="${key}" class="global-notice-row"><span>${label}</span><strong data-admin-notice-count="${key}">${adminNoticeCount(key)}</strong><span aria-hidden="true">›</span></button>`).join("")}<button type="button" class="member-action global-notice-refresh" data-global-notice-refresh>Atualizar avisos</button><button class="member-action push-settings-link" type="button" data-push-settings aria-haspopup="dialog">Notificações push</button></section></details>`;
}
function updateGlobalNoticeDOM() {
  if (!state.user) return;
  const count = globalNoticeCount();
  for (const badge of app.querySelectorAll("[data-global-notice-badge]")) {
    badge.hidden = !count; badge.textContent = noticeCountLabel(count);
    badge.closest?.("button,summary")?.setAttribute("aria-label",state.user.role==="admin" ? `Notificações administrativas · ${count} pendências` : `Mensagens do suporte · ${count} não lidas`);
  }
  if (state.user.role === "admin") for (const el of app.querySelectorAll("[data-admin-notice-count]")) {
    const value = adminNoticeCount(el.dataset.adminNoticeCount);
    el.textContent = String(value);
    el.closest?.(".admin-pending-card")?.classList.toggle("has-pending",value>0);
  }
}
function updateAdminNotifications(ctx, snapshot, notify = true) {
  if (ctx !== supportSession || ctx.role !== "admin" || !snapshot || typeof snapshot !== "object") return;
  const previous = ctx.adminNotifications;
  const current = {};
  const newly = [];
  for (const [key,label,message] of ADMIN_NOTICE_TYPES) {
    current[key] = Array.isArray(snapshot[key]) ? [...new Set(snapshot[key].map(String))] : [];
    // First snapshot is a baseline; outstanding work remains visible in the bell.
    if (previous && notify) {
      const seen = new Set(previous[key] || []);
      if (current[key].some(id=>!seen.has(id))) newly.push({key,label,message});
    }
  }
  ctx.adminNotifications = current;
  updateGlobalNoticeDOM();
  if (newly.length === 1) {
    const entry = newly[0];
    toast(entry.message,false,{label:"Consultar",run:()=>openAdminNotice(entry.key)});
  } else if (newly.length > 1) {
    toast("Novas pendências: "+newly.map(entry=>entry.label).join(" · "),false,{label:"Ver avisos",run:()=>app.querySelector(".global-notice-center")?.setAttribute("open","")});
  }
}
async function openSupportFromNotice() {
  if (!state.user) return;
  if (state.tab === "picks" && hasUnsubmittedPicks()) {
    toast("Conclua o salvamento dos palpites antes de abrir o suporte."); return;
  }
  state.loggedDetail = false; state.publicDetail = null;
  if (state.user.role === "admin") {
    const ctx = supportContext();
    ctx.inboxFilter="open"; ctx.query=""; ctx.page=1;
    ctx.selected=null;ctx.participant=null;ctx.mobileChat=false;ctx.messages=[];ctx.loaded=false;ctx.older=false;
    ctx.lastFetchedId=0;ctx.receiptCursor=0;ctx.conversation=null;ctx.lifecycleBusy=false;ctx.threadSerial++;ctx.threadBusy=false;
  }
  await selectTab("support");
}
async function openAdminNotice(key) {
  const type = ADMIN_NOTICE_TYPES.find(row=>row[0]===key);
  if (!type || state.user?.role !== "admin") return;
  if (key === "support") return openSupportFromNotice();
  const [, , , section, anchor] = type;
  state.adminSection = section;
  state.loggedDetail=false;
  if (key === "weekly") {
    state.selectedAdminCompetition="weekly";
    const first= supportContext()?.adminNotifications?.weekly?.[0];
    if (first) state.selectedAdminRound=Number(first.split(":")[0]);
  }
  await selectTab("admin");
  if (state.tab === "admin") {
    if (key === "weekly") {
      const first=supportContext()?.adminNotifications?.weekly?.[0];
      const rid=first ? Number(first.split(":")[0]) : null;
      if (rid && state.adminData?.rounds?.some(round=>round.id===rid)) {
        state.selectedAdminCompetition="weekly";state.selectedAdminRound=rid;renderApp();
      }
    }
    await selectAdminSection(section,true,anchor);
  }
}
function bindGlobalNoticeEvents() {
  app.querySelectorAll("[data-global-support]").forEach(button=>button.addEventListener("click",()=>void openSupportFromNotice()));
  app.querySelectorAll("[data-admin-notice-target]").forEach(button=>button.addEventListener("click",()=>{
    app.querySelector(".global-notice-center")?.removeAttribute("open");
    void openAdminNotice(button.dataset.adminNoticeTarget);
  }));
  app.querySelectorAll("[data-global-notice-refresh]").forEach(button=>button.addEventListener("click",()=>void pollSupport(true)));
}

const supportIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 11.5a7.5 7.5 0 0 1-7.5 7.5H5l1.5-4A7.5 7.5 0 1 1 20 11.5Z"/><path d="M9 10h6m-6 4h4"/></svg>';

function supportWhatsAppUrl(topic) {
  const subject = SUPPORT_TOPICS.includes(topic) ? topic : "Outros";
  const text = `Olá! Sou usuário do FUTSCORES e gostaria de falar sobre: ${subject}. Aguardo retorno assim que possível. Obrigado!`;
  return "https://wa.me/5585988709060?text=" + encodeURIComponent(text);
}

function renderSupportShortcut() {
  return `<button class="account-notices-shortcut support-shortcut" type="button" data-tab="support"><span class="notice-shortcut-icon" aria-hidden="true">${supportIcon}</span><span><strong>Central de suporte</strong><small>${state.user.role === "admin" ? "Atenda e converse com os participantes" : "Abra o chat de atendimento do FUTSCORES"}</small></span>${supportBadge()}<span class="notice-shortcut-arrow" aria-hidden="true">›</span></button>`;
}

function supportPath(ctx) {
  return ctx.role === "admin" ? (ctx.selected ? `/api/support/conversation/${ctx.selected}` : null) : "/api/support/messages";
}

function supportDraft(ctx) {
  const key = ctx.role === "admin" ? ctx.selected : ctx.owner;
  if (!ctx.drafts.has(key)) ctx.drafts.set(key, {message:"", topic:ctx.topic, agentAlias:"", attempt:null});
  return ctx.drafts.get(key);
}

function supportTopicOptions(value) {
  return SUPPORT_TOPICS.map(topic => `<option value="${escapeText(topic)}"${topic === value ? " selected" : ""}>${escapeText(topic)}</option>`).join("");
}

function renderSupportInboxBody(ctx) {
  if (ctx.inboxError) return `<p class="support-error" role="alert">${escapeText(ctx.inboxError)}</p>`;
  if (!ctx.inboxLoaded) return '<p class="empty-note">Carregando conversas…</p>';
  if (!ctx.inbox.length) return `<p class="empty-note">${ctx.query ? "Nenhum participante encontrado." : "Nenhuma conversa iniciada. Pesquise um participante para enviar a primeira mensagem."}</p>`;
  return `<div class="support-inbox-list">${ctx.inbox.map(thread => `<button type="button" class="support-thread-item${Number(ctx.selected) === Number(thread.userId) ? " active" : ""}" data-support-user="${Number(thread.userId)}">
    <span class="support-thread-avatar" aria-hidden="true">${escapeText(initials(thread.name || "U"))}</span>
    <span class="support-thread-copy"><strong>${escapeText(thread.name)}</strong><small>${escapeText(thread.email)}</small>
      <span class="support-thread-status${thread.status==="closed"?" closed":""}">${thread.status==="closed"?"Encerrado":"Aberto"}</span><span>${thread.lastId ? escapeText((thread.senderRole === "admin" ? "Você: " : "") + (thread.preview || "")) : "Iniciar conversa"}${thread.blocked ? " · Conta bloqueada" : ""}</span></span>
    ${thread.unreadCount ? renderNoticeBadge(Number(thread.unreadCount)) : ""}
  </button>`).join("")}</div>
  <div class="support-pagination"><button class="member-action" type="button" data-support-page="${ctx.page-1}"${ctx.page<=1?" disabled":""}>Anterior</button><span>Página ${ctx.page}</span><button class="member-action" type="button" data-support-page="${ctx.page+1}"${!ctx.moreInbox?" disabled":""}>Próxima</button></div>`;
}

function supportOpeningText(value) {
  if (!value) return "às 06h";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "às 06h";
  const day = new Intl.DateTimeFormat("pt-BR", {day:"2-digit", month:"2-digit", year:"numeric", timeZone:"America/Sao_Paulo"}).format(date);
  return `${day} às 06h`;
}

function renderSupportAvailability(ctx) {
  const hours = ctx.availability;
  const open = hours?.open;
  const title = open === true ? "Horário de atendimento aberto" : open === false ? "Fora do horário de atendimento" : "Horário de atendimento";
  let detail = "Todos os dias, das 06h às 18h · horário de Brasília.";
  if (open === false) {
    detail += ctx.role === "admin"
      ? ` Novas respostas a partir de ${supportOpeningText(hours.nextOpeningAt)}.`
      : ` Envie sua mensagem agora. Um atendente dará continuidade a partir de ${supportOpeningText(hours.nextOpeningAt)}.`;
  }
  return `<div class="support-hours${open === false ? " closed" : open === true ? " open" : ""}"><span class="support-hours-dot" aria-hidden="true"></span><div><strong>${title}</strong><p>${escapeText(detail)}</p></div></div>`;
}

function updateSupportAvailability(ctx, hours) {
  if (supportSession !== ctx || !hours || typeof hours.open !== "boolean") return;
  // An older simultaneous inbox/thread request must not override a newer status.
  if (ctx.availability?.serverNow && hours.serverNow &&
      Date.parse(hours.serverNow) < Date.parse(ctx.availability.serverNow)) return;
  const changed = ctx.availability?.open !== hours.open ||
    ctx.availability?.nextOpeningAt !== hours.nextOpeningAt;
  ctx.availability = hours;
  if (state.tab !== "support") return;
  if (changed) {
    const host = app.querySelector("[data-support-hours]");
    if (host) host.innerHTML = renderSupportAvailability(ctx);
  }
  syncSupportSubmit(ctx);
}

function renderSupportAliasOptions(ctx, value) {
  const groups = ctx.agentAliases;
  if (!groups) return '<option value="">Selecionando identificação…</option>';
  const options = (names) => (names || []).map(name => `<option value="${escapeText(name)}"${value === name ? " selected" : ""}>${escapeText(name)}</option>`).join("");
  return `<option value="">Escolha um nome de atendimento</option><optgroup label="Nomes masculinos">${options(groups.male)}</optgroup><optgroup label="Nomes femininos">${options(groups.female)}</optgroup>`;
}

function updateSupportAgentAliases(ctx, data) {
  if (ctx.role !== "admin" || !data.agentAliases) return;
  ctx.agentAliases = data.agentAliases;
  const draft = supportDraft(ctx);
  const available = [...(ctx.agentAliases.male || []), ...(ctx.agentAliases.female || [])];
  if (!available.includes(draft.agentAlias)) draft.agentAlias = available.includes(data.suggestedAgentAlias) ? data.suggestedAgentAlias : available[0] || "";
  const select = app.querySelector("[data-support-agent]");
  if (select && (!select.dataset.aliasesReady || select.value !== draft.agentAlias)) {
    select.innerHTML = renderSupportAliasOptions(ctx, draft.agentAlias);
    select.value = draft.agentAlias;
    select.disabled = false;
    select.dataset.aliasesReady = "1";
  }
}

function renderSupportReceipt(message) {
  const viewed = Boolean(message.readAt);
  const viewedAt = viewed ? formatNoticeDate(message.readAt) : "";
  const label = viewed ? "Visualizada" : "Enviada";
  const title = viewed && viewedAt ? `Visualizada em ${viewedAt}` : label;
  return `<span class="support-receipt${viewed ? " viewed" : ""}" title="${escapeText(title)}" aria-label="${escapeText(title)}"><svg viewBox="0 0 22 16" focusable="false" aria-hidden="true"><path d="m2 8 4 4 9-9"/>${viewed ? '<path d="m10 10 2 2 9-9"/>' : ""}</svg><span>${label}</span></span>`;
}

function supportReceiptIds(ctx) {
  const pending = ctx.messages.filter(message => message.senderRole === ctx.role && !message.readAt).map(message => Number(message.id));
  if (!pending.length) { ctx.receiptCursor = 0; return []; }
  const later = pending.filter(id => id > ctx.receiptCursor);
  const earlier = pending.filter(id => id <= ctx.receiptCursor);
  const selected = [...later,...earlier].slice(0,40);
  ctx.receiptCursor = selected[selected.length-1];
  return selected;
}

function renderSupportMessages(ctx) {
  if (ctx.threadError && !ctx.loaded) return `<p class="support-error" role="alert">${escapeText(ctx.threadError)}</p>`;
  if (!ctx.loaded) return '<p class="empty-note">Carregando mensagens…</p>';
  if (!ctx.messages.length) return '<div class="support-empty-chat"><span class="support-empty-icon">'+supportIcon+'</span><strong>Inicie uma conversa</strong><p>Envie sua dúvida pelo chat. A administração responderá no horário de atendimento.</p></div>';
  const openings = new Set();
  return ctx.messages.map(message => {
    const mine = message.senderRole === ctx.role;
    const alias = message.senderRole === "admin" && message.agentAlias ? message.agentAlias : "";
    const author = mine ? (alias ? "Você · " + alias : "Você") :
      ctx.role === "admin" ? ctx.participant?.name || "Participante" : alias || "Administração FUTSCORES";
    const notice = message.senderRole === "player" && message.nextServiceAt && !openings.has(message.nextServiceAt);
    if (notice) openings.add(message.nextServiceAt);
    return `<article class="support-message${mine ? " mine" : " received"}" data-support-message-id="${Number(message.id)}">
      <div class="support-message-meta"><strong>${escapeText(author)}</strong>${alias ? '<span class="support-alias-label">Pseudônimo de atendimento</span>' : ""}<span>${escapeText(message.topic)}</span></div>
      <p>${escapeText(message.message)}</p><div class="support-message-footer"><time>${escapeText(formatNoticeDate(message.createdAt))}</time>${mine ? renderSupportReceipt(message) : ""}</div>
    </article>${notice ? `<div class="support-system-note"><strong>Aviso automático · FUTSCORES</strong><span>${ctx.role === "admin" ? "Mensagem recebida fora do horário. Atendimento a partir de " : "Sua mensagem foi recebida fora do horário de atendimento. Um atendente dará continuidade a partir de "}${escapeText(supportOpeningText(message.nextServiceAt))} (horário de Brasília).</span></div>` : ""}`;
  }).join("");
}

function renderSupportConversationStatus(ctx) {
  const status=ctx.conversation;
  if (!status) return "";
  const closed=status.status==="closed";
  const hasMessages=ctx.messages.length>0;
  return `<div class="support-conversation-state${closed?" closed":""}"><div><strong>${closed?"Atendimento encerrado":"Atendimento aberto"}</strong><small>${closed ? escapeText("Encerrado em "+formatNoticeDate(status.closedAt)+(ctx.role==="player"?". Se precisar, envie outra mensagem para reabrir.":". Histórico preservado.")) : "Histórico privado entre participante e administração."}</small></div>${ctx.role==="admin"&&hasMessages?`<button type="button" class="member-action" data-support-lifecycle="${closed?"reopen":"close"}"${ctx.lifecycleBusy?" disabled":""}>${closed?"Reabrir atendimento":"Encerrar atendimento"}</button>`:""}</div>`;
}
function syncSupportSubmit(ctx) {
  const button=app.querySelector("[data-support-compose] button[type=submit]");
  if (!button) return;
  const closed=ctx.conversation?.status==="closed";
  button.disabled=ctx.sending||ctx.lifecycleBusy||(ctx.role==="admin"&&(ctx.availability?.open===false||closed));
  const label=app.querySelector("[data-support-send-label]");
  if(label) label.textContent=closed&&ctx.role==="player"?"Reabrir e enviar":"Enviar mensagem";
}
function updateSupportConversation(ctx, status, force=false) {
  if (supportSession!==ctx || !status || !["open","closed"].includes(status.status) || (!force && Number(status.revision)<Number(ctx.conversation?.revision||0))) return;
  const changed=!ctx.conversation||ctx.conversation.revision!==status.revision||ctx.conversation.status!==status.status;
  ctx.conversation=status;
  if (state.tab!=="support") return;
  if (changed||force) {
    const host=app.querySelector("[data-support-conversation-state]");
    if (host) {host.innerHTML=renderSupportConversationStatus(ctx);bindSupportLifecycle(ctx);}
  }
  syncSupportSubmit(ctx);
}
function bindSupportLifecycle(ctx) {
  app.querySelector("[data-support-lifecycle]")?.addEventListener("click",async event=>{
    if(ctx.role!=="admin"||ctx.lifecycleBusy||ctx.sending||!ctx.selected||!ctx.conversation)return;
    const action=event.currentTarget.dataset.supportLifecycle;
    if(action==="close"&&!window.confirm("Encerrar este atendimento? O histórico permanecerá disponível."))return;
    const serial=ctx.threadSerial,path=supportPath(ctx);
    ctx.lifecycleBusy=true; event.currentTarget.disabled=true;syncSupportSubmit(ctx);
    try {
      const result=await api(path+"/"+action,{method:"POST",body:JSON.stringify({lastId:Math.max(0,...ctx.messages.map(m=>Number(m.id))),revision:ctx.conversation.revision})});
      if(supportSession===ctx&&ctx.threadSerial===serial){updateSupportConversation(ctx,result.conversation);toast(action==="close"?"Atendimento encerrado.":"Atendimento reaberto.");void loadSupportInbox(true);}
    } catch(error) {
      if(!supportUnauthorized(error,ctx)&&supportSession===ctx&&ctx.threadSerial===serial){toast(error.message,true);void loadSupportThread("after");}
    } finally {
      if(supportSession===ctx&&ctx.threadSerial===serial){ctx.lifecycleBusy=false;updateSupportConversation(ctx,ctx.conversation,true);}
    }
  });
}

function renderSupport() {
  const ctx = supportContext();
  const admin = ctx.role === "admin";
  const selected = !admin || ctx.selected !== null;
  const draft = supportDraft(ctx);
  const inbox = admin ? `<aside class="panel support-inbox"><div class="support-inbox-heading"><h2>Conversas</h2><button class="member-action" type="button" data-support-refresh>Atualizar</button></div>
    <form class="support-search" data-support-search><label class="visually-hidden" for="support-search-input">Buscar participante</label><input id="support-search-input" name="q" type="search" maxlength="100" placeholder="Nome ou e-mail" value="${escapeText(ctx.query)}"><button class="member-action" type="submit">Buscar</button></form>
    <label class="support-filter-label">Situação<select data-support-filter><option value="open"${ctx.inboxFilter==="open"?" selected":""}>Abertos</option><option value="closed"${ctx.inboxFilter==="closed"?" selected":""}>Encerrados</option><option value="all"${ctx.inboxFilter==="all"?" selected":""}>Todos</option></select></label>
    <div data-support-inbox-body>${renderSupportInboxBody(ctx)}</div></aside>` : "";
  const chat = selected ? `<section class="panel support-chat" aria-label="Conversa privada">
    <div class="support-chat-heading">
      ${admin ? '<button class="member-action support-back-inbox" type="button" data-support-back>← Conversas</button>' : ""}
      <span class="support-chat-icon" aria-hidden="true">${supportIcon}</span>
      <div><h2>${admin ? escapeText(ctx.participant?.name || "Participante") : "Chat FUTSCORES"}</h2><span>${admin ? escapeText(ctx.participant?.email || "") : "Canal principal · conversa privada com a administração"}</span></div>
      <button class="member-action" type="button" data-support-refresh>Atualizar</button>
    </div>
    <div data-support-conversation-state>${renderSupportConversationStatus(ctx)}</div>
    <div class="support-chat-history" data-support-scroll role="log" aria-label="Histórico de mensagens" aria-live="polite"><button class="member-action support-older" type="button" data-support-older${ctx.older ? "" : " hidden"}>Carregar mensagens anteriores</button><div class="support-message-list" data-support-messages>${renderSupportMessages(ctx)}</div></div>
    <p class="support-error support-thread-feedback" data-support-thread-error role="status"${ctx.threadError && ctx.loaded ? "" : " hidden"}>${escapeText(ctx.threadError)}</p>
    <form class="support-compose" data-support-compose>
      ${admin ? `<label class="support-agent-label">Nome de atendimento (pseudônimo)<select name="agentAlias" data-support-agent${ctx.agentAliases ? ' data-aliases-ready="1"' : " disabled"}>${renderSupportAliasOptions(ctx,draft.agentAlias)}</select></label>` : ""}
      <label class="support-topic-label">Assunto<select name="topic" data-support-topic>${supportTopicOptions(draft.topic)}</select></label>
      <label class="support-message-label">Mensagem<textarea name="message" rows="3" maxlength="2000" required placeholder="Escreva sua mensagem…">${escapeText(draft.message)}</textarea></label>
      <div class="support-compose-footer"><small>Não envie senhas, códigos de acesso ou dados bancários completos.</small><button class="save-button" type="submit"${ctx.sending || ctx.lifecycleBusy || (admin && (ctx.availability?.open === false || ctx.conversation?.status === "closed")) ? " disabled" : ""}><span data-support-send-label>${!admin && ctx.conversation?.status==="closed"?"Reabrir e enviar":"Enviar mensagem"}</span> <span aria-hidden="true">↑</span></button></div>
    </form>
  </section>` : '<section class="panel support-chat support-no-selection"><div class="support-empty-chat"><span class="support-empty-icon">'+supportIcon+'</span><strong>Selecione uma conversa</strong><p>Ou pesquise um participante para iniciar o atendimento.</p></div></section>';
  return `<section class="support-page">
    ${admin ? '<button class="auth-back-home support-return" type="button" data-tab="admin">← Voltar à administração</button>' : renderAccountNavigation("support")}
    <div class="support-heading"><div><h1>Central de suporte</h1><p>${admin ? "Converse com os participantes de todas as temporadas." : "Precisa de ajuda com sua conta ou com um bolão? Fale conosco."}</p></div>${supportBadge()}</div>
    <div data-support-hours>${renderSupportAvailability(ctx)}</div>
    <div class="support-layout${admin ? " support-admin-layout" : ""}${ctx.mobileChat ? " support-chat-open" : ""}">${inbox}${chat}</div>
    ${admin ? "" : `<p class="support-alias-explanation">Os nomes de atendimento são pseudônimos usados pela administração.</p><aside class="panel support-whatsapp"><div class="support-whatsapp-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M20.5 11.7A8.5 8.5 0 0 1 7.6 19L3 20.5l1.5-4.6a8.5 8.5 0 1 1 16-4.2Z"/><path d="M8 8c0 4 4 8 8 8l1.2-2.2-3-1.4-1.3 1c-1.4-.6-2.6-1.8-3.2-3.2l1-1.4-1.4-2.8L8 8Z"/></svg></div><div><h2>Outros canais · WhatsApp</h2><p>Prefira o chat acima para acompanhar o histórico e a visualização das mensagens. Atendimento das 06h às 18h.</p><label class="support-whatsapp-topic">Assunto do atendimento<select data-support-whatsapp-topic>${supportTopicOptions(draft.topic)}</select></label></div><a class="member-action support-whatsapp-action" data-secondary-channel="true" data-support-whatsapp href="${escapeText(supportWhatsAppUrl(draft.topic))}" target="_blank" rel="noopener noreferrer">Abrir WhatsApp ↗</a></aside>`}
  </section>`;
}

function refreshSupportInboxDOM(ctx) {
  const host = app.querySelector("[data-support-inbox-body]");
  if (!host || state.tab !== "support" || supportSession !== ctx) return;
  host.innerHTML = renderSupportInboxBody(ctx);
  bindSupportInbox();
}

function refreshSupportMessageDOM(ctx, mode = "after") {
  if (supportSession !== ctx || state.tab !== "support") return;
  const host = app.querySelector("[data-support-messages]");
  const scroll = app.querySelector("[data-support-scroll]");
  const older = app.querySelector("[data-support-older]");
  if (!host || !scroll) return;
  const oldHeight = scroll.scrollHeight, oldTop = scroll.scrollTop;
  const atBottom = oldHeight - oldTop - scroll.clientHeight < 90;
  host.innerHTML = renderSupportMessages(ctx);
  if (older) older.hidden = !ctx.older;
  const feedback = app.querySelector("[data-support-thread-error]");
  if (feedback) { feedback.textContent = ctx.threadError; feedback.hidden = !ctx.threadError || !ctx.loaded; }
  if (mode === "before") scroll.scrollTop = oldTop + scroll.scrollHeight - oldHeight;
  else if (mode === "latest" || mode === "sent" || atBottom) scroll.scrollTop = scroll.scrollHeight;
}

function supportUnauthorized(error, ctx) {
  if (error?.status !== 401 || supportSession !== ctx) return false;
  clearAuthenticatedState();
  renderAuth();
  toast("Sua sessão expirou. Entre novamente para acessar o suporte.", true);
  return true;
}

async function acknowledgeSupport(ctx) {
  if (ctx.readBusy || state.tab !== "support" || document.visibilityState === "hidden" || (ctx.role === "admin" && !ctx.selected)) return;
  const path = supportPath(ctx), serial = ctx.threadSerial;
  const ids = ctx.messages.filter(m => m.senderRole !== ctx.role && !m.readAt).slice(-40).map(m => m.id);
  if (!ids.length || !path) return;
  ctx.readBusy = true;
  try {
    const result = await api(path + "/read", {method:"POST",body:JSON.stringify({ids})});
    if (supportSession !== ctx) return;
    updateSupportUnread(result.unreadCount);
    updateSupportAvailability(ctx,result.availability);
    if (ctx.threadSerial === serial) {
      const set = new Set(ids);
      ctx.messages.forEach(m => { if (set.has(m.id)) m.readAt = result.readAt || "read"; });
      if (ctx.role === "admin") {
        const thread = ctx.inbox.find(t => t.userId === ctx.selected);
        if (thread) thread.unreadCount = Math.max(0, thread.unreadCount - ids.length);
        refreshSupportInboxDOM(ctx);
      }
    }
  } catch (error) { supportUnauthorized(error, ctx); /* Retry transient failures on the next foreground refresh. */ }
  finally { ctx.readBusy = false; }
}

async function loadSupportInbox(force = false) {
  const ctx = supportContext();
  if (!ctx || ctx.role !== "admin" || state.tab !== "support" || (ctx.inboxBusy && !force)) return;
  const serial = ++ctx.inboxSerial;
  ctx.inboxBusy = true;
  ctx.lastInboxAt = Date.now();
  try {
    const data = await api(`/api/support/inbox?q=${encodeURIComponent(ctx.query)}&page=${ctx.page}&status=${encodeURIComponent(ctx.inboxFilter)}`);
    if (supportSession !== ctx || ctx.inboxSerial !== serial || state.tab !== "support") return;
    ctx.inbox = data.threads || [];
    ctx.moreInbox = Boolean(data.hasMore);
    ctx.inboxLoaded = true;
    ctx.inboxError = "";
    updateSupportUnread(data.unreadCount,false,data.latestUnreadId);
    updateAdminNotifications(ctx,data.adminNotifications);
    ctx.lastStatusAt=Date.now();
    updateSupportAvailability(ctx,data.availability);
    refreshSupportInboxDOM(ctx);
  } catch (error) {
    if (supportUnauthorized(error, ctx)) return;
    if (supportSession === ctx && ctx.inboxSerial === serial) { ctx.inboxError = error.message; refreshSupportInboxDOM(ctx); }
  } finally { if (ctx.inboxSerial === serial) ctx.inboxBusy = false; }
}

async function loadSupportThread(mode = "after") {
  const ctx = supportContext();
  if (!ctx || state.tab !== "support" || ctx.threadBusy) return;
  const path = supportPath(ctx);
  if (!path) return;
  const serial = ctx.threadSerial;
  if ((!ctx.loaded || !ctx.lastFetchedId) && mode !== "before") mode = "latest";
  if (mode === "before" && (!ctx.older || !ctx.messages.length)) return;
  const params = [];
  if (mode === "before") params.push("before=" + ctx.messages[0].id);
  else if (mode === "after" && ctx.lastFetchedId) params.push("after=" + ctx.lastFetchedId);
  const receiptIds = supportReceiptIds(ctx);
  if (receiptIds.length) params.push("receipts=" + receiptIds.join(","));
  const cursor = params.length ? "?" + params.join("&") : "";
  ctx.threadBusy = true;
  try {
    const data = await api(path + cursor);
    if (supportSession !== ctx || ctx.threadSerial !== serial || state.tab !== "support") return;
    const incoming = data.messages || [];
    const byId = new Map(ctx.messages.map(m => [m.id,m]));
    incoming.forEach(m => {
      const previous = byId.get(m.id);
      byId.set(m.id, previous?.readAt && !m.readAt ? {...m,readAt:previous.readAt} : m);
    });
    let receiptChanged = false;
    for (const receipt of data.receipts || []) {
      const message = byId.get(receipt.id);
      if (message && message.senderRole === ctx.role && receipt.readAt && message.readAt !== receipt.readAt) {
        message.readAt = receipt.readAt;
        receiptChanged = true;
      }
    }
    ctx.messages = [...byId.values()].sort((a,b) => a.id-b.id);
    if (mode !== "before" && incoming.length) ctx.lastFetchedId = Math.max(ctx.lastFetchedId, incoming[incoming.length-1].id);
    if (mode === "latest" || mode === "before") ctx.older = Boolean(data.hasMore);
    ctx.participant = data.participant || ctx.participant;
    ctx.threadError = "";
    ctx.loaded = true;
    updateSupportUnread(data.unreadCount);
    updateSupportAvailability(ctx,data.availability);
    updateSupportAgentAliases(ctx,data);
    updateSupportConversation(ctx,data.conversation,incoming.length>0);
    if (incoming.length || receiptChanged || mode !== "after" || ctx.messages.length === 0) refreshSupportMessageDOM(ctx, mode);
    else {
      const feedback = app.querySelector("[data-support-thread-error]");
      if (feedback) feedback.hidden = true;
    }
    await acknowledgeSupport(ctx);
  } catch (error) {
    if (supportUnauthorized(error, ctx)) return;
    if (supportSession === ctx && ctx.threadSerial === serial) { ctx.threadError = error.message; refreshSupportMessageDOM(ctx); }
  } finally { if (ctx.threadSerial === serial) ctx.threadBusy = false; }
}

function bindSupportInbox() {
  app.querySelectorAll("[data-support-user]").forEach(button => button.addEventListener("click", () => {
    const ctx = supportContext();
    const thread = ctx.inbox.find(t => t.userId === Number(button.dataset.supportUser));
    if (!thread) return;
    ctx.selected = thread.userId;
    ctx.participant = {id:thread.userId,name:thread.name,email:thread.email};
    ctx.messages = []; ctx.lastFetchedId = 0; ctx.receiptCursor = 0; ctx.older = false; ctx.loaded = false; ctx.threadError = "";
    ctx.threadSerial++; ctx.threadBusy = false; ctx.mobileChat = true;ctx.conversation=null;ctx.lifecycleBusy=false;
    renderApp();
    void loadSupportThread("latest");
  }));
  app.querySelectorAll("[data-support-page]").forEach(button => button.addEventListener("click", () => {
    const ctx = supportContext();
    if (button.disabled) return;
    ctx.page = Number(button.dataset.supportPage);
    void loadSupportInbox(true);
  }));
}

function bindSupportEvents() {
  if (state.tab !== "support") return;
  const ctx = supportContext();
  bindSupportInbox();
  bindSupportLifecycle(ctx);
  app.querySelector("[data-support-filter]")?.addEventListener("change",event=>{ctx.inboxFilter=event.currentTarget.value;ctx.page=1;void loadSupportInbox(true);});
  app.querySelector("[data-support-search]")?.addEventListener("submit", event => {
    event.preventDefault();
    ctx.query = event.currentTarget.elements.q.value.trim();
    ctx.page = 1;
    void loadSupportInbox(true);
  });
  app.querySelectorAll("[data-support-refresh]").forEach(button => button.addEventListener("click", () => {
    if (ctx.role === "admin") void loadSupportInbox(true);
    void loadSupportThread();
  }));
  app.querySelector("[data-support-back]")?.addEventListener("click", () => {
    ctx.mobileChat = false;
    ctx.selected = null; ctx.participant = null;
    ctx.threadSerial++; ctx.threadBusy = false; ctx.messages = []; ctx.lastFetchedId = 0; ctx.receiptCursor = 0; ctx.older = false; ctx.loaded = false;ctx.conversation=null;ctx.lifecycleBusy=false;
    renderApp();
    void loadSupportInbox(true);
  });
  app.querySelector("[data-support-older]")?.addEventListener("click", () => void loadSupportThread("before"));
  const form = app.querySelector("[data-support-compose]");
  if (!form) return;
  const draft = supportDraft(ctx);
  const messageInput = form.elements.message;
  const topicInput = form.elements.topic;
  const agentInput = form.elements.agentAlias;
  agentInput?.addEventListener("change", () => { draft.agentAlias = agentInput.value; });
  messageInput.addEventListener("input", () => { draft.message = messageInput.value; });
  const whatsappTopic = app.querySelector("[data-support-whatsapp-topic]");
  const changeTopic = value => {
    if (!SUPPORT_TOPICS.includes(value)) return;
    draft.topic = value;
    ctx.topic = value;
    topicInput.value = value;
    if (whatsappTopic) whatsappTopic.value = value;
    const link = app.querySelector("[data-support-whatsapp]");
    if (link) link.href = supportWhatsAppUrl(value);
  };
  topicInput.addEventListener("change", () => changeTopic(topicInput.value));
  whatsappTopic?.addEventListener("change", () => changeTopic(whatsappTopic.value));
  const scroller = app.querySelector("[data-support-scroll]");
  if (scroller) scroller.scrollTop = scroller.scrollHeight;
  form.addEventListener("submit", async event => {
    event.preventDefault();
    if (ctx.sending || ctx.lifecycleBusy || !supportPath(ctx) || (ctx.role === "admin" && (ctx.availability?.open === false || ctx.conversation?.status==="closed"))) return;
    const message = messageInput.value.trim(), topic = topicInput.value;
    const agentAlias = ctx.role === "admin" ? (agentInput?.value || draft.agentAlias) : null;
    if (ctx.role === "admin" && !agentAlias) { toast("Escolha um nome de atendimento.", true); return; }
    if (!message || message.length > 2000 || !SUPPORT_TOPICS.includes(topic)) return;
    const fingerprint = JSON.stringify([message, topic, agentAlias]);
    if (draft.attempt?.fingerprint !== fingerprint) draft.attempt = {fingerprint, key:crypto.randomUUID()};
    const path = supportPath(ctx), serial = ctx.threadSerial;
    const button = form.querySelector("button[type=submit]");
    ctx.sending = true;
    if (button) button.disabled = true;
    try {
      const result = await api(path, {method:"POST",body:JSON.stringify({message,topic,requestKey:draft.attempt.key,...(agentAlias ? {agentAlias} : {})})});
      if (supportSession !== ctx) return;
      updateSupportAvailability(ctx,result.availability);
      if (draft.message.trim() === message && draft.topic === topic) draft.message = "";
      draft.attempt = null;
      if (state.tab === "support" && ctx.threadSerial === serial) {
        // Display the sent message immediately, but do not advance the
        // server-fetch cursor past a reply arriving at the same time.
        if (result.message && !ctx.messages.some(m => m.id === result.message.id)) {
          ctx.messages.push(result.message);
          ctx.messages.sort((a,b) => a.id-b.id);
          ctx.loaded = true;
          refreshSupportMessageDOM(ctx, "sent");
        }
        updateSupportConversation(ctx,result.conversation,true);
        const activeInput = app.querySelector("[data-support-compose] textarea");
        if (activeInput?.value.trim() === message) activeInput.value = "";
        activeInput?.focus();
        if (!ctx.threadBusy) await loadSupportThread();
        if (ctx.role === "admin") void loadSupportInbox(true);
      }
      toast(result.message?.nextServiceAt ? "Mensagem recebida. Retorno a partir de " + supportOpeningText(result.message.nextServiceAt) + "." : "Mensagem enviada.");
    } catch (error) {
      if (!supportUnauthorized(error, ctx) && supportSession === ctx) {
        updateSupportAvailability(ctx,error.availability);
        if (ctx.threadSerial===serial) updateSupportConversation(ctx,error.conversation);
        toast(error.message, true);
      }
    }
    finally {
      ctx.sending = false;
      if (button) button.disabled = ctx.role === "admin" && (ctx.availability?.open === false || ctx.conversation?.status==="closed");
      // Navigation may have remounted the compose form while the send ran.
      if (supportSession === ctx && state.tab === "support") {
        syncSupportSubmit(ctx);
      }
    }
  });
}

async function pollSupport(force = false) {
  if (!state.user || document.visibilityState === "hidden") return;
  const ctx = supportContext();
  if (state.tab === "support") {
    if (ctx.role === "admin" && (force || Date.now() - ctx.lastInboxAt >= 30_000) && !ctx.inboxBusy) void loadSupportInbox();
    await loadSupportThread();
    return;
  }
  const interval=30_000;
  if (ctx.statusBusy || (!force && Date.now() - ctx.lastStatusAt < interval)) return;
  ctx.lastStatusAt = Date.now();
  ctx.statusBusy = true;
  try {
    const result = await api("/api/support/status");
    if (supportSession === ctx && state.user?.id === ctx.owner) {
      updateSupportUnread(result.unreadCount,true,result.latestUnreadId);
      updateAdminNotifications(ctx,result.adminNotifications);
      updateSupportAvailability(ctx,result.availability);
    }
  } catch (error) { supportUnauthorized(error, ctx); /* Keep the previous badge on a temporary network error. */ }
  finally { ctx.statusBusy = false; }
}

function ensureSupportPolling() {
  if (!supportContext() || supportTimer !== null || typeof window.setInterval !== "function") return;
  supportTimer = window.setInterval(() => void pollSupport(), 15_000);

}

function renderAccountNavigation(section = state.accountSection) {
  const items = [["overview", "Visão geral"], ["notices", "Avisos"], ["agenda", "Agenda"], ["wallet", "Carteira"], ["pools", "Meus bolões"], ["profile", "Meu perfil"], ["support", "Suporte"]];
  const count = getParticipantNotices().count + supportUnread();
  return `<nav class="account-tabs" aria-label="Minha conta">${items.map(([key, label]) =>
    `<button type="button" data-account-section="${key}" class="${section === key ? "active" : ""}" ${key === "notices" ? ` aria-label="Avisos${count ? ` · ${count} pendentes` : ""}"` : ""} ${section === key ? 'aria-current="page"' : ""}>${label}${key === "notices" ? supportBadge("notices") : key === "support" ? supportBadge() : ""}</button>`
  ).join("")}</nav>`;
}

function renderAccountPoolCard(pool) {
  const title = pool.kind === "competition" ? `${pool.name} · ${pool.period}` : pool.name;
  const initials = String(pool.name || "FS").split(/\s+/).filter(Boolean).slice(0, 2).map(part => part[0]).join("").toUpperCase();
  const status = pool.status === "finished" ? "Encerrado" : "Ativo";
  const participation = {paid: "Inscrição confirmada", pending: "Inscrição pendente", ineligible: "Não elegível"}[pool.participation] || "Não confirmada";
  const preferredRoundId = pool.kind === "competition"
    ? preferredLoggedCompetitionRound(pool.id, pool.status)?.id : pool.roundId;
  const canOpen = pool.status === "active" && pool.roundId && preferredRoundId &&
    (state.data.availableRounds || []).some(round => Number(round.id) === Number(preferredRoundId));
  return `<article class="account-pool-card">
    <div class="account-pool-top">
      <div class="logged-pool-logo">${pool.logoDataUrl ? `<img src="${escapeText(pool.logoDataUrl)}" alt="Logo de ${escapeText(title)}" loading="lazy">` : escapeText(initials)}</div>
      <div><span class="logged-pool-status ${pool.status === "finished" ? "finished" : ""}">${status}</span><h3>${escapeText(title)}</h3><small>${pool.kind === "weekly" ? escapeText(pool.period || "") + " · " : ""}${participation}</small></div>
    </div>
    <div class="account-pool-stats"><span>Posição<strong>${pool.rank == null ? "—" : pool.rank + "º"}</strong></span><span>Pontos<strong>${pool.points}</strong></span><span>Prêmio recebido<strong>${formatCurrency(pool.payoutCents)}</strong></span></div>
    <div class="account-pool-actions">
      ${canOpen ? `<button class="save-button" type="button" data-open-pool-round="${preferredRoundId}">Meus palpites</button>` : ""}
      <button class="logged-pool-detail-action" type="button" data-logged-pool-detail="${pool.kind}:${pool.id}">Jogos e classificação</button>
    </div>
  </article>`;
}

function renderAccount() {
  const account = state.accountData;
  const summary = account?.summary;
  const pools = account?.pools || [];
  const section = state.accountSection || "overview";
  const balance = Number(state.data.walletBalanceCents ?? state.walletData?.balanceCents ?? 0);
  const metrics = summary ? [
    ["Bolões confirmados", summary.active + summary.finished],
    ["Títulos conquistados", summary.titles],
    ["Pontos acumulados", summary.points],
    ["Placares exatos", summary.exact],
    ["Resultados corretos", summary.outcomeCorrect],
    ["Prêmios recebidos", formatCurrency(summary.payoutCents)],
  ] : [];
  const profile = `<section class="panel account-profile"><div class="panel-heading"><h2>Meu cadastro</h2></div>
    <div class="account-profile-fields"><span>Nome<strong>${escapeText(state.user.name)}</strong></span><span>E-mail<strong>${escapeText(state.user.email)}</strong></span><span>Time do coração<strong>${escapeText(state.user.team)}</strong></span></div>
    <div class="panel-heading"><div><h2>Dados para premiação</h2><span class="subtle">Apenas a administração tem acesso a estes dados para confirmar a premiação.</span></div></div>
    <form class="profile-form" id="profile-form"><label>Telefone<input name="phone" type="tel" autocomplete="tel" maxlength="30" value="${escapeText(state.data.user.phone || "")}" placeholder="(11) 99999-9999"></label>
      <label>Chave Pix<input name="pixKey" maxlength="140" value="${escapeText(state.data.user.pixKey || "")}" placeholder="CPF, e-mail, telefone ou chave aleatória"></label>
      <button class="save-button" type="submit">Salvar dados</button></form></section>`;
  const filter = state.accountPoolFilter || "active";
  const filtered = pools.filter(pool => filter === "all" || pool.status === filter);
  const active = pools.filter(pool => pool.status === "active");
  const cards = (items) => `<div class="account-pool-grid">${items.length ? items.map(renderAccountPoolCard).join("") : '<p class="empty-note">Nenhuma participação nesta lista.</p>'}</div>`;
  const noticeCount = getParticipantNotices().count + supportUnread();
  const overview = `${renderSupportShortcut()}${renderPushShortcut()}<button type="button" class="account-notices-shortcut pwa-install-card" data-pwa-install aria-haspopup="dialog"><span class="notice-shortcut-icon" aria-hidden="true">${pwaInstallIcon}</span><span><strong>Instalar aplicativo</strong><small>Acesse o FUTSCORES pela tela inicial</small></span><span class="notice-shortcut-arrow" aria-hidden="true">›</span></button><button class="account-notices-shortcut" type="button" data-account-section="notices"><span class="notice-shortcut-icon" aria-hidden="true"><svg viewBox="0 0 24 24"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/></svg></span><span><strong>Central de avisos</strong><small>${noticeCount ? `${noticeCount} ${noticeCount === 1 ? "pendência atual" : "pendências atuais"}` : "Consulte seus avisos e atualizações"}</small></span><span class="notice-shortcut-arrow" aria-hidden="true">›</span></button>
    <section class="account-metrics-section"><div class="account-section-title"><h2>Meu desempenho</h2><button class="member-action" type="button" data-account-refresh>Atualizar</button></div>
      <div class="account-metrics">${metrics.map(([label, value]) => `<article class="account-metric"><span>${label}</span><strong>${value}</strong></article>`).join("")}</div>
      <p class="subtle">Pontuação e acertos das participações elegíveis; títulos apenas de bolões encerrados. Premiações efetivamente registradas.</p>
    </section>
    <section><div class="account-section-title"><h2>Meus bolões ativos</h2><button class="member-action" type="button" data-account-section="pools">Ver todos</button></div>${cards(active.slice(0, 4))}</section>`;
  const poolSection = `<section><div class="account-section-title"><h2>Minhas participações</h2><button class="member-action" type="button" data-account-refresh>Atualizar</button></div><div class="logged-pool-filters account-pool-filters" role="group" aria-label="Filtrar minhas participações">${[["active", "Ativos"], ["finished", "Encerrados"], ["all", "Todos"]].map(([key, label]) => `<button type="button" data-account-pool-filter="${key}" class="${filter === key ? "active" : ""}" aria-pressed="${filter === key}">${label}</button>`).join("")}</div>${cards(filtered)}</section>`;
  return `<section class="account-page">
    <div class="account-hero">
      <div class="account-identity">${teamCrest(state.user.team, "account-crest")}<div><h1>Minha conta</h1><strong>${escapeText(state.user.name)}</strong><span>${escapeText(state.user.team)}</span></div></div>
      <div class="account-balance"><span>Saldo disponível</span><strong>${formatCurrency(balance)}</strong><button type="button" class="save-button" data-tab="wallet">Abrir carteira</button></div>
    </div>
    ${renderAccountNavigation(section)}
    ${section === "profile" ? profile + renderAccountSecurity() : section === "notices" ? renderParticipantNotices() : section === "agenda" ? renderParticipantAgenda() : !account ? '<p class="empty-note">Não foi possível carregar seu painel. <button type="button" class="member-action" data-account-refresh>Tentar novamente</button></p>' : section === "pools" ? poolSection : overview}
  </section>`;
}

function withdrawalStatusLabel(status) {
  return { pending: "Em análise", processing: "Em processamento", approved: "Pago", rejected: "Recusado" }[status] || "Indisponível";
}

function renderWithdrawalPanel(wallet) {
  if (state.user.role !== "player") return "";
  const withdrawals = wallet.withdrawals || [];
  const pending = withdrawals.find(item => ["pending", "processing"].includes(item.status));
  const available = Number(wallet.balanceCents || 0);
  return `<section class="panel wallet-withdrawal-panel">
    <div class="panel-heading"><div><h2>Sacar via Pix</h2><span class="subtle">Informe uma chave Pix de sua titularidade. O valor é reservado até a análise do administrador.</span></div></div>
    ${pending ? `<div class="withdrawal-notice"><strong>Saque #${pending.id} · ${withdrawalStatusLabel(pending.status)}</strong><span>${formatCurrency(pending.amountCents)} reservados. Aguarde a conclusão deste pedido antes de solicitar outro.</span></div>` :
      available >= 100 ? `<form class="wallet-withdrawal-form" id="wallet-withdrawal-form">
        <label>Valor do saque (R$)<input name="amount" type="number" min="1" max="${Math.min(1000000,available/100).toFixed(2)}" step="0.01" required placeholder="Ex.: 20,00"></label>
        <label>Chave Pix de recebimento<input name="pixKey" minlength="3" maxlength="140" autocomplete="off" value="${escapeText(state.data?.user?.pixKey || "")}" required placeholder="CPF, e-mail, telefone ou chave aleatória"></label>
        <label class="withdrawal-check"><input type="checkbox" name="confirmOwnership" required> Confirmo que a chave está em meu nome e que o valor ficará indisponível até a decisão.</label>
        <button type="submit" class="save-button" ${state.withdrawalSubmitting ? "disabled" : ""}>Solicitar saque</button>
      </form>` : '<p class="empty-note">Saldo insuficiente para solicitar o saque mínimo de R$ 1,00.</p>'}
    <div class="wallet-withdrawal-history"><h3>Histórico de saques</h3>
      ${withdrawals.length ? withdrawals.map(item => `<article class="wallet-withdrawal-row"><div><strong>Saque #${item.id} · ${formatCurrency(item.amountCents)}</strong>
        <small>Solicitado em ${new Date(item.createdAt).toLocaleString("pt-BR")}</small>
        ${item.reviewedAt ? `<small>Concluído em ${new Date(item.reviewedAt).toLocaleString("pt-BR")}</small>` : ""}
        ${item.paymentReference ? `<small>Comprovante: ${escapeText(item.paymentReference)}</small>` : ""}
        ${item.adminNote ? `<small>Observação: ${escapeText(item.adminNote)}</small>` : ""}
      </div><b class="wallet-status ${item.status}">${withdrawalStatusLabel(item.status)}</b></article>`).join("") : '<p class="empty-note">Nenhum saque solicitado.</p>'}
    </div>
  </section>`;
}

function renderAdminWithdrawals() {
  const withdrawals = state.adminData.walletWithdrawals || [];
  const open = withdrawals.filter(item => ["pending", "processing"].includes(item.status));
  const closed = withdrawals.filter(item => ["approved", "rejected"].includes(item.status));
  const renderRow = item => {
    const processing = item.status === "processing";
    const canReview = item.status === "pending" || (processing && Number(item.reviewedBy) === Number(state.user.id));
    return `<article class="admin-withdrawal-card">
      <div class="admin-withdrawal-heading"><div><strong>#${item.id} · ${escapeText(item.name)}</strong><small>${escapeText(item.email)} · ${new Date(item.createdAt).toLocaleString("pt-BR")}</small></div><div><strong class="wallet-positive">${formatCurrency(item.amountCents)}</strong><span class="wallet-status ${item.status}">${withdrawalStatusLabel(item.status)}</span></div></div>
      ${processing && canReview ? `<div class="admin-withdrawal-key"><span>Chave Pix (confira o titular no banco)</span><strong>${escapeText(item.pixKey)}</strong><button class="member-action" type="button" data-copy-pix="${escapeText(item.pixKey)}">Copiar chave</button></div>` : ""}
      ${item.status === "pending" ? `<button type="button" class="save-button" data-withdrawal-claim="${item.id}">Assumir processamento</button>` : ""}
      ${processing && !canReview ? '<p class="withdrawal-notice">Outro administrador assumiu o pagamento.</p>' : ""}
      ${processing && canReview ? `<form class="admin-withdrawal-form" data-withdrawal-approve-form="${item.id}">
        <p class="subtle">Realize o Pix pelo banco somente após conferir valor e titular. Se o Pix já foi realizado, não transfira novamente: apenas informe o comprovante.</p>
        <label>Identificador do comprovante Pix<input name="paymentReference" required minlength="8" maxlength="100" placeholder="Ex.: identificador E2E"></label>
        <label class="withdrawal-check"><input type="checkbox" name="confirmedPaid" required> Confirmo que o Pix foi efetivamente enviado e conferido.</label>
        <button class="save-button" type="submit">Confirmar pagamento realizado</button>
      </form>` : ""}
      ${canReview ? `<details class="admin-withdrawal-reject"><summary>Recusar saque e liberar saldo</summary><form class="admin-withdrawal-form" data-withdrawal-reject-form="${item.id}">
        <label>Motivo da recusa<input name="note" required maxlength="300" placeholder="Ex.: chave Pix não pertence ao participante"></label>
        <label class="withdrawal-check"><input type="checkbox" name="confirmedNotPaid" required> Confirmo que nenhum Pix foi enviado.</label>
        <button class="delete-button" type="submit">Recusar e devolver saldo</button>
      </form></details>` : ""}
      ${item.paymentReference ? `<small>Comprovante: ${escapeText(item.paymentReference)}</small>` : ""}
      ${item.adminNote ? `<small>Motivo: ${escapeText(item.adminNote)}</small>` : ""}
    </article>`;
  };
  return `<section class="panel admin-round-panel wallet-admin-panel admin-withdrawal-panel" data-admin-anchor="withdrawals">
    <div class="panel-heading"><div><h2>Saques Pix</h2><span class="subtle">Pedidos com saldo reservado. Pagamento manual pelo banco, sem transferência automática.</span></div><button class="member-action" type="button" data-wallet-admin-refresh>Atualizar</button></div>
    <div class="admin-withdrawal-body"><h3>Pendentes e em processamento (${open.length})</h3>
      ${open.length ? open.map(renderRow).join("") : '<p class="empty-note">Nenhum saque aguardando processamento.</p>'}
      <h3>Últimas solicitações concluídas</h3>
      ${closed.length ? closed.map(item => `<article class="wallet-withdrawal-row"><div><strong>#${item.id} · ${escapeText(item.name)} · ${formatCurrency(item.amountCents)}</strong><small>${new Date(item.reviewedAt || item.createdAt).toLocaleString("pt-BR")}</small>${item.paymentReference ? `<small>Comprovante: ${escapeText(item.paymentReference)}</small>` : ""}${item.adminNote ? `<small>${escapeText(item.adminNote)}</small>` : ""}</div><b class="wallet-status ${item.status}">${withdrawalStatusLabel(item.status)}</b></article>`).join("") : '<p class="empty-note">Nenhum saque concluído.</p>'}
    </div></section>`;
}

function renderWalletActivity() {
  const events = (state.data?.walletActivity || []).slice(0, 5);
  if (state.user.role !== "player" || !events.length) return "";
  return `<section class="panel wallet-activity-panel"><div class="panel-heading"><div><h2>Notificações financeiras</h2><span class="subtle">Últimas atualizações da sua carteira.</span></div></div>
    <ul class="wallet-activity-list">${events.map(item => `<li><span>${escapeText(item.message)}</span>${item.createdAt ? `<small>${new Date(item.createdAt).toLocaleString("pt-BR")}</small>` : ""}</li>`).join("")}</ul>
  </section>`;
}

function renderWallet() {
  const wallet = state.walletData || { balanceCents: 0, transactions: [], deposits: [], pix: {} };
  const pix = wallet.pix || {};
  const pending = wallet.deposits.filter((item) => item.status === "pending");
  const statusLabel = (status) => status === "approved" ? "Aprovado" : status === "rejected" ? "Recusado" : "Em análise";
  return `<section class="wallet-hero panel">
    <div><p class="eyebrow">Minha conta</p><h1>Minha carteira</h1><span class="subtle">Saldo disponível para utilizar nos bolões.</span></div>
    <div class="wallet-balance"><span>Saldo disponível</span><strong>${formatCurrency(wallet.balanceCents || 0)}</strong><small class="wallet-reserve-label">Reservado para saques: ${formatCurrency(wallet.reservedCents || 0)}</small><button class="member-action" type="button" data-wallet-refresh>Atualizar carteira</button></div>
  </section>
  ${state.user.role === "player" ? `<section class="panel wallet-deposit-panel"><div class="panel-heading"><div><h2>Adicionar saldo via Pix</h2><span class="subtle">Após a transferência, a administração confere e libera o crédito na sua carteira.</span></div></div>
    ${pix.pixKey || pix.qrImageData ? `<div class="wallet-pix-details">${pix.qrImageData ? `<img src="${escapeText(pix.qrImageData)}" alt="QR Code Pix para depósito">` : ""}<div>${pix.pixKey ? `<span>Chave Pix</span><strong>${escapeText(pix.pixKey)}</strong><button class="member-action" type="button" data-copy-pix="${escapeText(pix.pixKey)}">Copiar chave Pix</button>` : ""}<small>Confira o valor antes de confirmar a transferência.</small></div></div>
      <form class="wallet-deposit-form" id="wallet-deposit-form"><label>Valor do depósito (R$)<input name="amount" type="number" min="1" max="1000000" step="0.01" required placeholder="Ex.: 25,00"></label><label>Identificador da transferência Pix<input name="paymentReference" minlength="8" maxlength="100" required placeholder="Identificador único do comprovante"></label><button class="save-button" type="submit">Já fiz o Pix · solicitar crédito</button></form>` : `<p class="empty-note">O administrador ainda não cadastrou a chave ou o QR Code Pix.</p>`}
    ${pending.length ? `<p class="wallet-pending-note">Você tem ${pending.length} solicitação(ões) aguardando conferência.</p>` : ""}
  </section>` : ""}
  ${renderWithdrawalPanel(wallet)}
  ${renderWalletActivity()}
  <section class="panel wallet-history-panel"><div class="panel-heading"><div><h2>Movimentações</h2><span class="subtle">Entradas, saídas e créditos registrados na sua carteira.</span></div></div>
    ${wallet.transactions.length ? `<div class="wallet-transaction-list">${wallet.transactions.map((item) => `<article class="wallet-transaction"><span class="wallet-transaction-icon ${item.amountCents >= 0 ? "incoming" : "outgoing"}">${item.amountCents >= 0 ? "+" : "−"}</span><div><strong>${escapeText(item.description)}</strong><small>${new Date(item.createdAt).toLocaleString("pt-BR")}</small></div><b class="${item.amountCents >= 0 ? "wallet-positive" : "wallet-negative"}">${item.amountCents >= 0 ? "+" : "−"}${formatCurrency(Math.abs(item.amountCents))}</b></article>`).join("")}</div>` : `<p class="empty-note">Sua carteira ainda não tem movimentações.</p>`}
  </section>
  <section class="panel wallet-history-panel"><div class="panel-heading"><div><h2>Solicitações de depósito</h2><span class="subtle">Acompanhe a conferência dos seus depósitos Pix.</span></div></div>
    ${wallet.deposits.length ? `<div class="wallet-deposit-list">${wallet.deposits.map((item) => `<article class="wallet-deposit-row"><span><strong>${formatCurrency(item.amountCents)}</strong><small>${new Date(item.createdAt).toLocaleString("pt-BR")} · Pix${item.paymentReference ? ` · ${escapeText(item.paymentReference)}` : ""}</small>${item.adminNote ? `<small>Observação: ${escapeText(item.adminNote)}</small>` : ""}</span><b class="wallet-status ${item.status}">${statusLabel(item.status)}</b></article>`).join("")}</div>` : `<p class="empty-note">Nenhuma solicitação de depósito até o momento.</p>`}
  </section>`;
}

const HISTORY_PAGE_SIZE = 5;

function historyEligible(round) {
  // Older cached responses may not carry the explicit eligibility flag.
  return round.eligible === true || (round.eligible == null && round.rank != null);
}

function historyPoolLabel(round) {
  if (round.competitionId == null) return "Bolão semanal";
  return [round.competitionName || "Campeonato", round.competitionSeason].filter(Boolean).join(" · ");
}

function historyPoolOptions(history) {
  const seasons = new Map();
  for (const round of history) {
    if (round.competitionId != null) seasons.set(`competition:${round.competitionId}`, historyPoolLabel(round));
  }
  return [["all", "Todos os bolões"], ["weekly", "Bolões semanais"], ...[...seasons.entries()].sort((a, b) => a[1].localeCompare(b[1], "pt-BR"))];
}

function historySearchText(value) {
  return String(value || "").trim().toLocaleLowerCase("pt-BR").normalize("NFD").replace(/[\u0300-\u036f]/g, "");
}

function historyCompletedMatch(match) {
  return !match.cancelled && match.homeResult != null && match.awayResult != null;
}

function historyOwnPick(match) {
  return Array.isArray(match.pick) && match.pick.length === 2 && match.pick.every(value => Number.isInteger(value));
}

function historyMatchOutcome(match) {
  return Math.sign(match.pick[0] - match.pick[1]) === Math.sign(match.homeResult - match.awayResult);
}

function historyPerformance(rounds, userId) {
  const eligible = rounds.filter(historyEligible);
  const stats = {rounds: eligible.length, points: 0, rank: null, completedGames: 0, picks: 0, exact: 0, outcomes: 0, payoutCents: 0};
  for (const round of eligible) {
    stats.points += Number(round.points || 0);
    if (round.rank != null && (stats.rank == null || round.rank < stats.rank)) stats.rank = round.rank;
    stats.payoutCents += (round.payouts || []).filter(p => Number(p.userId) === Number(userId)).reduce((sum, p) => sum + Number(p.amountCents || 0), 0);
    for (const match of round.matches || []) {
      if (!historyCompletedMatch(match)) continue;
      stats.completedGames++;
      if (!historyOwnPick(match)) continue;
      stats.picks++;
      if (match.pick[0] === match.homeResult && match.pick[1] === match.awayResult) stats.exact++;
      if (historyMatchOutcome(match)) stats.outcomes++;
    }
  }
  return stats;
}

function renderHistoryPerformance(rounds) {
  const stats = historyPerformance(rounds, state.user.id);
  const percent = n => stats.picks ? Math.round(n / stats.picks * 100) + "%" : "—";
  const metrics = [
    ["Rodadas disputadas", stats.rounds, ""],
    ["Seus pontos", stats.points, ""],
    ["Melhor posição por rodada", stats.rank == null ? "—" : "#" + stats.rank, ""],
    ["Acerto de resultado", percent(stats.outcomes), `${stats.outcomes} de ${stats.picks} palpites`],
    ["Placares exatos", percent(stats.exact), `${stats.exact} de ${stats.picks} palpites`],
    ["Seus prêmios pagos", formatCurrency(stats.payoutCents), ""],
  ];
  return `<section class="history-performance" aria-label="Seu desempenho nas rodadas filtradas">
    <div class="account-section-title"><h2>Seu desempenho</h2><span class="subtle">Rodadas filtradas</span></div>
    <div class="history-stats player-history-stats">${metrics.map(([label, value, detail]) => `<article class="stat-card"><span>${label}</span><strong>${value}</strong>${detail ? `<small>${detail}</small>` : ""}</article>`).join("")}</div>
    <p class="subtle history-performance-note">${stats.picks} de ${stats.completedGames} jogos concluídos com palpite. Os percentuais consideram somente seus palpites elegíveis com resultado oficial; jogos anulados ficam fora.</p>
  </section>`;
}

function renderHistoryGame(match, round) {
  const hasResult = historyCompletedMatch(match);
  const hasPick = historyOwnPick(match);
  const eligible = historyEligible(round);
  let label = "Aguardando resultado", tone = "neutral";
  if (match.cancelled) { label = "Anulado"; tone = "neutral"; }
  else if (!eligible) { label = "Sem participação elegível"; }
  else if (!hasPick) { label = "Sem palpite"; }
  else if (hasResult && match.pick[0] === match.homeResult && match.pick[1] === match.awayResult) { label = "Placar exato"; tone = "hit"; }
  else if (hasResult && historyMatchOutcome(match)) { label = "Resultado correto"; tone = "hit"; }
  else if (hasResult && Number(match.pickPoints) > 0) { label = "Acerto parcial"; tone = "partial"; }
  else if (hasResult) { label = "Sem acerto"; tone = "miss"; }
  return `<article class="history-game-card ${tone}">
    <div class="history-game-meta"><span>${escapeText(match.tournament || "Partida")}</span><span class="history-game-status">${label}</span></div>
    <div class="history-game-score">
      <div class="history-game-team">${teamCrest(match.home, "history-game-crest")}<strong>${escapeText(match.home)}</strong></div>
      <strong class="history-game-final">${match.cancelled ? "Anulado" : hasResult ? `${match.homeResult} × ${match.awayResult}` : "—"}</strong>
      <div class="history-game-team">${teamCrest(match.away, "history-game-crest")}<strong>${escapeText(match.away)}</strong></div>
    </div>
    <div class="history-game-own"><span>Seu palpite <strong>${hasPick && eligible ? `${match.pick[0]} × ${match.pick[1]}` : "—"}</strong></span><span>${match.cancelled ? "0 pontos" : eligible && hasPick && match.pickPoints != null ? `${match.pickPoints} ponto(s)` : "—"}${hasPick && eligible && !match.cancelled && match.pickBoosted ? " · bônus 2×" : ""}</span></div>
    ${eligible && hasPick && !match.cancelled ? renderPointBreakdown(match.pickBreakdown) : ""}
  </article>`;
}

function renderHistory() {
  const allHistory = state.data.history || [];
  const isPlayer = state.user.role === "player";
  const seasonView = isPlayer ? roundSeasonView(allHistory, state.historySeason) : null;
  const history = isPlayer ? seasonView.items : allHistory;
  const query = historySearchText(state.historyQuery);
  const options = historyPoolOptions(history);
  const poolFilter = options.some(([key]) => key === state.historyPoolFilter) ? state.historyPoolFilter : "all";
  if (isPlayer) state.historyPoolFilter = poolFilter;
  const matchesQuery = history.filter(round => {
    const text = historySearchText(`${round.name} ${round.dateRange} ${isPlayer ? historyPoolLabel(round) : ""}`);
    const matchesText = isPlayer ? query.split(/\s+/).every(term => text.includes(term)) : text.includes(query);
    if (!matchesText) return false;
    if (!isPlayer) return true;
    const poolMatch = poolFilter === "all" || (poolFilter === "weekly" && round.competitionId == null) || poolFilter === `competition:${round.competitionId}`;
    return poolMatch && (state.historyParticipation === "all" || historyEligible(round));
  });
  const pageCount = Math.max(1, Math.ceil(matchesQuery.length / HISTORY_PAGE_SIZE));
  const page = Math.min(Math.max(1, state.historyPage || 1), pageCount);
  if (isPlayer) state.historyPage = page;
  const visibleHistory = isPlayer ? matchesQuery.slice((page - 1) * HISTORY_PAGE_SIZE, page * HISTORY_PAGE_SIZE) : query ? matchesQuery : history.slice(0, 5);
  const active = visibleHistory.find(round => round.id === state.selectedHistory) || visibleHistory[0];
  const historyListHint = isPlayer
    ? matchesQuery.length ? `${(page - 1) * HISTORY_PAGE_SIZE + 1}–${Math.min(page * HISTORY_PAGE_SIZE, matchesQuery.length)} de ${matchesQuery.length} rodada(s)` : "Nenhuma rodada encontrada"
    : query ? `${visibleHistory.length} resultado(s) encontrado(s)` : `Exibindo as ${visibleHistory.length} rodada(s) mais recente(s) de ${history.length}. Pesquise para localizar outras.`;
  const filters = isPlayer ? `<section class="panel history-filters" aria-label="Filtros do histórico">
    <div><h1>Histórico</h1><p class="subtle">Consulte resultados e suas participações nas rodadas encerradas.</p></div>
    <div class="history-filter-controls">${renderCatalogSeasonFilter(seasonView, "history")}<div class="logged-pool-filters history-participation-filters" role="group" aria-label="Participações">${[["mine", "Minhas participações"], ["all", "Todas as rodadas"]].map(([key,label]) => `<button type="button" data-history-participation="${key}" class="${state.historyParticipation === key ? "active" : ""}" aria-pressed="${state.historyParticipation === key}">${label}</button>`).join("")}</div>
      <label class="history-pool-filter">Bolão / temporada<select data-history-pool-filter>${options.map(([key,label]) => `<option value="${escapeText(key)}" ${key === poolFilter ? "selected" : ""}>${escapeText(label)}</option>`).join("")}</select></label></div>
    </section>` : "";
  const statistics = isPlayer ? renderHistoryPerformance(matchesQuery) : `<div class="history-stats">
    <div class="stat-card"><span>Rodadas</span><strong>${state.data.summary.rounds}</strong></div>
    <div class="stat-card"><span>Vitórias</span><strong>${state.data.summary.wins}</strong></div>
    <div class="stat-card"><span>Pontos somados no histórico</span><strong>${state.data.summary.points}</strong></div>
    <div class="stat-card"><span>Melhor posição por rodada</span><strong>#${state.data.summary.rank || "—"}</strong></div>
    <div class="stat-card"><span>Prêmios pagos no bolão</span><strong>${formatCurrency(state.data.summary.totalPayoutCents || 0)}</strong></div>
  </div>`;
  const pagination = isPlayer && pageCount > 1 ? `<nav class="history-pagination" aria-label="Páginas do histórico"><button class="member-action" type="button" data-history-page="${page - 1}" ${page === 1 ? "disabled" : ""}>Anterior</button><span>Página ${page} de ${pageCount}</span><button class="member-action" type="button" data-history-page="${page + 1}" ${page === pageCount ? "disabled" : ""}>Próxima</button></nav>` : "";
  return `${filters}${statistics}<section class="panel history-table"><div class="panel-heading history-heading"><h2>Histórico do bolão</h2>
    <form class="history-search" data-history-search role="search">
      <label class="visually-hidden" for="history-search-input">Pesquisar rodada pelo nome ou período</label>
      <input id="history-search-input" name="query" type="search" value="${escapeText(state.historyQuery)}" placeholder="Pesquisar rodadas">
      <button class="member-action" type="submit">Buscar</button>
      ${state.historyQuery ? `<button class="member-action" type="button" data-clear-history-search>Limpar</button>` : ""}
    </form>
    <span class="history-list-hint">${historyListHint}</span></div>
    ${visibleHistory.length ? `<div class="history-row history-header"><strong>Rodada</strong><strong>Seus pontos</strong><strong>Posição</strong><strong>Placar exato</strong><strong>Prêmios pagos</strong></div>${visibleHistory.map((round) => `<button class="history-row history-select${active?.id === round.id ? " selected" : ""}" type="button" data-history-round="${round.id}" aria-pressed="${active?.id === round.id}">
      <span class="history-round-name"><strong>${escapeText(round.name)}</strong>${isPlayer ? `<small class="history-pool-identity">${escapeText(historyPoolLabel(round))}${!historyEligible(round) ? " · Sem participação elegível" : ""}</small>` : ""}<small>${escapeText(round.dateRange)} · ${isPlayer && round.competitionId != null ? "Premiação da temporada" : `prêmio total ${formatCurrency(round.prizePoolCents || 0)}`}</small></span><span><span class="history-mobile-label">Seus pontos</span>${round.points} pts</span><span><span class="history-mobile-label">Posição</span>#${round.rank || "—"}</span><span class="exact-count"><span class="history-mobile-label">Placar exato</span>${round.exact} exato(s)</span><span class="history-payout"><span class="history-mobile-label">Prêmios pagos</span>${formatCurrency(round.paidOutCents || 0)}${round.payouts?.length ? `<small>${round.payouts.map((payout) => `${escapeText(payout.name)} · ${formatCurrency(payout.amountCents)}`).join("<br>")}</small>` : ""}</span>
    </button>`).join("")}` : `<p class="empty-note">${isPlayer ? "Nenhuma rodada encerrada atende aos filtros. Altere a temporada, a participação, o bolão ou a pesquisa." : query ? "Nenhuma rodada encontrada para esta pesquisa." : "Suas rodadas encerradas vão aparecer aqui."}</p>`}${pagination}</section>
  ${active ? `<section class="panel history-detail"><div class="panel-heading"><div><h2>Detalhe completo</h2><span class="subtle">${escapeText(active.name)} · ${isPlayer ? escapeText(historyPoolLabel(active)) + " · " : ""}${escapeText(active.dateRange)} · ${isPlayer && active.competitionId != null ? "Premiação da temporada" : `prêmio total ${formatCurrency(active.prizePoolCents || 0)}`}</span></div><span class="history-round-payout">Pago aos campeões: <strong>${formatCurrency(active.paidOutCents || 0)}</strong></span></div>
    <section class="history-round-standings"><h3>Classificação desta rodada</h3>
      ${active.standings.length ? active.standings.map((member) => `<div class="standing-row">
        ${renderStandingRank(member.rank)}${teamCrest(member.team, "standing-crest")}
        <div class="standing-copy"><strong>${escapeText(member.name)}${member.id === state.user.id ? " (você)" : ""}</strong><div class="standing-details">${renderStandingRecord(member)}</div></div>
        <span class="standing-points">${member.points}<small class="standing-mobile-points-label">pts</small></span>
      </div>`).join("") : `<p class="empty-note">Nenhum participante elegível nesta rodada.</p>`}
    </section>
    <div class="history-detail-list">${active.matches.map((match) => isPlayer ? renderHistoryGame(match, active) : `<div class="history-match${match.cancelled ? " match-cancelled" : ""}"><span>${escapeText(match.home)} × ${escapeText(match.away)}${match.pick ? `<small>Seu palpite: ${match.pick[0]} – ${match.pick[1]}</small>` : ""}</span><div><strong>${match.cancelled ? "Anulado · 0 pontos" : `${match.homeResult} – ${match.awayResult}`}</strong>${match.pickPoints !== null ? `<small>${match.pickPoints} ponto(s)${match.pickBoosted ? " · bônus 2×" : ""}</small>${renderPointBreakdown(match.pickBreakdown)}` : ""}</div></div>`).join("")}</div></section>` : ""}`;
}

function paginateAdminList(type, entries) {
  const listState = state.adminLists[type];
  const query = listState.query.trim().toLocaleLowerCase("pt-BR").normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "");
  const filtered = entries.filter((entry) => {
    const text = type === "teams" || type === "tournaments"
      ? entry.name
      : `${entry.name} ${entry.email} ${entry.team}`;
    return text.toLocaleLowerCase("pt-BR").normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "").includes(query);
  });
  const pageSize = 5;
  const pages = Math.max(1, Math.ceil(filtered.length / pageSize));
  listState.page = Math.min(Math.max(listState.page, 1), pages);
  const first = filtered.length ? (listState.page - 1) * pageSize + 1 : 0;
  return {
    entries: filtered.slice(first - 1, first - 1 + pageSize),
    total: filtered.length,
    page: listState.page,
    pages,
    first,
    last: Math.min(listState.page * pageSize, filtered.length),
  };
}

function renderAdminListTools(type, list) {
  const labels = {
    members: { singular: "participante", search: "Buscar participante", placeholder: "Nome, e-mail ou time" },
    registeredMembers: { singular: "participante", search: "Buscar participante", placeholder: "Nome, e-mail ou time" },
    teams: { singular: "time", search: "Buscar time", placeholder: "Nome do time" },
    tournaments: { singular: "torneio", search: "Buscar torneio", placeholder: "Nome do torneio" },
  };
  const label = labels[type];
  return `<form class="admin-list-toolbar" data-admin-search="${type}" role="search">
    <label class="visually-hidden" for="admin-search-${type}">${label.search}</label>
    <input id="admin-search-${type}" name="query" type="search" value="${escapeText(state.adminLists[type].query)}" placeholder="${label.placeholder}">
    <button class="member-action" type="submit">Buscar</button>
    <span class="admin-list-count">Exibindo ${list.first}–${list.last} de ${list.total} ${label.singular}(s)</span>
    <button class="member-action" type="button" data-admin-page="${type}" data-page="${list.page - 1}" ${list.page <= 1 ? "disabled" : ""}>Anterior</button>
    <span class="admin-list-page">Página ${list.page} de ${list.pages}</span>
    <button class="member-action" type="button" data-admin-page="${type}" data-page="${list.page + 1}" ${list.page >= list.pages ? "disabled" : ""}>Próxima</button>
  </form>`;
}

function formatRoundDeadline(value) {
  if (!value) return "Aguardando o primeiro jogo";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Aguardando o primeiro jogo";
  return date.toLocaleString("pt-BR", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    timeZone: "America/Sao_Paulo",
  });
}

function getRoundActionAlerts(round) {
  if (round.status !== "active") return [];
  const matches = Array.isArray(round.matches) ? round.matches : [];
  const validMatches = matches.filter((match) => !match.cancelled);
  const alerts = [];

  const missingPicks = validMatches.filter((match) => !match.pick);
  const openMissing = missingPicks.filter((match) => !match.started);
  const startedMissing = missingPicks.filter((match) => match.started);
  if (openMissing.length) {
    alerts.push({
      type: "pending-picks",
      message: round.picksLocked
        ? `Você está sem palpite em ${openMissing.length} ${openMissing.length === 1 ? "partida que ainda não começou" : "partidas que ainda não começaram"}, mas o prazo para participar já encerrou.`
        : `Faltam palpites em ${openMissing.length} ${openMissing.length === 1 ? "partida aberta" : "partidas abertas"}. Envie antes do início de cada jogo.`,
    });
  }
  if (startedMissing.length) {
    alerts.push({
      type: "missed-picks",
      message: `Você ficou sem palpitar em ${startedMissing.length} ${startedMissing.length === 1 ? "partida que já começou" : "partidas que já começaram"}; elas não pontuam para você.`,
    });
  }

  if (round.scoringVersion >= 2 && !round.boostMatchId && !round.boostLocked) {
    const canChoose = round.paymentOpen || round.eligible;
    const openMatches = validMatches.filter((match) => !match.started);
    if (canChoose && openMatches.length) {
      alerts.push({
        type: "pending-boost",
        message: "Você ainda não escolheu uma partida para o bônus 2×. A escolha fica bloqueada quando o jogo escolhido começar.",
      });
    } else if (validMatches.length) {
      alerts.push({
        type: "missed-boost",
        message: canChoose
          ? "O bônus 2× não foi escolhido e não pode mais ser ativado nesta rodada."
          : "O bônus 2× não foi escolhido antes do encerramento do prazo e não pode mais ser ativado.",
      });
    }
  }

  return alerts;
}

function renderRoundActionAlerts(round) {
  const alerts = getRoundActionAlerts(round);
  const visibleAlerts = getWeeklyWalletShortfall(round) > 0
    ? alerts.filter(alert => !["pending-picks", "pending-boost"].includes(alert.type))
    : alerts;
  return visibleAlerts.map((alert) =>
    `<p class="round-alert"><span class="round-alert-mark" aria-hidden="true">!</span><span>${escapeText(alert.message)}</span></p>`
  ).join("");
}

function updateRoundActionAlerts() {
  const container = app.querySelector("[data-round-alerts]");
  if (container && state.data) {
    container.innerHTML = renderRoundActionAlerts(state.data.round);
  }
}

function renderAdminRoundHero(round) {
  if (!round) return "";
  const isCompetition = Boolean(round.competitionId);
  const participants = round.participants || [];
  const matches = round.matches || [];
  const confirmedParticipants = participants.filter((participant) => participant.paid);
  const cancelledMatches = matches.filter((match) => match.cancelled).length;
  const completedMatches = matches.filter(
    (match) => !match.cancelled && match.homeResult !== null && match.awayResult !== null,
  ).length;
  const pendingCount = participants.length - confirmedParticipants.length;
  return `<section class="round-hero payment-paid admin-round-hero">
    <div>
      <p class="eyebrow">${escapeText(round.dateRange)}</p>
      <h2>${escapeText(round.name)}</h2>
      <p class="admin-round-summary">${matches.length} ${matches.length === 1 ? "jogo cadastrado" : "jogos cadastrados"} · ${completedMatches} ${completedMatches === 1 ? "resultado salvo" : "resultados salvos"}${cancelledMatches ? ` · ${cancelledMatches} anulados` : ""} · ${round.scoringVersion >= 2 ? "pontuação nova" : "pontuação anterior preservada"}</p>
      <p class="admin-round-status">${isCompetition
    ? `${round.paymentOpen ? "Inscrições abertas" : "Inscrições encerradas"} · ${confirmedParticipants.length}/${participants.length} inscrições pagas · ${pendingCount} pendente(s)`
    : `${round.paymentOpen ? "Prazo de pagamento aberto" : "Prazo de pagamento encerrado"} · ${confirmedParticipants.length}/${participants.length} pagamentos confirmados · ${pendingCount} ${pendingCount === 1 ? "pendente" : "pendentes"}`}</p>
    </div>
    <aside class="fee-card admin-fee-card">
      <div class="fee-head"><p class="fee-caption">Premiação até o momento</p><span class="fee-pill paid">Confirmado</span></div>
      <strong class="fee-total" data-fee-total>${formatCurrency(round.prizePoolCents || 0)}</strong>
      <div class="fee-details">
        <span><small>${isCompetition ? "Inscrição única" : "Participação por pessoa"}</small><strong>${formatCurrency(round.prizeCents)}</strong></span>
        <span><small>Comissão do administrador</small><strong>${round.adminFeePercent}% · ${formatCurrency(isCompetition ? round.competitionAdminFeeCents || 0 : round.adminFeeCents || 0)}</strong></span>
        <span><small>Total arrecadado</small><strong>${formatCurrency(isCompetition ? round.competitionGrossCents || 0 : round.totalCollectedCents || 0)}</strong></span>
        <span><small>Fechamento · 1º jogo</small><strong>${formatRoundDeadline(round.paymentDeadline)}</strong></span>
      </div>
      <p class="fee-participants">${confirmedParticipants.length}/${participants.length} ${isCompetition ? "inscrições" : "pagamentos"} confirmados</p>
    </aside>
  </section>`;
}

const adminSections = [
  ["overview", "Visão geral"],
  ["rounds", "Rodadas e jogos"],
  ["competitions", "Campeonatos"],
  ["wallet", "Carteira"],
  ["prizes", "Premiações"],
  ["registry", "Cadastros"],
];

async function fetchAdminData(section = state.adminSection, season = state.adminSeason) {
  const owner=state.user?.id;
  const data=await (state.data?.optimized
    ? api(`/api/admin?section=${encodeURIComponent(section)}&season=${encodeURIComponent(season || currentUserSeason())}`)
    : api("/api/admin"));
  if(state.user?.id===owner && state.user?.role==="admin" && supportSession && data.adminNotifications){
    const ctx=supportContext();
    updateSupportUnread(data.adminNotifications.support?.length,false);
    updateAdminNotifications(ctx,data.adminNotifications);
    ctx.lastStatusAt=Date.now();
  }
  return data;
}

let adminLoadSerial = 0;
async function selectAdminSection(section, focusNav = false, target = "") {
  if (state.user?.role !== "admin" || state.tab !== "admin" || !adminSections.some(([key]) => key === section)) return;
  if (state.adminData?.optimized && state.adminData.section !== section) {
    const serial = ++adminLoadSerial;
    const userId = state.user.id;
    try {
      const data = await fetchAdminData(section);
      if (serial !== adminLoadSerial || state.user?.id !== userId || state.tab !== "admin") return;
      state.adminData = data;
      state.adminSection = section;
      renderApp();
    } catch (error) { toast(error.message, true); return; }
  } else ++adminLoadSerial;
  state.adminSection = section;
  for (const panel of app.querySelectorAll("[data-admin-section-panel]")) {
    panel.hidden = panel.dataset.adminSectionPanel !== section;
  }
  for (const button of app.querySelectorAll("[data-admin-section]")) {
    const active = button.dataset.adminSection === section;
    button.classList.toggle("active", active);
    if (active) {
      button.setAttribute("aria-current", "page");
      if (focusNav) button.focus({ preventScroll: true });
    } else button.removeAttribute("aria-current");
  }
  if (target) {
    const panel = app.querySelector(`#admin-section-${section}`);
    const destination = panel?.querySelector(`[data-admin-anchor="${target}"]`);
    if (destination) {
      destination.scrollIntoView({ block: "start" });
      return;
    }
  }
  if (focusNav) app.querySelector(".admin-section-nav")?.scrollIntoView({ block: "start" });
}

function renderAdminSection(key, content) {
  if (state.adminData?.optimized && state.adminSection !== key) return "";
  return `<section class="admin-section-content admin-section-${key}" id="admin-section-${key}" data-admin-section-panel="${key}" aria-labelledby="admin-section-button-${key}"${state.adminSection === key ? "" : " hidden"}>${content}</section>`;
}

function adminCompetitionSeason(competition, current) {
  return extractCatalogYear(competition.seasonYear) || extractCatalogYear(competition.season)
    || (competition.status === "active" ? current : "unknown");
}

function adminSeasonView() {
  const data = state.adminData || {};
  const current = extractCatalogYear(data.currentSeason) || currentUserSeason();
  const allRounds = data.rounds || [];
  const allCompetitions = data.competitions || [];
  const competitionYears = new Map(allCompetitions.map(item => [item.id, adminCompetitionSeason(item, current)]));
  // Todas as rodadas pertencem à temporada do campeonato, inclusive após a virada do ano.
  const roundYear = round => competitionYears.get(round.competitionId) || roundSeasonKey(round, current);
  const seasons = [...new Set([current, "2026", ...(data.seasons || []), ...allRounds.map(roundYear), ...competitionYears.values()])]
    .sort((a, b) => a === "unknown" ? 1 : b === "unknown" ? -1 : Number(b) - Number(a));
  const selected = seasons.includes(state.adminSeason) ? state.adminSeason : current;
  return {
    current, seasons, selected, roundYear,
    rounds: allRounds.filter(round => roundYear(round) === selected),
    competitions: allCompetitions.filter(item => competitionYears.get(item.id) === selected),
  };
}

function resetAdminSeason() {
  state.adminSeason = null;
  state.selectedAdminRound = null;
  state.selectedAdminCompetition = "all";
}

function selectAdminSeason(season) {
  const view = adminSeasonView();
  if (!view.seasons.includes(season)) return false;
  state.adminSeason = season === view.current ? null : season;
  state.selectedAdminRound = null;
  state.selectedAdminCompetition = "all";
  state.adminLists.members.page = 1;
  return true;
}

function adminRoundSelection(view) {
  if (state.adminData?.optimized && !["overview", "rounds", "prizes"].includes(state.adminData.section)) {
    return {roundFilter: state.selectedAdminCompetition, orderedFilteredRounds: [], selected: null};
  }
  const modeOptions = ["all", "weekly", ...view.competitions
    .filter(item => item.rounds?.length).map(item => `competition:${item.id}`)];
  const roundFilter = modeOptions.includes(state.selectedAdminCompetition)
    ? state.selectedAdminCompetition : "all";
  state.selectedAdminCompetition = roundFilter;
  const filteredRounds = view.rounds.filter(round => {
    if (roundFilter === "weekly") return !round.competitionId;
    if (roundFilter.startsWith("competition:")) {
      return round.competitionId === Number(roundFilter.slice("competition:".length));
    }
    return true;
  });
  const orderedFilteredRounds = filteredRounds.slice().sort((a, b) => {
    if (a.competitionId && b.competitionId) {
      return (a.competitionRoundNumber || 0) - (b.competitionRoundNumber || 0) || a.id - b.id;
    }
    return b.id - a.id;
  });
  const selected = filteredRounds.find(round => round.id === state.selectedAdminRound)
    || (roundFilter.startsWith("competition:") ? orderedFilteredRounds : filteredRounds).find(round => round.status === "active")
    || (roundFilter.startsWith("competition:")
      ? orderedFilteredRounds[orderedFilteredRounds.length - 1] : orderedFilteredRounds[0]);
  state.selectedAdminRound = selected?.id ?? null;
  return { roundFilter, orderedFilteredRounds, selected };
}

function adminSeasonFinancials(view) {
  // Inscrições e comissões dos campeonatos são cobradas uma só vez.
  const weekly = view.rounds.filter(round => !round.competitionId);
  const total = (items, field) => items.reduce((sum, item) => sum + Number(item[field] || 0), 0);
  return {
    collectedCents: total(weekly, "totalCollectedCents") + total(view.competitions, "grossCents"),
    adminFeesCents: total(weekly, "adminFeeCents") + total(view.competitions, "adminFeeCents"),
    paidOutCents: total(view.rounds, "paidOutCents"),
  };
}

function renderAdmin() {
  if (!adminSections.some(([key]) => key === state.adminSection)) state.adminSection = "overview";
  const seasonView = adminSeasonView();
  const { rounds, competitions } = seasonView;
  const finances = adminSeasonFinancials(seasonView);
  const seasonLabel = catalogSeasonName(seasonView.selected);
  const members = state.adminData.members;
  const tournaments = state.adminData.tournaments || [];
  const paymentSettings = state.adminData.paymentSettings || {};
  const memberList = paginateAdminList("members", members);
  const registeredMembers = paginateAdminList("registeredMembers", members);
  const teamList = paginateAdminList("teams", state.teams);
  const tournamentList = paginateAdminList("tournaments", tournaments);
  const { roundFilter, orderedFilteredRounds, selected } = adminRoundSelection(seasonView);
  const paidCount = selected ? selected.paidUserIds.length : 0;
  const unpaidPickers = selected
    ? selected.participants.filter((member) => member.hasPicks && !member.paid)
    : [];
  // Bolões longos têm uma única apuração financeira: a rodada final da temporada.
  const reportRounds = rounds.filter(
    (round) => !round.competitionId || (
      round.competitionRoundNumber === round.competitionRoundCount
      && round.status === "finished"
    ),
  );
  const pendingPrizeCents = reportRounds.reduce((total, round) => (
    total + (round.payoutWinners || []).reduce(
      (sum, winner) => sum + Math.max(0, (winner.dueCents || 0) - (winner.paidCents || 0)), 0,
    )
  ), 0);
  const paymentDeadline = selected?.paymentDeadline
    ? new Date(selected.paymentDeadline).toLocaleString("pt-BR", {
      day: "2-digit", month: "2-digit", year: "numeric",
      hour: "2-digit", minute: "2-digit",
    })
    : selected?.matches.length && selected.matches.every((match) => match.cancelled)
      ? "nenhum jogo válido nesta rodada"
      : "primeiro jogo ainda não cadastrado";
  const payoutReport = `
    <section class="panel admin-round-panel payout-report">
      <div class="panel-heading"><div><h2>Relatório financeiro do bolão</h2><span class="subtle">${escapeText(seasonLabel)} · valores efetivamente entregues aos campeões</span></div></div>
      <div class="payout-report-totals">
        <span>Arrecadado na temporada <strong>${formatCurrency(finances.collectedCents)}</strong></span>
        <span>Comissão prevista (10% semanal · 15% longo) <strong>${formatCurrency(finances.adminFeesCents)}</strong></span>
        <span>Comissão creditada <strong>${formatCurrency(reportRounds.reduce((sum, item) => sum + Number(item.settlement?.commissionCents || 0), 0))}</strong></span>
        <span>Premiações pendentes <strong>${formatCurrency(pendingPrizeCents)}</strong></span>
        <span>Prêmios efetivamente pagos <strong>${formatCurrency(finances.paidOutCents)}</strong></span>
      </div>
      <div class="payout-report-list">${reportRounds.map((round) => `<article class="payout-report-round">
        <div class="payout-report-round-heading"><strong>${escapeText(round.competitionName ? `${round.competitionName} · ${round.competitionSeason} · ${round.name}` : round.name)}</strong><span>${escapeText(round.dateRange)}</span></div>
        <div class="payout-report-values"><span>Arrecadado <b>${formatCurrency(round.competitionId ? round.competitionGrossCents || 0 : round.totalCollectedCents || 0)}</b></span>
          <span>Administrador (${round.adminFeePercent}%) <b>${formatCurrency(round.competitionId ? round.competitionAdminFeeCents || 0 : round.adminFeeCents || 0)}</b></span>
          <span>Prêmio calculado <b>${formatCurrency(round.calculatedPrizeCents || 0)}</b></span>
          <span>Pago <b>${formatCurrency(round.paidOutCents || 0)}</b></span></div>
        ${round.settlement ? `<p class="competition-finished-label">Liquidado automaticamente · Comissão creditada: ${formatCurrency(round.settlement.commissionCents)} · ${formatNoticeDate(round.settlement.settledAt)}</p>` : ""}
        ${round.payoutWinners?.length ? `<div class="payout-report-winners">${round.payoutWinners.map((winner) => `<label class="payout-report-winner">
          <span><strong>${escapeText(winner.name)}</strong><small>Prêmio: ${formatCurrency(winner.dueCents)}${winner.paidAt ? ` · Entregue: ${new Date(winner.paidAt).toLocaleDateString("pt-BR")}` : " · Aguardando entrega"}</small></span>
          <span class="payout-confirm-state">${winner.paidCents ? `Pago ${formatCurrency(winner.paidCents)}` : "Não pago"}</span>
          <input type="checkbox" data-payout="${winner.userId}" data-payout-round="${round.id}" aria-label="Marcar prêmio de ${escapeText(winner.name)} como pago" ${winner.paidAt ? "checked" : ""} ${round.settlement ? 'disabled title="Liquidação automática definitiva"' : ""}>
        </label>`).join("")}</div>` : `<p class="payout-report-empty">${round.status === "active" ? "Rodada em andamento." : "Sem campeões elegíveis com resultados completos."}</p>`}
      </article>`).join("") || `<p class="empty-note">Nenhuma rodada disponível para o relatório de premiações nesta temporada.</p>`}</div>
    </section>`;
  const pixPaymentPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Pagamento do bolão via Pix</h2>
        <span class="subtle">Configure a chave Pix e o QR Code para depósitos na carteira. O usuário solicita o crédito e, após sua aprovação, utiliza o saldo para pagar a inscrição nos bolões.</span></div></div>
      <form class="pix-admin-form" id="admin-pix-form">
        <label>Chave Pix<input name="pixKey" maxlength="140" value="${escapeText(paymentSettings.pixKey || "")}" placeholder="CPF, e-mail, telefone ou chave aleatória"></label>
        <label>Imagem do QR Code<input name="qrImage" type="file" accept="image/png,image/jpeg,image/webp">
          <small>PNG, JPG ou WebP, até 500 KB.</small></label>
        ${paymentSettings.qrImageData ? `<div class="pix-admin-current"><img src="${escapeText(paymentSettings.qrImageData)}" alt="QR Code Pix cadastrado"><label><input name="removeQr" type="checkbox"> Remover QR Code atual</label></div>` : `<p class="pix-admin-empty">Nenhum QR Code cadastrado.</p>`}
        <button class="save-button" type="submit">Salvar dados Pix</button>
      </form>
    </section>`;
  const currency = (cents) => (cents / 100).toFixed(2);
  const teamOptions = (current = "") => `${current ? "" : `<option value="" selected disabled>Escolha um time</option>`}${state.teams.map((team) =>
    `<option value="${escapeText(team.name)}" ${team.name === current ? "selected" : ""}>${escapeText(team.name)}</option>`
  ).join("")}${current && !state.teams.some((team) => team.name === current) ? `<option value="${escapeText(current)}" selected>${escapeText(current)} (histórico)</option>` : ""}`;
  const tournamentOptions = (currentId = null, isNewMatch = false) => `${isNewMatch
    ? `<option value="" selected disabled>${tournaments.length ? "Escolha um torneio" : "Cadastre um torneio primeiro"}</option>`
    : `<option value="" ${currentId === null ? "selected" : ""}>Torneio não informado</option>`}${tournaments.map((tournament) =>
    `<option value="${tournament.id}" ${tournament.id === currentId ? "selected" : ""}>${escapeText(tournament.name)}</option>`
  ).join("")}`;
  const tournamentPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Torneios</h2><span class="subtle">${tournaments.length} torneio(s) cadastrado(s)</span></div></div>
      <form class="admin-form tournament-create-form" id="admin-create-tournament-form">
        <label>Nome do torneio<input name="name" required minlength="2" maxlength="80" placeholder="Ex.: Campeonato Brasileiro"></label>
        <button class="save-button" type="submit">Adicionar torneio</button>
      </form>
      ${renderAdminListTools("tournaments", tournamentList)}
      <div class="admin-tournament-list">${tournamentList.entries.map((tournament) => `
        <form class="admin-tournament-row" data-tournament-form="${tournament.id}">
          <label>Nome<input name="name" required minlength="2" maxlength="80" value="${escapeText(tournament.name)}"></label>
          <button class="save-button" type="submit">Salvar</button>
          <button class="delete-button" type="button" data-delete-tournament="${tournament.id}">Excluir</button>
        </form>`).join("") || `<p class="empty-note">${tournaments.length ? "Nenhum torneio corresponde à busca." : "Cadastre um torneio para associá-lo às partidas."}</p>`}</div>
    </section>`;
  const competitionPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Campeonatos por temporada</h2>
        <span class="subtle">Uma inscrição por pessoa cobre todas as rodadas. Os jogos só aparecem após a confirmação.</span></div></div>
      <form class="admin-form competition-create-form" id="admin-create-competition-form">
        <label>Campeonato<input name="name" required maxlength="80" placeholder="Campeonato Brasileiro"></label>
        <label>Temporada<input name="season" required maxlength="40" value="${seasonView.selected === "unknown" ? "" : escapeText(seasonView.selected)}" placeholder="${seasonView.current}"></label>
        <label>Número de rodadas<input name="roundCount" type="number" min="1" max="100" step="1" required value="38"></label>
        <label>Inscrição única por temporada (R$)<input name="entryFee" type="number" min="0" max="1000000" step="0.01" required value="50.00"></label>
        <label>Percentuais do prêmio líquido (somam 100%)<input name="payoutPercentages" required value="60,30,10" placeholder="60,30,10"></label>
        <label>Logo do campeonato (opcional)<input name="logo" type="file" accept="image/png,image/jpeg,image/webp"><small>PNG, JPG ou WebP · até 500 KB. Aparece no catálogo e na página do bolão.</small></label>
        <button class="save-button" type="submit">Criar campeonato</button>
      </form>
      <p class="admin-scoring-note">O administrador recebe 15% do total arrecadado na temporada. Os 85% restantes formam o prêmio líquido, distribuído ao final conforme os percentuais definidos. O padrão é 60% / 30% / 10% para 1º, 2º e 3º lugar.</p>
      <div class="competition-admin-list">${competitions.map((competition) => {
        const complete = competition.completionIssues.length === 0;
        const confirmedCount = competition.participants.filter((participant) => participant.paid).length;
        return `<article class="competition-admin-item">
          <div class="competition-admin-summary">
            ${competition.logoDataUrl ? `<img class="admin-competition-logo" src="${escapeText(competition.logoDataUrl)}" alt="Logo do campeonato">` : ""}<strong>${escapeText(competition.name)} · ${escapeText(competition.season)}</strong>
            <span>${competition.createdRounds}/${competition.roundCount} rodadas · ${confirmedCount} inscrição(ões) confirmada(s) · taxa única ${formatCurrency(competition.entryFeeCents)}</span>
            <span>Arrecadado ${formatCurrency(competition.grossCents)} · administrador 15%: ${formatCurrency(competition.adminFeeCents)} · prêmio líquido: ${formatCurrency(competition.prizePoolCents)}</span>
            <span>Distribuição do prêmio líquido: ${competition.payoutPercentages.map((percent) => `${percent}%`).join(" / ")}</span>
          </div>
          <div class="competition-admin-actions">
            ${competition.status === "finished"
              ? `<b class="competition-finished-label">${competition.settlement ? "Temporada encerrada · valores creditados" : "Temporada encerrada"}</b>`
              : `<button class="delete-button" type="button" data-finish-competition="${competition.id}" ${complete ? "" : "disabled"} title="${complete ? "Encerrar temporada" : escapeText(competition.completionIssues.join("; "))}">Encerrar temporada</button>`}
            ${competition.canDelete
              ? `<button class="delete-button" type="button" data-delete-competition="${competition.id}">Excluir campeonato</button>`
              : `<button class="delete-button" type="button" disabled title="Só pode excluir antes de criar rodadas ou receber solicitações">Excluir campeonato</button>`}
          </div>
          ${competition.status === "active" && !complete
            ? `<p class="competition-completion-issues">Para encerrar: ${competition.completionIssues.map(escapeText).join(" · ")}.</p>`
            : ""}
          <div class="competition-admin-participants">
            <strong>Solicitações e pagamentos da inscrição</strong>
            ${competition.participants.length
              ? competition.participants.map((participant) => `<label class="competition-participant-row${participant.blocked ? " member-blocked" : ""}">
                  <span><b>${escapeText(participant.name)}</b><small>${escapeText(participant.team)} · Carteira: ${formatCurrency(participant.walletBalanceCents || 0)} · ${participant.paid ? "Confirmado e elegível" : "Aguardando confirmação"}</small></span>
                  <input type="checkbox" data-competition-payment="${competition.id}:${participant.id}" aria-label="Confirmar inscrição de ${escapeText(participant.name)}" ${participant.paid ? "checked" : ""} ${!competition.entryOpen || competition.status !== "active" || participant.blocked || (!participant.paid && Number(participant.walletBalanceCents || 0) < Number(competition.entryFeeCents || 0)) ? "disabled" : ""}>
                </label>`).join("")
              : `<p class="empty-note">Ainda não há solicitações de participação.</p>`}
          </div>
        </article>`;
      }).join("") || `<p class="empty-note">Nenhum campeonato cadastrado nesta temporada.</p>`}</div>
    </section>`;
  const weeklyPayoutSettingsPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Premiação do bolão semanal</h2>
        <span class="subtle">Distribua o valor líquido da rodada entre as posições; os percentuais somam 100%.</span></div></div>
      <form class="admin-form" id="admin-payout-settings-form">
        <label>Percentuais por posição<input name="payoutPercentages" required value="${(state.adminData.payoutPercentages || [100]).join(",")}" placeholder="60,30,10"></label>
        <button class="save-button" type="submit">Salvar distribuição semanal</button>
      </form>
      <p class="admin-scoring-note">Em rodadas semanais, 10% do total arrecadado é a comissão do administrador; o restante é distribuído conforme estas posições. Cada rodada guarda a distribuição usada ao ser criada.</p>
    </section>`;
  const roundPicker = `
    <section class="panel admin-round-panel">
      <div class="panel-heading admin-round-picker-heading"><div><h2>Configurar rodada</h2><span class="subtle">Filtre o campeonato ou bolão semanal e escolha qual rodada administrar.</span></div>
        <div class="admin-round-tools">
          <label>Modalidade<select class="admin-round-select" id="admin-competition-filter" aria-label="Filtrar rodadas por modalidade">
            <option value="all" ${roundFilter === "all" ? "selected" : ""}>Todas as rodadas</option>
            <option value="weekly" ${roundFilter === "weekly" ? "selected" : ""}>Bolão semanal</option>
            ${competitions.filter((competition) => competition.rounds.length).map((competition) => {
    const filterValue = `competition:${competition.id}`;
    return `<option value="${filterValue}" ${roundFilter === filterValue ? "selected" : ""}>${escapeText(competition.name)} · ${escapeText(competition.season)}</option>`;
  }).join("")}
          </select></label>
          <label>Rodada<select class="admin-round-select" id="admin-round-select" aria-label="Escolher rodada" ${selected ? "" : "disabled"}>
            ${selected ? "" : '<option value="">Nenhuma rodada disponível</option>'}
            ${orderedFilteredRounds.map((round) => {
    const label = round.competitionId && round.competitionRoundNumber
      ? `Rodada ${round.competitionRoundNumber} · ${round.name}`
      : round.name;
    return `<option value="${round.id}" ${round.id === selected?.id ? "selected" : ""}>${escapeText(label)} · ${round.status === "active" ? "Em andamento" : "Encerrada"}</option>`;
  }).join("")}
          </select></label>
        </div>
      </div>
      ${selected ? `<form class="admin-form admin-round-form" id="admin-round-form">
        <label>Nome da rodada<input name="name" maxlength="50" required value="${escapeText(selected.name)}"></label>
        <label>Período (inclua o ano)<input name="dateRange" maxlength="50" required value="${escapeText(selected.dateRange)}" placeholder="17/10/2027 a 18/10/2027"></label>
        ${selected.competitionId
    ? `<p class="admin-scoring-note">Inscrição única de ${formatCurrency(selected.prizeCents)} por participante para toda a temporada. Não há cobrança por rodada.</p>`
    : `<label>Participação por pessoa (R$)<input name="prize" type="number" min="0" max="1000000" step="0.01" required value="${currency(selected.prizeCents)}"></label>
        <p class="admin-scoring-note">${selected.competitionId ? "Comissão do administrador: 15% do total arrecadado na temporada, calculada uma única vez ao encerrar todas as rodadas." : "Comissão do administrador: 10% do arrecadado nesta rodada semanal."}</p>`}
        ${selected.settlementLocked ? '<p class="competition-finished-label">Bolão liquidado. Resultados e pagamentos protegidos.</p>' : ""}
        <label>Status<select name="status" ${selected.settlementLocked ? "disabled" : ""}><option value="active" ${selected.status === "active" ? "selected" : ""}>Em andamento</option><option value="finished" ${selected.status === "finished" ? "selected" : ""}>Encerrada</option></select></label>
        <button class="save-button" type="submit" ${selected.settlementLocked ? "disabled" : ""}>Salvar rodada</button>
        <button class="delete-button" type="button" data-delete-round="${selected.id}" ${selected.settlementLocked ? "disabled" : ""}>Excluir rodada</button>
      </form>` : `<p class="empty-note">${rounds.length ? "Nenhuma rodada cadastrada nesta modalidade." : "Crie sua primeira rodada nesta temporada para começar a organizar o bolão."}</p>`}
    </section>`;
  const roundList = selected ? `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Partidas de ${escapeText(selected.name)}</h2><span class="subtle">${selected.matches.length} partida(s) cadastrada(s)</span></div></div>
      <p class="admin-scoring-note">Registre o placar ao fim dos 90 minutos (ou 120 com prorrogação). Não inclua gols da disputa por pênaltis; o resultado da partida conta como empate.</p>
      <form class="admin-form admin-add-match" id="admin-match-form">
        <label>Mandante<select name="home" required>${teamOptions()}</select></label>
        <label>Visitante<select name="away" required>${teamOptions()}</select></label>
        <label>Data e horário<input name="startsAt" type="datetime-local" required></label>
        <label>Torneio<select name="tournamentId" required>${tournamentOptions(null, true)}</select></label>
        <label>ID da API-Football<input name="sofascoreId" type="text" placeholder="ID da partida na API-Football"></label>
        <button class="save-button" type="submit" ${!tournaments.length || selected.settlementLocked ? "disabled" : ""}>Adicionar partida</button>
      </form>
      <div class="admin-match-list">${selected.matches.length ? selected.matches.map((match) => `
        <form class="admin-match-row" data-match-form="${match.id}">
          <div class="admin-match-top"><span>${formatKickoff(match.startsAt)}</span><span class="admin-match-pick-count${match.cancelled ? " match-cancelled-label" : ""}">${match.pickCount} palpite(s)${match.cancelled ? " · ANULADO" : ""}</span>
            <small>${escapeText(match.tournament || "Torneio não informado")}</small></div>
          <div class="admin-score-editor">
            <div class="admin-score-team">${teamCrest(match.home)}<strong>${escapeText(match.home)}</strong></div>
            <input name="homeResult" type="number" min="0" max="20" value="${match.homeResult ?? ""}" placeholder="–" aria-label="Gols de ${escapeText(match.home)}">
            <span class="admin-score-separator">×</span>
            <input name="awayResult" type="number" min="0" max="20" value="${match.awayResult ?? ""}" placeholder="–" aria-label="Gols de ${escapeText(match.away)}">
            <div class="admin-score-team">${teamCrest(match.away)}<strong>${escapeText(match.away)}</strong></div>
          </div>
          <div class="admin-match-controls">
            <label>Mandante<select name="home" required>${teamOptions(match.home)}</select></label>
            <label>Visitante<select name="away" required>${teamOptions(match.away)}</select></label>
            <label>Início<input name="startsAt" type="datetime-local" required value="${escapeText(datetimeLocalValue(match.startsAt))}"></label>
            <label>Torneio<select name="tournamentId">${tournamentOptions(match.tournamentId)}</select></label>
            <label>ID da API-Football<input name="sofascoreId" type="text" value="${match.sofascoreId || ""}" placeholder="ID da partida na API-Football"></label>
            <label class="match-cancel-toggle"><input name="cancelled" type="checkbox" ${match.cancelled ? "checked" : ""}> Anular partida · excluir da pontuação</label>
            <button class="save-button" type="submit" ${selected.settlementLocked ? "disabled" : ""}>Salvar</button>
            <button class="delete-button" type="button" data-delete-match="${match.id}" aria-label="Excluir partida" ${selected.settlementLocked ? "disabled" : ""}>Excluir</button>
          </div>
        </form>`).join("") : `<p class="empty-note">Esta rodada ainda não tem partidas.</p>`}</div>
    </section>
    ${selected.competitionId
    ? `<section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Inscrições da temporada</h2><span class="subtle">Confirmação única por campeonato, na aba Campeonatos.</span></div></div>
      <p class="admin-scoring-note">A inscrição e o pagamento pertencem à temporada inteira, não a esta rodada. Use a lista de solicitações do campeonato para confirmar os pagamentos.</p>
      <div class="admin-section-link"><button class="member-action" type="button" data-admin-section-target="competitions">Abrir Campeonatos</button></div>
    </section>`
    : `<section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Pagamentos e elegibilidade</h2><span class="subtle">${paidCount} de ${members.length} participantes confirmados · prazo: ${paymentDeadline}${selected.paymentOpen ? "" : " · encerrado"}</span></div></div>
      ${selected.championCodes?.length ? `<div class="champion-code-list">
        <strong>Códigos para validar os campeões</strong>
        <p>Confira o código apresentado pelo ganhador com o nome e a rodada abaixo.</p>
        ${selected.championCodes.map((champion) => `<div class="champion-code-entry">
          <span><strong>${escapeText(champion.name)}</strong>
            <small>Telefone: ${escapeText(champion.phone || "não informado")} · Chave Pix: ${escapeText(champion.pixKey || "não informada")}</small>
          </span><code>${escapeText(champion.code)}</code>
        </div>`).join("")}
      </div>` : ""}
      ${unpaidPickers.length ? `<div class="payment-alert" role="alert">
        <strong>⚠ ${unpaidPickers.length} participante(s) palpitaram, mas ainda não pagaram</strong>
        <p>Sem pagamento confirmado antes do primeiro jogo válido, ficam fora da disputa e da classificação desta rodada.</p>
        <ul>${unpaidPickers.map((member) => `<li>${escapeText(member.name)} · ${member.pickCount} palpite(s)</li>`).join("")}</ul>
      </div>` : `<p class="payment-alert payment-alert-clear">Nenhum participante com palpites está aguardando confirmação de pagamento.</p>`}
      <span data-admin-anchor="participants"></span>${renderAdminListTools("members", memberList)}
      ${renderMemberList(memberList.entries, selected, members.length ? "Nenhum participante corresponde à busca." : "Ainda não há participantes cadastrados.")}
    </section>`}` : "";
  const walletMembers = members.filter((member) => !member.is_blocked);
  const walletPendingPanel = `<section class="panel admin-round-panel wallet-admin-panel">
    <div class="panel-heading"><div><h2>Carteira dos participantes</h2><span class="subtle">Consulte os saldos e adicione créditos manuais.</span></div></div>
    <form class="admin-form wallet-manual-credit-form" id="admin-wallet-credit-form">
      <label>Participante<select name="userId" required><option value="">Selecione</option>${walletMembers.map((member) => `<option value="${member.id}">${escapeText(member.name)} · ${escapeText(member.email)}</option>`).join("")}</select></label>
      <label>Valor (R$)<input name="amount" type="number" min="1" max="1000000" step="0.01" required placeholder="Ex.: 20,00"></label>
      <label>Descrição<input name="description" maxlength="180" value="Crédito manual do administrador" required></label>
      <button class="save-button" type="submit">Adicionar crédito</button>
    </form>
    <h3>Saldo de todos os participantes (${members.length})</h3>
    <div class="wallet-balance-list">${members.map((member) => `<article class="wallet-balance-row${member.is_blocked ? " member-blocked" : ""}"><span><strong>${escapeText(member.name)}${member.is_blocked ? " · Bloqueado" : ""}</strong><small>${escapeText(member.email)}</small></span><b>${formatCurrency(member.wallet_balance_cents || 0)}</b></article>`).join("") || `<p class="empty-note">Nenhum participante cadastrado.</p>`}</div>
  </section>`;
  const walletDepositPanel = `<section class="panel admin-round-panel wallet-admin-panel admin-deposit-panel" data-admin-anchor="deposits">
    <div class="panel-heading"><div><h2>Depósitos Pix</h2><span class="subtle">Aguardando aprovação (${(state.adminData.walletPendingDeposits || []).length})</span></div></div>
    ${(state.adminData.walletPendingDeposits || []).length ? `<div class="wallet-deposit-list">${state.adminData.walletPendingDeposits.map((deposit) => `<article class="wallet-admin-deposit"><span><strong>${escapeText(deposit.name)} · ${formatCurrency(deposit.amountCents)}</strong><small>${escapeText(deposit.email)} · ${new Date(deposit.createdAt).toLocaleString("pt-BR")}</small><small>Referência: ${escapeText(deposit.paymentReference || "Não informada")}</small></span><div><button class="save-button" type="button" data-wallet-approve="${deposit.id}">Aprovar</button><button class="delete-button" type="button" data-wallet-reject="${deposit.id}">Recusar</button></div></article>`).join("")}</div>` : `<p class="empty-note">Nenhum depósito aguardando análise.</p>`}
  </section>`;
  const pendingDeposits = (state.adminData.walletPendingDeposits || []).length;
  const pendingWithdrawals = (state.adminData.walletWithdrawals || []).filter(item => ["pending", "processing"].includes(item.status)).length;
  const pendingEntries = competitions
    .filter(competition => competition.status === "active" && competition.entryOpen)
    .reduce((total, competition) => total + competition.participants.filter(participant => !participant.paid && !participant.blocked).length, 0);
  const noticeSnapshot=supportContext()?.adminNotifications;
  const pendingItems = [
    ["deposits","Depósitos aguardando aprovação",noticeSnapshot?adminNoticeCount("deposits"):pendingDeposits],
    ["withdrawals","Saques pendentes ou em processamento",noticeSnapshot?adminNoticeCount("withdrawals"):pendingWithdrawals],
    ["weekly","Inscrições semanais aguardando aprovação",adminNoticeCount("weekly")],
    ["seasons","Inscrições pendentes em temporadas abertas",noticeSnapshot?adminNoticeCount("seasons"):pendingEntries],
    ["support","Mensagens de suporte não lidas",supportUnread()],
  ];
  const overviewPanel = `
    <section class="panel admin-overview-panel">
      <div class="panel-heading"><div><h2>Resumo administrativo</h2><span class="subtle">${escapeText(seasonLabel)}</span>${selected ? `<span class="subtle">Rodada selecionada: ${escapeText(selected.competitionName ? `${selected.competitionName} · ${selected.name}` : selected.name)}</span>` : ""}</div></div>
    <div class="history-stats">
      <div class="stat-card"><span>Rodadas</span><strong>${rounds.length}</strong></div>
      <div class="stat-card"><span>Contas cadastradas (total)</span><strong>${members.length}</strong></div>
      <div class="stat-card"><span>Partidas na rodada</span><strong>${selected ? selected.matches.length : 0}</strong></div>
      <div class="stat-card"><span>${selected?.competitionId ? "Arrecadado na temporada" : "Arrecadado nesta rodada"}</span><strong>${formatCurrency(selected?.competitionId ? selected.competitionGrossCents || 0 : selected?.totalCollectedCents || 0)}</strong></div>
      <div class="stat-card"><span>Comissão calculada na temporada</span><strong>${formatCurrency(finances.adminFeesCents)}</strong></div>
      <div class="stat-card"><span>Prêmios pendentes</span><strong>${formatCurrency(pendingPrizeCents)}</strong></div>
      <div class="stat-card"><span>Prêmios já pagos</span><strong>${formatCurrency(finances.paidOutCents)}</strong></div>
    </div>
    </section>
    <section class="panel admin-overview-panel">
      <div class="panel-heading"><h2>Solicitações pendentes</h2></div>
      <div class="admin-pending-grid">${pendingItems.map(([key,label,count]) => `<button type="button" class="admin-pending-card${count ? " has-pending" : ""}" ${key==="support"?'data-tab="support"':`data-admin-section-target="${ADMIN_NOTICE_TYPES.find(item=>item[0]===key)[3]}" data-admin-target-anchor="${ADMIN_NOTICE_TYPES.find(item=>item[0]===key)[4]}"`}><span>${label}</span><strong data-admin-notice-count="${key}">${count}</strong><small>Consultar</small></button>`).join("")}</div>
    </section>`;
  const teamPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Times e escudos</h2><span class="subtle">${state.teams.length} time(s) disponíveis para o bolão</span><p class="team-logo-note">Cole o endereço direto de uma imagem (PNG, JPG ou SVG) para substituir o escudo com letras.</p></div></div>
      <form class="admin-form team-create-form" id="admin-create-team-form">
        <label>Nome do time<input name="name" required maxlength="60" placeholder="Nome do time"></label>
        <label>Link do escudo (imagem)<input name="crestUrl" type="url" maxlength="2048" placeholder="https://exemplo.com/escudo.png"></label>
        <button class="save-button" type="submit">Adicionar time</button>
      </form>
      ${renderAdminListTools("teams", teamList)}
      <div class="admin-team-list">${teamList.entries.map((team) => `
        <form class="admin-team-row" data-team-form="${team.id}">
          ${teamCrest(team.name, "admin-crest")}
          <label>Nome<input name="name" required maxlength="60" value="${escapeText(team.name)}"></label>
          <label>URL da imagem<input name="crestUrl" type="url" maxlength="2048" value="${escapeText(team.crestUrl || "")}" placeholder="https://..."></label>
          <button class="save-button" type="submit">Salvar</button>
          <button class="delete-button" type="button" data-delete-team="${team.id}">Excluir</button>
        </form>`).join("") || `<p class="empty-note">${state.teams.length ? "Nenhum time corresponde à busca." : "Nenhum time cadastrado. Adicione times para liberar cadastros e partidas."}</p>`}</div>
    </section>`;
  const registryPanel = `
    <section class="panel admin-round-panel"><div class="panel-heading"><div><h2>Participantes</h2><span class="subtle">${members.length} conta(s)</span></div></div>${renderAdminListTools("registeredMembers", registeredMembers)}${renderMemberList(registeredMembers.entries, null, members.length ? "Nenhum participante corresponde à busca." : "Ainda não há participantes cadastrados.")}</section>
    ${teamPanel}
    ${tournamentPanel}`;
  const roundCreationPanel = `
    <section class="panel admin-round-panel">
      <div class="panel-heading"><div><h2>Criar nova rodada</h2><span class="subtle">No bolão semanal, a rodada anterior encerra ao criar a próxima; temporadas mantêm cada rodada independente.</span></div></div>
      <form class="admin-form" id="admin-create-round-form">
        <label>Nome<input name="name" required maxlength="50" placeholder="Semana 3"></label>
        <label>Período (inclua o ano)<input name="dateRange" required maxlength="50" placeholder="24/10/${seasonView.selected === "unknown" ? seasonView.current : seasonView.selected} a 25/10/${seasonView.selected === "unknown" ? seasonView.current : seasonView.selected}"></label>
        <label id="admin-round-fee-field">Participação por pessoa (R$)<input name="prize" type="number" min="0" max="1000000" step="0.01" required value="5.00"></label>
        <p class="admin-scoring-note" id="admin-round-fee-note" hidden>Esta temporada usa a inscrição única definida no cadastro do campeonato, sem cobrança por rodada.</p>
        <label>Modalidade<select name="competitionId" id="admin-round-competition-select"><option value="">Bolão semanal</option>${competitions.filter((competition) => competition.status === "active" && competition.createdRounds < competition.roundCount).map((competition) => `<option value="${competition.id}">${escapeText(competition.name)} · ${escapeText(competition.season)} (${competition.createdRounds + 1}/${competition.roundCount})</option>`).join("")}</select></label>
        <label>Número da rodada do campeonato<input name="competitionRoundNumber" id="admin-round-number" type="number" min="1" max="100" step="1" placeholder="Opcional no bolão semanal"></label>
        <label>Logo do bolão semanal (opcional)<input name="logo" type="file" accept="image/png,image/jpeg,image/webp"><small>PNG, JPG ou WebP · até 500 KB. Para campeonatos longos, use a logo cadastrada no campeonato.</small></label>
        <button class="save-button" type="submit">Criar rodada</button>
      </form>
    </section>`;
  return `<div class="admin-dashboard">
    <div class="admin-season-toolbar panel">
      ${renderCatalogSeasonFilter(seasonView, "admin")}
      <p>Rodadas, campeonatos e premiações do ano selecionado. Carteira e cadastros abrangem todas as temporadas.</p>
    </div>
    <nav class="admin-section-nav" aria-label="Seções da administração">
      ${adminSections.map(([key, label]) => `<button type="button" id="admin-section-button-${key}" data-admin-section="${key}" aria-controls="admin-section-${key}"${state.adminSection === key ? ' class="active" aria-current="page"' : ""}>${label}</button>`).join("")}
    </nav>
    ${renderAdminSection("overview", overviewPanel)}
    ${renderAdminSection("rounds", `${renderAdminRoundHero(selected)}${roundCreationPanel}${roundPicker}${roundList}`)}
    ${renderAdminSection("competitions", competitionPanel)}
    ${renderAdminSection("wallet", `${walletDepositPanel}${renderAdminWithdrawals()}${walletPendingPanel}${pixPaymentPanel}`)}
    ${renderAdminSection("prizes", `${weeklyPayoutSettingsPanel}${payoutReport}`)}
    ${renderAdminSection("registry", registryPanel)}
  </div>`;
}

function renderMemberList(members, selected, emptyMessage) {
  return `<div class="admin-members">${members.map((member) => `<div class="admin-member-row${member.is_blocked ? " member-blocked" : ""}">
    ${teamCrest(member.team, "admin-crest")}
    <span class="admin-member-copy"><strong>${escapeText(member.name)}${member.is_blocked ? " · Bloqueado" : ""}</strong><small>${escapeText(member.email)} · ${escapeText(member.team)} · Carteira: ${formatCurrency(member.wallet_balance_cents || 0)}</small></span>
    ${selected ? (() => {
      const participant = selected.participants.find((item) => item.id === member.id);
      const paid = selected.paidUserIds.includes(member.id);
      const sufficientBalance = Number(member.wallet_balance_cents || 0) >= Number(selected.prizeCents || 0);
      return `<span class="payment-state${paid ? " paid" : " unpaid"}">${paid
        ? "Pago · concorrendo"
        : !sufficientBalance
          ? `Saldo insuficiente · ${participant?.hasPicks ? `${participant.pickCount} palpite(s)` : "sem inscrição"}`
          : participant?.hasPicks
            ? `Palpitou (${participant.pickCount}) · aguardando confirmação`
            : "Pendente · fora da disputa"}</span>
        <input type="checkbox" data-payment="${member.id}" aria-label="Confirmar pagamento de ${escapeText(member.name)}" ${paid ? "checked" : ""} ${!paid && (!selected.paymentOpen || !sufficientBalance) ? "disabled" : ""}>`;
    })() : ""}
    <button class="member-action" type="button" data-block-member="${member.id}" data-blocked="${member.is_blocked ? "true" : "false"}">${member.is_blocked ? "Desbloquear" : "Bloquear"}</button>
    <button class="delete-button" type="button" data-delete-member="${member.id}">Excluir</button>
  </div>`).join("") || `<p class="empty-note">${emptyMessage}</p>`}</div>`;
}

function datetimeLocalValue(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Date(date.getTime() - date.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

function renderApp() {
  const activeNav = state.tab;
  const isAdmin = state.user.role === "admin";
  const showFinalReportOnly = !isAdmin
    && activeNav === "picks"
    && state.data.round.status === "finished"
    && Boolean(state.data.finishedRound);
  const mainContent = activeNav === "support"
    ? renderSupport()
    : activeNav === "boloes"
    ? renderLoggedPoolCatalog()
    : activeNav === "admin"
    ? `<section class="admin-title"><p class="eyebrow">Painel de controle</p><h1>Administração</h1><p class="round-subtitle">Organize rodadas, jogos, placares e pagamentos.</p></section>${renderSupportShortcut()}${renderPushShortcut()}${renderAdmin()}`
    : activeNav === "picks"
      ? showFinalReportOnly
        ? `${renderCompetitionJoinPanel()}${renderPoolSelector()}${renderFinishedRoundAnnouncement()}`
        : hasActivePoolNavigation()
          ? `${renderCompetitionJoinPanel()}${renderRoundHero()}${renderPoolSelector()}${renderActivePoolNavigation()}${renderActivePoolContent()}`
          : `${renderCompetitionJoinPanel()}${renderRoundHero()}${renderPoolSelector()}${renderPaymentOptions()}${renderPicks()}${renderRoundParticipants()}`
      : activeNav === "ranking"
        ? renderRankingContent()
        : activeNav === "account" && !isAdmin
          ? renderAccount()
          : activeNav === "wallet"
            ? isAdmin ? renderWallet() : `${renderAccountNavigation("wallet")}<div class="account-wallet-content">${renderWallet()}</div>`
            : renderHistory();
  const navItems = [
    ...(!isAdmin ? [["picks", `<svg viewBox="0 0 24 24" focusable="false"><circle cx="12" cy="12" r="9"/><path d="m12 7 3 2v4l-3 2-3-2V9l3-2Z"/><path d="m9 9-4-1m4 7-3 4m9-4 3 4m0-11 4-1m-7 0V3m-3 16v2"/></svg>`, "Meus palpites"], ["boloes", `<svg viewBox="0 0 24 24" focusable="false"><path d="M4 5.5 12 2l8 3.5v13L12 22l-8-3.5v-13Z"/><path d="M4 5.5 12 9l8-3.5M12 9v13M8 3.8l8 3.5"/></svg>`, "Bolões"]] : []),
    ["ranking", `<svg viewBox="0 0 24 24" focusable="false"><path d="M8 21h8m-4-4v4m-5-17h10v5a5 5 0 0 1-10 0V4Z"/><path d="M7 6H4v2a4 4 0 0 0 4 4m9-6h3v2a4 4 0 0 1-4 4"/></svg>`, "Classificação"],
    ["history", `<svg viewBox="0 0 24 24" focusable="false"><path d="M3 12a9 9 0 1 0 2.64-6.36L3 8"/><path d="M3 4v4h4m5-1v5l3 2"/></svg>`, "Histórico"],
    ...(isAdmin ? [["wallet", `<svg viewBox="0 0 24 24" focusable="false"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 9h18m-5 5h2"/></svg>`, "Carteira"]] : [["account", `<svg viewBox="0 0 24 24" focusable="false"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 8 0 0 1 16 0v2"/></svg>`, "Minha conta"]]),
    ...(isAdmin ? [["support", supportIcon, "Suporte"]] : []),
    ...(isAdmin ? [["admin", `<svg viewBox="0 0 24 24" focusable="false"><path d="M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z"/><path d="m19.4 15 .1.1 1.4 1.1-1.4 2.4-1.7-.7a8 8 0 0 1-1.6.9l-.3 1.8h-2.8l-.3-1.8a8 8 0 0 1-1.6-.9l-1.7.7-1.4-2.4 1.4-1.1a7 7 0 0 1 0-1.9l-1.4-1.1 1.4-2.4 1.7.7a8 8 0 0 1 1.6-.9l.3-1.8h2.8l.3 1.8a8 8 0 0 1 1.6.9l1.7-.7 1.4 2.4-1.4 1.1a7 7 0 0 1 0 1.8Z"/></svg>`, "Administração"]] : []),
  ];
  const mobileNavLabels = { picks: "Palpites", boloes: "Bolões", ranking: "Ranking", history: "Histórico", account: "Conta", wallet: "Carteira", admin: "Admin", support: "Suporte" };
  const highlightedNav = !isAdmin && ["wallet","support"].includes(activeNav) ? "account" : activeNav;
  const noticeCount = isAdmin ? 0 : getParticipantNotices().count + supportUnread();
  const headerWalletBalance = Number(
    state.data?.walletBalanceCents ?? state.walletData?.balanceCents ?? 0,
  );
  app.innerHTML = `
    <header class="app-header${isAdmin ? "" : " player-header"}">
      <a class="brand" href="/">FUT<span>//</span>SCORES</a>
      <nav class="app-nav" aria-label="Navegação principal">
        ${navItems.map(([tab, icon, label]) => `<button data-tab="${tab}" class="${highlightedNav === tab ? "active" : ""}" aria-label="${label}${tab === "account" && noticeCount ? ` · ${noticeCount} avisos pendentes` : tab === "support" && supportUnread() ? ` · ${supportUnread()} mensagens não lidas` : ""}" title="${label}" ${highlightedNav === tab ? 'aria-current="page"' : ""}>
          <span class="nav-icon" aria-hidden="true">${icon}</span><span class="nav-label">${label}</span><span class="nav-label-mobile" aria-hidden="true">${mobileNavLabels[tab] || label}</span>${tab === "account" ? supportBadge("combined") : tab === "support" ? supportBadge() : ""}
        </button>`).join("")}
      </nav>
      <div class="header-user">
        ${renderGlobalNoticeBell()}
        ${!isAdmin ? `<button class="header-wallet-balance" type="button" data-tab="wallet" aria-label="Abrir carteira. Saldo disponível: ${formatCurrency(headerWalletBalance)}" title="Abrir minha carteira">
          <span class="header-wallet-icon" aria-hidden="true"><svg viewBox="0 0 24 24" focusable="false"><rect x="3" y="5" width="18" height="14" rx="2"></rect><path d="M3 9h18m-5 5h2"></path></svg></span>
          <span class="header-wallet-copy"><small>MEU SALDO</small><strong>${formatCurrency(headerWalletBalance)}</strong></span>
          <span class="header-wallet-plus" aria-hidden="true">+</span>
        </button>` : ""}
        ${!isAdmin ? `<button class="header-profile-button" type="button" data-tab="account" aria-label="Abrir minha conta" title="${escapeText(`${state.user.name} · ${state.user.team}`)}">
          <span class="team-user-icon">${teamCrest(state.user.team, "avatar-crest")}</span>
          <span class="header-user-name">${escapeText(state.user.name)}</span>
          <svg class="header-profile-chevron" viewBox="0 0 16 16" aria-hidden="true"><path d="m6 3 5 5-5 5"/></svg>
        </button>` : `<span class="team-user-icon" title="${escapeText(`${state.user.name} · ${state.user.team}`)}">${teamCrest(state.user.team, "avatar-crest")}</span><span class="header-user-name">${escapeText(state.user.name)}</span>`}
        <button class="icon-button${isAdmin ? "" : " header-logout-button"}" id="logout" aria-label="Sair" title="Sair">${isAdmin ? "↪" : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M10 17H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2h5m4 12 5-5-5-5m-6 5h11"/></svg><span>Sair</span>'}</button></div>
    </header>
    <main class="page-wrap">${mainContent}
    </main>
    ${renderInstitutionalFooter()}`;

  app.querySelector('[data-competition-round][aria-current="true"]')?.scrollIntoView({ block: "nearest", inline: "center" });
  bindPhoneMask(app);
  app.querySelectorAll("[data-tab]").forEach((button) => button.addEventListener("click", () => {
    selectTab(button.dataset.tab);
  }));
  app.querySelectorAll("[data-pool-section]").forEach(button => button.addEventListener("click", () => {
    selectActivePoolSection(button.dataset.poolSection);
  }));
  app.querySelectorAll("[data-account-section]").forEach(button => button.addEventListener("click", () => {
    const section = button.dataset.accountSection;
    if (section === "wallet") return void selectTab("wallet");
    if (section === "support") return void selectTab("support");
    state.accountSection = section;
    if (state.tab === "account" && (state.accountData || ["notices", "agenda"].includes(section))) renderApp();
    else void selectTab("account");
  }));
  app.querySelectorAll("[data-agenda-filter]").forEach(button => button.addEventListener("click", () => {
    const filter = button.dataset.agendaFilter;
    if (!AGENDA_FILTERS.some(([key]) => key === filter)) return;
    state.agendaFilter = filter;
    renderApp();
    app.querySelector(`[data-agenda-filter="${filter}"]`)?.focus({ preventScroll: true });
  }));
  app.querySelectorAll("[data-account-pool-filter]").forEach(button => button.addEventListener("click", () => {
    state.accountPoolFilter = button.dataset.accountPoolFilter;
    renderApp();
  }));
  app.querySelector("[data-account-refresh]")?.addEventListener("click", () => void selectTab("account"));
  app.querySelector("[data-notices-refresh], [data-agenda-refresh]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try { await syncUserState(true); }
    finally { button.disabled = false; }
  });
  app.querySelectorAll("[data-history-participation]").forEach(button => button.addEventListener("click", () => {
    const value = button.dataset.historyParticipation;
    if (!["mine", "all"].includes(value)) return;
    state.historyParticipation = value;
    state.historyPage = 1;
    state.selectedHistory = null;
    renderApp();
    app.querySelector(`[data-history-participation="${value}"]`)?.focus({ preventScroll: true });
  }));
  app.querySelector("[data-history-season]")?.addEventListener("change", async event => {
    const season = event.currentTarget.value;
    const view = roundSeasonView(state.data.history || [], state.historySeason);
    if (state.user.role !== "player" || !view.seasons.includes(season)) return;
    if (state.data.optimized && !await loadHistorySeason(season)) return;
    if (state.tab !== "history") return;
    state.historySeason = season === view.current ? null : season;
    state.historyPoolFilter = "all";
    state.historyPage = 1;
    state.selectedHistory = null;
    renderApp();
    app.querySelector("[data-history-season]")?.focus({ preventScroll: true });
  });
  app.querySelector("[data-history-pool-filter]")?.addEventListener("change", event => {
    state.historyPoolFilter = event.currentTarget.value;
    state.historyPage = 1;
    state.selectedHistory = null;
    renderApp();
    app.querySelector("[data-history-pool-filter]")?.focus({ preventScroll: true });
  });
  app.querySelectorAll("[data-history-page]").forEach(button => button.addEventListener("click", () => {
    const page = Number(button.dataset.historyPage);
    if (!Number.isSafeInteger(page) || page < 1) return;
    state.historyPage = page;
    state.selectedHistory = null;
    renderApp();
    app.querySelector("[data-history-round]")?.focus({ preventScroll: true });
  }));
  app.querySelectorAll("[data-history-round]").forEach((button) => button.addEventListener("click", () => {
    state.selectedHistory = Number(button.dataset.historyRound);
    renderApp();
  }));
  app.querySelector("[data-history-search]")?.addEventListener("submit", (event) => {
    event.preventDefault();
    state.historyQuery = String(new FormData(event.currentTarget).get("query") || "");
    state.historyPage = 1;
    state.selectedHistory = null;
    renderApp();
  });
  app.querySelector("[data-clear-history-search]")?.addEventListener("click", () => {
    state.historyQuery = "";
    state.historyPage = 1;
    state.selectedHistory = null;
    renderApp();
  });
  app.querySelector("[data-ranking-season]")?.addEventListener("change", event =>
    selectRankingSeason(event.currentTarget.value));
  app.querySelectorAll("[data-ranking-kind]").forEach(button => button.addEventListener("click", () => {
    void selectRankingCategory(button.dataset.rankingKind);
  }));
  app.querySelector("[data-ranking-pool]")?.addEventListener("change", async event => {
    const id = Number(event.currentTarget.value);
    const target = getRankingKind() === "weekly"
      ? getRankingWeeklyPools().find(item => item.id === id)
      : getPreferredRankingRound(getRankingCompetitions().find(item => item.id === id) || { rounds: [] });
    if (target && !await selectRankingRound(target.id) && state.tab === "ranking") renderApp();
  });
  app.querySelector("[data-standing-round]")?.addEventListener("change", async event => {
    const id = Number(event.currentTarget.value);
    const round = getSelectedRankingRound();
    const pool = getRankingCompetitions().find(item => item.id === round?.competitionId);
    if (!pool?.rounds.some(item => item.id === id)) return;
    if (!await selectRankingRound(id) && state.tab === "ranking") renderApp();
  });
  app.querySelector("[data-logged-season]")?.addEventListener("change", event => {
    void changeCatalogSeason("logged", event.currentTarget.value);
  });
  app.querySelectorAll("[data-logged-pool-filter]").forEach((button) => button.addEventListener("click", () => {
    state.publicFilter = button.dataset.loggedPoolFilter;
    renderApp();
  }));
  app.querySelector("[data-logged-pool-search]")?.addEventListener("input", (event) => {
    state.poolSearch = event.currentTarget.value;
    const cursor = event.currentTarget.selectionStart;
    renderApp();
    const replacement = app.querySelector("[data-logged-pool-search]");
    replacement?.focus();
    replacement?.setSelectionRange(cursor, cursor);
  });
  app.querySelectorAll("[data-open-pool-round]").forEach((button) => button.addEventListener("click", () => {
    void selectPoolRound(Number(button.dataset.openPoolRound), true, button.dataset.agendaMatch ? Number(button.dataset.agendaMatch) : null);
  }));
  app.querySelectorAll("[data-logged-pool-detail]").forEach((button) => button.addEventListener("click", async () => {
    const [kind, id] = button.dataset.loggedPoolDetail.split(":");
    state.loggedDetailReturnTab = state.tab;
    button.disabled = true;
    try {
      state.publicDetail = await fetchCatalogDetail(kind, id, Boolean(state.data?.optimized));
      state.loggedDetail = true;
      state.publicDetailTab = "matches";
      state.publicDetailRound = getInitialPublicDetailRound(state.publicDetail);
      renderPublicDetail();
    } catch (error) {
      button.disabled = false;
      toast(error.message, true);
    }
  }));
  app.querySelectorAll("[data-logged-join]").forEach((button) => button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await api(`/api/competitions/${button.dataset.loggedJoin}/participation`, { method: "POST", body: JSON.stringify({}) });
      state.data = await fetchUserState();
      state.user = state.data.user;
      state.teams = state.data.teams;
      state.loggedCatalog = await fetchCatalog(state.catalogSeason, Boolean(state.data?.optimized));
      renderApp();
      toast("Solicitação enviada. A inscrição será confirmada após a conferência do pagamento.");
    } catch (error) {
      button.disabled = false;
      toast(error.message, true);
    }
  }));
  app.querySelector("[data-pool-round-select]")?.addEventListener("change", (event) => {
    void selectPoolRound(Number(event.currentTarget.value));
  });
  app.querySelectorAll("[data-competition-round]").forEach((button) => button.addEventListener("click", () => {
    void selectPoolRound(Number(button.dataset.competitionRound));
  }));
  app.querySelectorAll("[data-join-competition]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await api(`/api/competitions/${button.dataset.joinCompetition}/participation`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      state.data = await fetchUserState();
      state.user = state.data.user;
      state.teams = state.data.teams;
      renderApp();
      toast("Solicitação enviada. A inscrição será confirmada após a conferência do pagamento.");
    } catch (error) {
      toast(error.message, true);
    }
  }));
  app.querySelectorAll("[data-copy-pix]").forEach((button) => button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(button.dataset.copyPix);
      toast("Chave Pix copiada.");
    } catch (error) {
      toast(`Não foi possível copiar a chave Pix: ${error.message}`, true);
    }
  }));
  app.querySelector("[data-wallet-refresh]")?.addEventListener("click", () => void selectTab("wallet"));
  app.querySelector("#wallet-withdrawal-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (state.withdrawalSubmitting) return;
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form).entries());
    values.confirmOwnership = form.elements.confirmOwnership.checked;
    state.withdrawalRequestKey ||= crypto.randomUUID();
    values.requestKey = state.withdrawalRequestKey;
    state.withdrawalSubmitting = true;
    const button = form.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
    try {
      const userId = state.user.id;
      const result = await api("/api/wallet/withdrawals", {method: "POST", body: JSON.stringify(values)});
      const wallet = await api("/api/wallet");
      if (state.user?.id !== userId) return;
      state.walletData = wallet;
      state.data.walletBalanceCents = Number(state.walletData.balanceCents || 0);
      state.data.walletReservedCents = Number(state.walletData.reservedCents || 0);
      state.withdrawalRequestKey = null;
      state.withdrawalSubmitting = false;
      renderApp();
      toast(result.status === "pending" ? "Saque solicitado. O valor está reservado até a análise." : `Saque #${result.withdrawalId}: ${withdrawalStatusLabel(result.status)}.`);
    } catch (error) {
      // Keep the request ID on uncertain network outcomes; retries are idempotent.
      if (error.status === 400 || error.status === 409) state.withdrawalRequestKey = null;
      toast(error.message, true);
    } finally {
      state.withdrawalSubmitting = false;
      if (button) button.disabled = false;
    }
  });
  app.querySelector("#wallet-deposit-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    const submit = event.currentTarget.querySelector('button[type="submit"]');
    if (submit?.disabled) return;
    if (submit) submit.disabled = true;
    try {
      await api("/api/wallet/deposits", { method: "POST", body: JSON.stringify(values) });
      state.walletData = await api("/api/wallet");
      if (state.data) state.data.walletBalanceCents = Number(state.walletData.balanceCents || 0);
      renderApp();
      toast("Solicitação enviada. O saldo será liberado após a conferência do Pix.");
    } catch (error) { toast(error.message, true); }
    finally { if (submit) submit.disabled = false; }
  });
  app.querySelector("#logout").addEventListener("click", logout);
  app.querySelectorAll(".match-card .score-input:not(:disabled)").forEach((input) => {
    input.addEventListener("input", () => scheduleMatchPickSave(input.closest(".match-card")));
  });
  app.querySelectorAll("[data-boost-match]").forEach((button) => button.addEventListener("click", async () => {
    const selectedMatchId = Number(button.dataset.boostMatch);
    const matchId = state.data.round.boostMatchId === selectedMatchId
      ? null
      : selectedMatchId;
    try {
      const result = await api("/api/boost", {
        method: "PUT",
        body: JSON.stringify({ matchId, roundId: state.data.round.id }),
      });
      state.data.round.boostMatchId = result.boostMatchId;
      state.data.round.matches.forEach((match) => {
        match.pickBoosted = result.boostMatchId === match.id;
      });
      updateRoundActionAlerts();
      app.querySelectorAll("[data-boost-match]").forEach((control) => {
        const selected = Number(control.dataset.boostMatch) === result.boostMatchId;
        control.classList.toggle("selected", selected);
        control.setAttribute("aria-pressed", String(selected));
        control.textContent = selected
          ? "★ 2× escolhido · remover"
          : result.boostMatchId
            ? "☆ Mover bônus 2× para cá"
            : "☆ Escolher este jogo para 2×";
      });
      toast(result.boostMatchId ? "Bônus 2× escolhido para esta partida." : "Bônus 2× removido.");
    } catch (error) {
      toast(error.message, true);
    }
  }));
  app.querySelectorAll("[data-compare]").forEach((button) => button.addEventListener("click", () => {
    state.selectedMember = Number(button.dataset.compare);
    state.playerProfileId = null;
    state.compareOpen = true;
    renderApp();
  }));
  app.querySelectorAll("[data-player-profile]").forEach((button) => button.addEventListener("click", async () => {
    const userId = state.user?.id;
    const playerId = Number(button.dataset.playerProfile);
    state.profileHistory = null;
    if (state.data.optimized) {
      try {
        const data = await api("/api/state?view=history&season=all");
        if (state.user?.id !== userId || state.tab !== "ranking") return;
        state.profileHistory = data.history;
      } catch (error) { toast(error.message, true); return; }
    }
    if (!getPlayerProfileStats(playerId).participant) {
      toast("Ainda não há informações de rodadas disponíveis para este palpiteiro.");
      return;
    }
    state.playerProfileId = playerId;
    state.playerProfileScope = "all";
    state.playerProfileRoundFilter = "";
    state.compareOpen = false;
    renderApp();
  }));
  const playerProfileDialog = app.querySelector(".player-profile-dialog");
  if (playerProfileDialog) {
    playerProfileDialog.addEventListener("close", () => {
      state.playerProfileId = null;
    });
    playerProfileDialog.addEventListener("click", (event) => {
      if (event.target === playerProfileDialog || event.target.closest("[data-close-player-profile]")) {
        playerProfileDialog.close();
      }
    });
    bindPlayerProfileControls(playerProfileDialog);
    playerProfileDialog.showModal();
  }
  const compareDialog = app.querySelector(".compare-dialog");
  if (compareDialog) {
    compareDialog.addEventListener("close", () => {
      state.compareOpen = false;
    });
    compareDialog.addEventListener("click", (event) => {
      if (event.target === compareDialog || event.target.closest("[data-close-compare]")) {
        compareDialog.close();
      }
    });
    if (state.compareOpen) compareDialog.showModal();
  }
  if (activeNav === "account" && state.accountSection === "profile") bindAccountSecurity();
  app.querySelector("#profile-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/api/profile", {
        method: "PUT",
        body: JSON.stringify(values),
      });
      state.data = await fetchUserState();
      state.user = state.data.user;
      renderApp();
      toast("Dados para premiação atualizados.");
    } catch (error) {
      toast(error.message, true);
    }
  });
  if (isAdmin && activeNav === "admin") bindAdminEvents();
  bindSupportEvents();
  bindGlobalNoticeEvents();
  ensureSupportPolling();
  const readOnlyPoolSection = activeNav === "picks" && hasActivePoolNavigation() && activePoolSection() !== "picks";
  // Consultar placares externos apenas enquanto os cartões de palpites estão visíveis.
  const showingLivePicks = activeNav === "picks" && !readOnlyPoolSection && !showFinalReportOnly;
  if (!showingLivePicks && liveScoreTimer !== null) {
    window.clearInterval(liveScoreTimer);
    liveScoreTimer = null;
  }
  startMatchClockTimer(showingLivePicks);
}

async function selectTab(tab) {
  if (["account", "ranking", "support"].includes(tab) && state.tab === "picks" && hasUnsubmittedPicks()) {
    toast("Conclua os placares e aguarde a confirmação de salvamento antes de trocar de aba.");
    return;
  }
  if (tab === "admin" && state.user.role !== "admin") return;
  if ((tab === "picks" || tab === "account") && state.user.role === "admin") return;
  if (tab !== "ranking") state.compareOpen = false;
  if (tab !== "ranking") state.playerProfileId = null;
  try {
    if (tab === "support") {
      state.tab = "support";
      const ctx = supportContext();
      renderApp();
      if (ctx.role === "admin") void loadSupportInbox(true);
      void loadSupportThread(ctx.loaded ? "after" : "latest");
      return;
    }
    if (tab === "ranking") {
      if (state.tab !== "ranking") {
        if (state.data?.optimized) state.data = await fetchUserState();
        await openRankingForCurrentPool();
      }
      return;
    }
    if (tab === "admin") {
      if (state.tab !== "admin") resetAdminSeason();
      state.adminData = await fetchAdminData();
    }
    if (tab === "boloes") state.loggedCatalog = await fetchCatalog(state.catalogSeason, Boolean(state.data?.optimized));
    if (tab === "account") {
      state.accountData = await api(state.data?.optimized ? "/api/account?compact=1" : "/api/account");
    }
    if (tab === "wallet") {
      state.walletData = await api("/api/wallet");
      if (state.data) state.data.walletBalanceCents = Number(state.walletData.balanceCents || 0);
    }
    if (tab === "history" && state.tab !== "history" && state.user.role === "player") {
      if (state.historySeason !== null) {
        state.historyPoolFilter = "all";
        state.historyPage = 1;
        state.selectedHistory = null;
      }
      state.historySeason = null;
    }
    if (state.data?.optimized && tab === "history" && !await loadHistorySeason(state.user.role === "admin" ? "all" : state.historySeason || currentUserSeason())) return;
    if (state.data?.optimized && tab === "picks" && state.tab !== "picks") state.data = await fetchUserState();
    state.tab = tab;
    if (tab === "picks") state.poolSection = "picks";
    renderApp();
  } catch (error) {
    toast(error.message, true);
  }
}

function hasUnsubmittedPicks() {
  if (state.tab !== "picks" || !state.data) return false;
  return [...app.querySelectorAll(".match-card")].some((card) => {
    const match = state.data.round.matches.find((item) => item.id === Number(card.dataset.matchId));
    if (!match) return false;
    const inputs = [...card.querySelectorAll("input")];
    const baseline = match.pick || ["", ""];
    return inputs.some((input, index) => !input.disabled && input.value !== String(baseline[index] ?? ""));
  });
}

function updatePickProgress() {
  if (!state.data || state.tab !== "picks") return;
  updateRoundActionAlerts();
  const round = state.data.round;
  updateRoundOverviewMetrics(round);
  const progress = app.querySelector(".pick-progress");
  if (!progress) return;
  const openMatches = round.matches.filter(
    (match) => round.status === "active" && !match.started && !match.cancelled,
  );
  const openMatchIds = new Set(openMatches.map((match) => match.id));
  const complete = [...app.querySelectorAll(".match-card")].filter((card) => {
    if (!openMatchIds.has(Number(card.dataset.matchId))) return false;
    const inputs = [...card.querySelectorAll(".score-input")];
    return inputs.length === 2 && inputs.every((input) =>
      input.value !== "" && Number.isInteger(Number(input.value))
      && Number(input.value) >= 0 && Number(input.value) <= 20
    );
  }).length;
  const percent = openMatches.length ? Math.round(complete / openMatches.length * 100) : 0;
  progress.querySelector("[data-pick-progress-bar]").value = percent;
  const progressPercent = progress.querySelector("[data-pick-progress-percent]");
  if (progressPercent) {
    progressPercent.textContent = `${percent}%`;
    progressPercent.hidden = !openMatches.length || round.picksLocked;
  }
  progress.querySelector("[data-pick-progress-label]").textContent =
    openMatches.length ? `${complete} de ${openMatches.length} jogos com palpite preenchido` : (
      round.status === "finished"
        ? "Rodada encerrada"
        : round.matches.length && round.matches.every((match) => match.cancelled)
          ? "Todos os jogos desta rodada foram anulados"
        : "Não há jogos abertos para palpites"
    );

}

function scheduleMatchPickSave(card) {
  if (!card) return;
  const matchId = Number(card.dataset.matchId);
  const inputs = [...card.querySelectorAll(".score-input")];
  const status = card.querySelector("[data-pick-status]");
  const [home, away] = inputs.map((input) => input.value);
  const validPair = inputs.length === 2 && [home, away].every((score) =>
    score !== "" && Number.isInteger(Number(score)) && Number(score) >= 0 && Number(score) <= 20
  );
  updatePickProgress();

  let job = pickSaveJobs.get(matchId);
  if (!job) {
    job = { roundId: state.data.round.id, timer: null, inFlight: false, waiting: false };
    pickSaveJobs.set(matchId, job);
  }
  if (job.timer !== null) window.clearTimeout(job.timer);
  if (!validPair) {
    status.textContent = "Preencha os dois placares para salvar.";
    status.classList.remove("saved", "saving", "save-error");
    return;
  }

  const pick = { matchId, home: Number(home), away: Number(away) };
  const match = state.data.round.matches.find((item) => item.id === matchId);
  if (match?.pick && match.pick[0] === pick.home && match.pick[1] === pick.away) {
    status.textContent = "Palpite salvo";
    status.classList.add("saved");
    status.classList.remove("saving", "save-error");
    return;
  }

  status.textContent = "Salvando palpite...";
  status.classList.add("saving");
  status.classList.remove("saved", "save-error");
  job.timer = window.setTimeout(() => {
    job.timer = null;
    void persistMatchPick(card, job, pick);
  }, 300);
}

async function persistMatchPick(card, job, pick) {
  if (job.inFlight) {
    job.waiting = true;
    return;
  }
  job.inFlight = true;
  try {
    await api("/api/picks", {
      method: "PUT",
      body: JSON.stringify({ picks: [pick], roundId: job.roundId }),
    });
    const match = state.data.round.matches.find((item) => item.id === pick.matchId);
    if (match) match.pick = [pick.home, pick.away];
    const inputs = [...card.querySelectorAll(".score-input")];
    const stillCurrent = inputs.length === 2
      && Number(inputs[0].value) === pick.home
      && Number(inputs[1].value) === pick.away;
    if (stillCurrent) {
      const status = card.querySelector("[data-pick-status]");
      if (match?.started) {
        status?.remove();
      } else if (status && !match?.cancelled) {
        status.textContent = "Palpite salvo";
        status.classList.add("saved");
        status.classList.remove("saving", "save-error");
      }
    }
    updatePickProgress();
  } catch (error) {
    const status = card.querySelector("[data-pick-status]");
    status.textContent = `Falha ao salvar: ${error.message}`;
    status.classList.add("save-error");
    status.classList.remove("saving", "saved");
    toast(`Não foi possível salvar o palpite: ${error.message}`, true);
  } finally {
    job.inFlight = false;
    if (job.waiting) {
      job.waiting = false;
      const inputs = [...card.querySelectorAll(".score-input")];
      if (inputs.length === 2 && inputs.every((input) => input.value !== "")) {
        const latestPick = {
          matchId: pick.matchId,
          home: Number(inputs[0].value),
          away: Number(inputs[1].value),
        };
        if (latestPick.home !== pick.home || latestPick.away !== pick.away) {
          void persistMatchPick(card, job, latestPick);
        }
      }
    }
  }
}

function updateFeeCard() {
  const card = app.querySelector("[data-fee-card]");
  if (!card || !state.data) return;
  const round = state.data.round;
  const { prizeCents, paymentPaid } = round;
  updateRoundOverviewMetrics(round);
  card.closest(".round-hero").classList.toggle("payment-paid", paymentPaid);
  card.querySelector("[data-fee-total]").textContent =
    formatCurrency(round.prizePoolCents || 0);
  const gross = card.querySelector("[data-fee-gross]");
  if (gross) gross.textContent = formatCurrency(round.totalCollectedCents || 0);
  card.querySelector("[data-fee-weekly]").textContent =
    formatCurrency(prizeCents);
  card.querySelector("[data-fee-user-paid]").textContent =
    formatCurrency(round.userPaidCents || 0);
  card.querySelector("[data-fee-deadline]").textContent =
    formatRoundDeadline(round.paymentDeadline);
  card.querySelector("[data-fee-paid-count]").textContent =
    String(round.paidCount || 0);
  const status = card.querySelector(".fee-pill");
  status.classList.toggle("paid", paymentPaid);
  status.textContent = paymentPaid ? "Pago" : "Pendente";
}

async function syncUserState(force = false) {
  if (!state.user || state.user.role !== "player" || stateSyncInProgress) return;
  if (document.visibilityState === "hidden") return;
  if (force !== true && Date.now() - (state.lastSyncAt || 0) < 5000) return;
  state.lastSyncAt = Date.now();
  stateSyncInProgress = true;
  try {
    const requestedRoundId = state.selectedPoolRoundId;
    const userId = state.user.id;
    const brief = Boolean(state.data?.optimized && !["picks", "ranking"].includes(state.tab));
    const latest = await fetchUserState(requestedRoundId, Boolean(state.data?.optimized), brief);
    if (state.selectedPoolRoundId !== requestedRoundId || state.user?.id !== userId) return;
    if (latest.supportUnreadCount !== undefined && state.tab !== "support") {
      const ctx=supportContext();
      if(ctx) ctx.lastStatusAt=Date.now();
      updateSupportUnread(latest.supportUnreadCount,true,latest.supportLatestUnreadId);
    }
    showMatchReminderNotifications(latest.notifications || [], latest.round.id);
    observeWalletActivity(latest.walletActivity || []);
    if (latest.walletBalanceCents !== state.data?.walletBalanceCents ||
        latest.walletReservedCents !== state.data?.walletReservedCents ||
        JSON.stringify(latest.walletActivity) !== JSON.stringify(state.data?.walletActivity)) {
      state.walletNeedsRefresh = true;
    }
    if (latest.optimized) {
      latest.history = state.data.history;
      latest.summary = state.data.summary;
      latest.historySeasons = state.data.historySeasons;
      latest.loadedHistorySeason = state.data.loadedHistorySeason;
    }
    if (JSON.stringify(latest) !== JSON.stringify(state.data)) {
      state.data = latest;
      state.user = latest.user;
      state.teams = latest.teams;
      if (state.walletData) state.walletData.balanceCents = Number(latest.walletBalanceCents || 0);
      state.pendingRender = true;
      updateFeeCard();
    }
    const editingAccount = securityFormEditing() || state.withdrawalSubmitting || (["account", "wallet"].includes(state.tab) &&
      app.contains(document.activeElement) && document.activeElement?.matches("input, select, textarea"));
    if (state.tab === "wallet" && state.walletNeedsRefresh && !editingAccount) {
      const wallet = await api("/api/wallet");
      if (state.user?.id === latest.user.id && !state.withdrawalSubmitting) {
        state.walletData = wallet;
        state.data.walletBalanceCents = Number(wallet.balanceCents || 0);
        state.data.walletReservedCents = Number(wallet.reservedCents || 0);
        state.walletNeedsRefresh = false;
        state.pendingRender = true;
      }
    }
    if (state.data?.optimized && ["history", "ranking"].includes(state.tab) && !state.compareOpen && state.playerProfileId == null && Date.now() - (state.historyLoadedAt || 0) >= 120_000) {
      const chosen = state.tab === "history" ? state.historySeason : state.rankingSeason;
      if (await loadHistorySeason(chosen || currentUserSeason(), true)) state.pendingRender = true;
    }
    state.syncErrorShown = false;
    const stillEditing = securityFormEditing() || state.withdrawalSubmitting || (["account", "wallet"].includes(state.tab) &&
      app.contains(document.activeElement) && document.activeElement?.matches("input, select, textarea"));
    if (state.pendingRender && state.tab !== "support" && !state.loggedDetail && state.playerProfileId == null && !stillEditing && !hasUnsubmittedPicks()) {
      state.pendingRender = false;
      renderApp();
    }
  } catch (error) {
    if (error.status === 401) {
      stopStateSync();
      resetSupport();
      state.user = null;
      state.data = null;
      state.profileHistory = null;
      state.historyLoadedAt = 0;
      state.walletData = null;
      state.accountData = null;
      state.loggedDetail = false;
      state.publicDetail = null;
      state.accountSection = "overview";
      state.agendaFilter = "all";
      state.accountPoolFilter = "active";
      renderAuth();
    } else if (!state.syncErrorShown) {
      state.syncErrorShown = true;
      toast(`Não foi possível atualizar seus dados: ${error.message}`, true);
    }
  } finally {
    stateSyncInProgress = false;
  }
}

function stateSyncInterval(now = Date.now()) {
  if (!state.data?.optimized) return ["picks", "ranking", "wallet"].includes(state.tab) ? 8000 : 24000;
  if (state.tab === "wallet") return 20_000;
  if (!["picks", "ranking"].includes(state.tab) || state.loggedDetail || state.data.round.status !== "active") return 60_000;
  // Keep the previous 8-second update rate around kickoff and during live games.
  // Locally rendered countdowns still tick every second.
  const nearOrLive = (state.data.round.matches || []).some(match => {
    if (match.cancelled || (match.homeResult != null && match.awayResult != null)) return false;
    const starts = Date.parse(match.startsAt);
    return Number.isFinite(starts) && starts - now <= 120_000 && now - starts <= 4 * 3600_000;
  });
  return nearOrLive ? 8000 : 45_000;
}

function startStateSync() {
  stopStateSync();
  state.syncErrorShown = false;
  state.lastSyncAt = Date.now();
  stateSyncTimer = window.setInterval(() => {
    if (Date.now() - (state.lastSyncAt || 0) < stateSyncInterval()) return;
    void syncUserState();
  }, 8000);
}

function stopStateSync() {
  if (stateSyncTimer !== null) window.clearInterval(stateSyncTimer);
  stateSyncTimer = null;
}

async function refreshAdmin(successMessage, created = null) {
  try {
    const optimized = Boolean(state.data?.optimized);
    const [adminData, data, teams] = await Promise.all(optimized
      ? [fetchAdminData(state.adminSection, created?.season || state.adminSeason),
         Promise.resolve(state.data),
         state.adminSection === "registry" ? api("/api/teams") : Promise.resolve({teams: state.teams})]
      : [api("/api/admin"), fetchUserState(), api("/api/teams")]);
    state.adminData = adminData;
    state.data = data;
    state.teams = teams.teams;
    if (created) {
      const view = adminSeasonView();
      const round = created.roundId != null && adminData.rounds.find(item => item.id === created.roundId);
      const competition = created.competitionId != null && (adminData.competitions || []).find(item => item.id === created.competitionId);
      if (round) {
        selectAdminSeason(view.roundYear(round));
        state.selectedAdminCompetition = round.competitionId ? `competition:${round.competitionId}` : "weekly";
        state.selectedAdminRound = round.id;
      } else if (competition) {
        selectAdminSeason(adminCompetitionSeason(competition, view.current));
      }
    }
    renderApp();
    if (successMessage) toast(successMessage);
  } catch (error) {
    toast(error.message, true);
  }
}

async function refreshAdminSettlement(result, fallback) {
  if (!result?.settlement) return refreshAdmin(fallback);
  const message = `Bolão liquidado. Prêmios: ${formatCurrency(result.settlement.prizeCents)} · Comissão: ${formatCurrency(result.settlement.commissionCents)}.`;
  try {
    state.walletData = await api("/api/wallet");
    if (state.data) state.data.walletBalanceCents = Number(state.walletData.balanceCents || 0);
  } catch (_) {
    // The credit has already committed; a temporary refresh failure does not undo it.
    state.walletNeedsRefresh = true;
  }
  await refreshAdmin(message);
}

function bindAdminEvents() {
  app.querySelector("[data-admin-season]")?.addEventListener("change", async event => {
    const season = event.currentTarget.value;
    if (!adminSeasonView().seasons.includes(season)) return;
    if (state.adminData?.optimized) {
      const serial = ++adminLoadSerial;
      const userId = state.user.id;
      try {
        const data = await fetchAdminData(state.adminSection, season);
        if (serial !== adminLoadSerial || state.user?.id !== userId || state.tab !== "admin") return;
        state.adminData = data;
      } catch (error) { toast(error.message, true); renderApp(); return; }
    }
    if (!selectAdminSeason(season)) return;
    renderApp();
    app.querySelector("[data-admin-season]")?.focus({ preventScroll: true });
  });
  app.querySelectorAll("[data-admin-section]").forEach(button => button.addEventListener("click", () => {
    selectAdminSection(button.dataset.adminSection);
  }));
  app.querySelectorAll("[data-admin-section-target]").forEach(button => button.addEventListener("click", () => {
    selectAdminSection(button.dataset.adminSectionTarget, true, button.dataset.adminTargetAnchor || "");
  }));
  app.querySelector("[data-wallet-admin-refresh]")?.addEventListener("click", () => void refreshAdmin());
  for (const button of app.querySelectorAll("[data-withdrawal-claim]")) {
    button.addEventListener("click", async () => {
      button.disabled = true;
      try {
        await api(`/api/admin/wallet-withdrawals/${button.dataset.withdrawalClaim}/claim`, {method: "POST", body: "{}"});
        await refreshAdmin("Saque em processamento. Confira a titularidade antes de realizar o Pix.");
      } catch (error) { toast(error.message, true); button.disabled = false; }
    });
  }
  for (const form of app.querySelectorAll("[data-withdrawal-approve-form], [data-withdrawal-reject-form]")) {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const approve = form.hasAttribute("data-withdrawal-approve-form");
      const id = form.dataset.withdrawalApproveForm || form.dataset.withdrawalRejectForm;
      const values = Object.fromEntries(new FormData(form).entries());
      if (approve) values.confirmedPaid = form.elements.confirmedPaid.checked;
      else values.confirmedNotPaid = form.elements.confirmedNotPaid.checked;
      const button = form.querySelector('button[type="submit"]');
      if (button.disabled) return;
      button.disabled = true;
      try {
        await api(`/api/admin/wallet-withdrawals/${id}/${approve ? "approve" : "reject"}`, {method: "POST", body: JSON.stringify(values)});
        await refreshAdmin(approve ? "Saque registrado como pago." : "Saque recusado; o valor voltou ao saldo disponível.");
      } catch (error) { toast(error.message, true); button.disabled = false; }
    });
  }
  app.querySelector("#admin-wallet-credit-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const values = Object.fromEntries(new FormData(form).entries());
    values.userId = Number(values.userId);
    const submitButton = form.querySelector('button[type="submit"]');
    if (submitButton?.disabled) return;
    const fingerprint = JSON.stringify(values);
    if (state.manualCreditAttempt?.fingerprint !== fingerprint) {
      state.manualCreditAttempt = {fingerprint, key: crypto.randomUUID()};
    }
    values.referenceKey = state.manualCreditAttempt.key;
    if (submitButton) submitButton.disabled = true;
    try {
      await api("/api/admin/wallet-credit", { method: "POST", body: JSON.stringify(values) });
      state.manualCreditAttempt = null;
      await refreshAdmin("Crédito adicionado à carteira.");
    } catch (error) { toast(error.message, true); if (submitButton) submitButton.disabled = false; }
  });
  for (const button of app.querySelectorAll("[data-wallet-approve], [data-wallet-reject]")) {
    button.addEventListener("click", async () => {
      const approve = button.hasAttribute("data-wallet-approve");
      const id = button.dataset.walletApprove || button.dataset.walletReject;
      if (button.disabled) return;
      const paymentReference = approve ? window.prompt("Confira o recebimento e o valor no seu extrato bancário. Informe o identificador único (E2E) do Pix recebido:") : null;
      if (approve && (!paymentReference || !window.confirm("Você confirma que este Pix foi recebido e corresponde ao valor desta solicitação?"))) return;
      button.disabled = true;
      try {
        await api(`/api/admin/wallet-deposits/${id}/${approve ? "approve" : "reject"}`, {
          method: "POST", body: JSON.stringify(approve ? {paymentReference, confirmedReceived:true} : {}),
        });
        await refreshAdmin(approve ? "Depósito aprovado e saldo creditado." : "Solicitação de depósito recusada.");
      } catch (error) { toast(error.message, true); button.disabled = false; }
    });
  }
  const pixForm = app.querySelector("#admin-pix-form");
  pixForm?.querySelector('[name="qrImage"]')?.addEventListener("change", (event) => {
    if (event.currentTarget.files.length) {
      const removeCheckbox = pixForm.querySelector('[name="removeQr"]');
      if (removeCheckbox) removeCheckbox.checked = false;
    }
  });
  pixForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const qrFile = form.elements.qrImage.files[0];
    const removeQr = form.elements.removeQr?.checked || false;
    const payload = {
      pixKey: String(new FormData(form).get("pixKey") || ""),
    };
    if (qrFile) {
      if (!["image/png", "image/jpeg", "image/webp"].includes(qrFile.type)) {
        toast("Selecione uma imagem PNG, JPG ou WebP.", true);
        return;
      }
      if (qrFile.size > 512_000) {
        toast("A imagem do QR Code deve ter no máximo 500 KB.", true);
        return;
      }
      try {
        payload.qrImageData = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.addEventListener("load", () => {
            if (typeof reader.result === "string") resolve(reader.result);
            else reject(new Error("Não foi possível ler a imagem selecionada."));
          });
          reader.addEventListener("error", () => reject(new Error("Falha ao ler a imagem selecionada.")));
          reader.readAsDataURL(qrFile);
        });
      } catch (error) {
        toast(error.message, true);
        return;
      }
    } else if (removeQr) {
      payload.qrImageData = "";
    }
    try {
      await api("/api/admin/payment-settings", {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      await refreshAdmin("Dados Pix atualizados.");
    } catch (error) {
      toast(error.message, true);
    }
  });
  app.querySelectorAll("[data-admin-search]").forEach((form) => form.addEventListener("submit", (event) => {
    event.preventDefault();
    const type = form.dataset.adminSearch;
    state.adminLists[type].query = String(new FormData(form).get("query") || "");
    state.adminLists[type].page = 1;
    renderApp();
  }));
  app.querySelectorAll("[data-admin-page]").forEach((button) => button.addEventListener("click", () => {
    const type = button.dataset.adminPage;
    state.adminLists[type].page = Number(button.dataset.page);
    renderApp();
  }));

  app.querySelector("#admin-competition-filter")?.addEventListener("change", (event) => {
    state.selectedAdminCompetition = event.currentTarget.value;
    state.selectedAdminRound = null;
    state.adminLists.members.page = 1;
    renderApp();
  });
  const roundSelect = app.querySelector("#admin-round-select");
  roundSelect?.addEventListener("change", () => {
    const id = Number(roundSelect.value);
    const selection = adminRoundSelection(adminSeasonView());
    if (!selection.orderedFilteredRounds.some(round => round.id === id)) return;
    state.selectedAdminRound = id;
    state.adminLists.members.page = 1;
    renderApp();
  });

  app.querySelector("#admin-create-team-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/api/admin/teams", {
        method: "POST",
        body: JSON.stringify(values),
      });
      await refreshAdmin("Time adicionado.");
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelector("#admin-create-tournament-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/api/admin/tournaments", {
        method: "POST",
        body: JSON.stringify(values),
      });
      await refreshAdmin("Torneio adicionado.");
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelector("#admin-create-competition-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      const result = await api("/api/admin/competitions", {
        method: "POST",
        body: JSON.stringify({
          name: values.name,
          season: values.season,
          roundCount: Number(values.roundCount),
          entryFeeCents: Math.round(Number(values.entryFee) * 100),
          payoutPercentages: values.payoutPercentages.split(",").map((item) => Number(item.trim())),
          logoDataUrl: await readPoolLogo(event.currentTarget.querySelector("input[name=logo]")?.files?.[0]),
        }),
      });
      await refreshAdmin("Campeonato criado.", { competitionId: result.id, season: extractCatalogYear(values.season) || currentUserSeason() });
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelector("#admin-payout-settings-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api("/api/admin/payout-settings", {
        method: "POST",
        body: JSON.stringify({
          weeklyPayoutPercentages: values.payoutPercentages.split(",").map((item) => Number(item.trim())),
        }),
      });
      await refreshAdmin("Distribuição semanal salva para as próximas rodadas.");
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelectorAll("[data-finish-competition]").forEach((button) => button.addEventListener("click", async () => {
    const competition = (state.adminData.competitions || []).find(
      (item) => item.id === Number(button.dataset.finishCompetition),
    );
    if (!competition || !window.confirm(`Encerrar ${competition.name} ${competition.season}? Confira os resultados oficiais. Ao confirmar, os prêmios e a comissão serão creditados nas carteiras de forma definitiva.`)) return;
    button.disabled = true;
    try {
      const result = await api(`/api/admin/competitions/${competition.id}`, {
        method: "PUT",
        body: JSON.stringify({ status: "finished" }),
      });
      await refreshAdminSettlement(result, "Temporada encerrada.");
    } catch (error) {
      toast(error.message, true);
      button.disabled = false;
    }
  }));
  app.querySelectorAll("[data-delete-competition]").forEach((button) => button.addEventListener("click", async () => {
    const competition = (state.adminData.competitions || []).find(
      (item) => item.id === Number(button.dataset.deleteCompetition),
    );
    if (!competition || !window.confirm(`Excluir o campeonato ${competition.name} ${competition.season}?`)) return;
    try {
      await api(`/api/admin/competitions/${competition.id}`, { method: "DELETE" });
      await refreshAdmin("Campeonato excluído.");
    } catch (error) {
      toast(error.message, true);
    }
  }));
  app.querySelectorAll("[data-competition-payment]").forEach((checkbox) => checkbox.addEventListener("change", async () => {
    const [competitionId, participantId] = checkbox.dataset.competitionPayment.split(":").map(Number);
    try {
      await api(`/api/admin/competitions/${competitionId}/participants/${participantId}`, {
        method: "PUT",
        body: JSON.stringify({ paid: checkbox.checked }),
      });
      await refreshAdmin("Inscrição da temporada atualizada.");
    } catch (error) {
      checkbox.checked = !checkbox.checked;
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-tournament-form]").forEach((form) => form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api(`/api/admin/tournaments/${form.dataset.tournamentForm}`, {
        method: "PUT",
        body: JSON.stringify(values),
      });
      await refreshAdmin("Torneio atualizado.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-delete-tournament]").forEach((button) => button.addEventListener("click", async () => {
    if (!window.confirm("Excluir este torneio? As partidas associadas permanecerão sem torneio.")) return;
    try {
      await api(`/api/admin/tournaments/${button.dataset.deleteTournament}`, { method: "DELETE" });
      await refreshAdmin("Torneio excluído.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-team-form]").forEach((form) => form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form).entries());
    try {
      await api(`/api/admin/teams/${form.dataset.teamForm}`, {
        method: "PUT",
        body: JSON.stringify(values),
      });
      await refreshAdmin("Time atualizado.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-delete-team]").forEach((button) => button.addEventListener("click", async () => {
    if (!window.confirm("Excluir este time do catálogo? Cadastros e resultados antigos conservarão o nome.")) return;
    try {
      await api(`/api/admin/teams/${button.dataset.deleteTeam}`, { method: "DELETE" });
      await refreshAdmin("Time excluído do catálogo.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelector("#admin-create-round-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      const result = await api("/api/admin/rounds", {
        method: "POST",
        body: JSON.stringify({
          name: values.name,
          dateRange: values.dateRange,
          prizeCents: Math.round(Number(values.prize) * 100),
          competitionId: values.competitionId ? Number(values.competitionId) : null,
          competitionRoundNumber: values.competitionId
            ? Number(values.competitionRoundNumber)
            : null,
          logoDataUrl: await readPoolLogo(event.currentTarget.querySelector("input[name=logo]")?.files?.[0]),
        }),
      });
      await refreshAdmin("Nova rodada criada.", { roundId: result.id, season: values.competitionId ? adminSeasonView().selected : extractCatalogYear(values.dateRange) || extractCatalogYear(values.name) || currentUserSeason() });
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelector("#admin-round-competition-select")?.addEventListener("change", (event) => {
    const selectedCompetition = adminSeasonView().competitions.find(
      (item) => item.id === Number(event.currentTarget.value),
    );
    const roundNumber = app.querySelector("#admin-round-number");
    const feeField = app.querySelector("#admin-round-fee-field");
    const feeInput = feeField?.querySelector("input");
    const feeNote = app.querySelector("#admin-round-fee-note");
    if (feeField && feeInput && feeNote) {
      feeField.hidden = Boolean(selectedCompetition);
      feeInput.required = !selectedCompetition;
      feeNote.hidden = !selectedCompetition;
    }
    if (!roundNumber) return;
    if (selectedCompetition) {
      roundNumber.value = String(selectedCompetition.createdRounds + 1);
      roundNumber.required = true;
    } else {
      roundNumber.value = "";
      roundNumber.required = false;
    }
  });

  app.querySelector("#admin-round-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    const selectedRound = state.adminData.rounds.find(
      (round) => round.id === state.selectedAdminRound,
    );
    if (!selectedRound || selectedRound.settlementLocked) return;
    const closing = selectedRound.status === "active" && values.status === "finished";
    if (closing && !window.confirm(selectedRound.competitionId
      ? "Encerrar esta rodada? A premiação da temporada será distribuída somente ao encerrar o campeonato completo."
      : "Encerrar definitivamente este bolão? Confira os resultados oficiais. Os prêmios e a comissão serão creditados nas carteiras.")) return;
    const button = event.currentTarget.querySelector('button[type="submit"]');
    if (button) button.disabled = true;
    try {
      const result = await api(`/api/admin/rounds/${state.selectedAdminRound}`, {
        method: "PUT",
        body: JSON.stringify({
          name: values.name,
          dateRange: values.dateRange,
          prizeCents: selectedRound?.competitionId
            ? 0
            : Math.round(Number(values.prize) * 100),
          status: values.status,
        }),
      });
      await refreshAdminSettlement(result, closing ? "Rodada encerrada." : "Rodada atualizada.");
    } catch (error) {
      toast(error.message, true);
    } finally {
      if (button?.isConnected) button.disabled = false;
    }
  });

  app.querySelector("[data-delete-round]")?.addEventListener("click", async (event) => {
    const button = event.currentTarget;
    if (!window.confirm("Excluir esta rodada, suas partidas, palpites e pagamentos? Esta ação não pode ser desfeita.")) return;
    try {
      await api(`/api/admin/rounds/${button.dataset.deleteRound}`, { method: "DELETE" });
      state.selectedAdminRound = null;
      await refreshAdmin("Rodada excluída.");
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelector("#admin-match-form")?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(event.currentTarget).entries());
    try {
      await api(`/api/admin/rounds/${state.selectedAdminRound}/matches`, {
        method: "POST",
        body: JSON.stringify({
          ...values,
          tournamentId: Number(values.tournamentId),
          startsAt: new Date(values.startsAt).toISOString(),
        }),
      });
      await refreshAdmin("Partida adicionada.");
    } catch (error) {
      toast(error.message, true);
    }
  });

  app.querySelectorAll("[data-match-form]").forEach((form) => form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(new FormData(form).entries());
    const homeResult = values.homeResult === "" ? null : Number(values.homeResult);
    const awayResult = values.awayResult === "" ? null : Number(values.awayResult);
    const payload = {
      home: values.home,
      away: values.away,
      tournamentId: values.tournamentId === "" ? null : Number(values.tournamentId),
      startsAt: new Date(values.startsAt).toISOString(),
      homeResult,
      awayResult,
      cancelled: values.cancelled === "on",
    };
    try {
      await api(`/api/admin/matches/${form.dataset.matchForm}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      await refreshAdmin(values.cancelled === "on" ? "Partida anulada e removida da pontuação." : "Partida e resultado atualizados.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-delete-match]").forEach((button) => button.addEventListener("click", async () => {
    if (!window.confirm("Excluir esta partida e os palpites associados?")) return;
    try {
      await api(`/api/admin/matches/${button.dataset.deleteMatch}`, { method: "DELETE" });
      await refreshAdmin("Partida excluída.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-payment]").forEach((checkbox) => checkbox.addEventListener("change", async () => {
    try {
      await api(`/api/admin/payments/${state.selectedAdminRound}/${checkbox.dataset.payment}`, {
        method: "PUT",
        body: JSON.stringify({ paid: checkbox.checked }),
      });
      await refreshAdmin("Pagamento atualizado.");
    } catch (error) {
      checkbox.checked = !checkbox.checked;
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-payout]").forEach((checkbox) => checkbox.addEventListener("change", async () => {
    try {
      await api(`/api/admin/payouts/${checkbox.dataset.payoutRound}/${checkbox.dataset.payout}`, {
        method: "PUT",
        body: JSON.stringify({ paid: checkbox.checked }),
      });
      await refreshAdmin(checkbox.checked ? "Prêmio creditado na carteira do participante." : "Crédito do prêmio removido da carteira.");
    } catch (error) {
      checkbox.checked = !checkbox.checked;
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-block-member]").forEach((button) => button.addEventListener("click", async () => {
    const blocked = button.dataset.blocked !== "true";
    try {
      await api(`/api/admin/members/${button.dataset.blockMember}`, {
        method: "PUT",
        body: JSON.stringify({ blocked }),
      });
      await refreshAdmin(blocked ? "Participante bloqueado." : "Participante desbloqueado.");
    } catch (error) {
      toast(error.message, true);
    }
  }));

  app.querySelectorAll("[data-delete-member]").forEach((button) => button.addEventListener("click", async () => {
    if (!window.confirm("Excluir este participante e todos os palpites e pagamentos associados? Esta ação não pode ser desfeita.")) return;
    try {
      await api(`/api/admin/members/${button.dataset.deleteMember}`, { method: "DELETE" });
      await refreshAdmin("Participante excluído.");
    } catch (error) {
      toast(error.message, true);
    }
  }));
}

function clearAuthenticatedState() {
  window.futscoresPush?.onLogout();
  stopStateSync();
  resetSupport();
  shownWalletActivityIds.clear();
  shownMatchReminderIds.clear();
  state.withdrawalRequestKey = null;
  state.withdrawalSubmitting = false;
  state.walletNeedsRefresh = false;
  state.user = null;
  state.data = null;
  state.catalogSeason = null;
  state.rankingSeason = null;
  state.historySeason = null;
  state.profileHistory = null;
  state.historyLoadedAt = 0;
  historyLoadSerial++;
  catalogLoadSerial++;
  state.publicFilter = "active";
  state.adminData = null;
  resetAdminSeason();
  state.adminSection = "overview";
  state.walletData = null;
  state.accountData = null;
  state.accountSection = "overview";
  state.agendaFilter = "all";
  state.accountPoolFilter = "active";
  state.loggedDetail = false;
  state.publicDetail = null;
  state.pixPayment = null;
  state.selectedPoolRoundId = null;
  state.manualCreditAttempt = null;
  state.rankingKind = null;
  clearRankingSelection();
  state.pendingRender = false;
  state.tab = "picks";
  state.poolSection = "picks";
  state.selectedMember = null;
  state.compareOpen = false;
  adminLoadSerial++;
  state.recoveryMode = null;
  state.recoveryToken = null;
  state.recoveryEmail = "";
  state.recoveryNotice = "";
  state.authNotice = "";
  state.register = false;
  state.securitySubmitting = false;
}

async function logout() {
  try {
    await api("/api/logout", { method: "POST", body: "{}" });
    clearAuthenticatedState();
    renderAuth();
  } catch (error) {
    toast(error.message, true);
  }
}

function consumePasswordResetLink() {
  const verifyPrefix = "#confirmar-email=";
  const resetPrefix = "#redefinir-senha=";
  const verifying = window.location?.hash?.startsWith(verifyPrefix);
  if (verifying || window.location?.hash?.startsWith(resetPrefix)) {
    const token = window.location.hash.slice((verifying ? verifyPrefix : resetPrefix).length);
    clearAuthenticatedState();
    state.recoveryToken = /^[A-Za-z0-9_-]{43}$/.test(token) ? token : "";
    state.recoveryMode = verifying ? "verify-link" : "reset";
    if (!state.recoveryToken) state.recoveryNotice = "Link inválido. Solicite um novo link.";
    // The secret stays only in memory; never send it in a GET query or preserve it in history.
    window.history?.replaceState(null, "", window.location.pathname + window.location.search);
    renderAuth();
    return true;
  }
  return false;
}

async function start() {
  if (consumePasswordResetLink()) return;
  try {
    const initialData = await fetchUserState(null, true);
    if (state.recoveryMode) return;
    state.data = initialData;
    state.teams = state.data.teams || [];
    state.user = state.data.user;
    shownWalletActivityIds.clear();
    observeWalletActivity(state.data.walletActivity || [], true);
    if (state.user.role === "admin") {
      state.adminData = await fetchAdminData();
      state.tab = "admin";
    } else {
      await openInitialPlayerCatalog();
    }
    if (!state.recoveryMode) renderApp();
  } catch (error) {
    if (state.recoveryMode) return;
    try {
      const [catalog, teams] = await Promise.all([fetchCatalog(null), api("/api/teams")]);
      if (state.recoveryMode) return;
      state.publicCatalog = catalog;
      state.teams = teams.teams || [];
      state.user = null;
      state.data = null;
      state.profileHistory = null;
      state.historyLoadedAt = 0;
      renderPublicHome();
    } catch (catalogError) {
      if (state.recoveryMode) return;
      if (error.message !== "Entre na sua conta para continuar.") toast(catalogError.message, true);
      renderAuth();
    }
  }
}

window.addEventListener("hashchange", consumePasswordResetLink);
window.addEventListener("focus", () => {
  void syncUserState(); void pollSupport();
  if (!state.user && app?.querySelector("[data-public-podium-slot]")) refreshPublicPodium();
});
window.addEventListener("online", () => {
  if (state.user) { void syncUserState(true); void pollSupport(true); }
  else if (app?.querySelector("[data-public-podium-slot]")) refreshPublicPodium();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") { syncUserState(); void pollSupport(); }
});

start();
