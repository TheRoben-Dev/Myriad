import { invoke } from "@tauri-apps/api/core";
import type { Document } from "./exporting";

export type Settings = {
  theme: "system" | "light" | "dark";
  language: "system" | "en" | "sv";
  /** Minutes without use before the model leaves memory. 0 means never. */
  idle_minutes: number;
  network: "offline" | "ask" | "automatic";
  search: "searxng" | "brave" | null;
  searxng_url: string | null;
  /** The address is on this computer or the home network, and the user has allowed that. */
  searxng_local: boolean;
  /** Which services have a key. Only the backend changes this. */
  keys_saved: string[];
  /** Also only changed in its own place. */
  custom: { id: string; name: string; url: string }[];
  /** What Myriad may use from the user's finished goals. */
  learn: Learned[];
};
export const LEARNED = ["ranges", "rates", "lessons"] as const;
export type Learned = (typeof LEARNED)[number];

/** One value in the answer of an address, and the way to it. */
export type Leaf = { path: (string | number)[]; value: string | number };
/** A source of the user's own. The path is chosen from what it answers. */
export type NewSource = {
  name: string;
  url: string;
  path?: Leaf["path"];
  unit: string | null;
  key_in: "header" | "address" | null;
  header: string;
  key: string | null;
  local: boolean;
};

/** A service that Myriad can get live data from. */
export type LiveSource = {
  name: string;
  kind: "search" | "page" | "rate" | "weather" | "statistic" | "custom";
  needs_key: boolean;
  fresh_seconds: number;
  may_store: boolean;
  attribution: string;
  terms_url: string | null;
};

export type Stage =
  | "new"
  | "understood"
  | "interview"
  | "ready"
  | "lookups"
  | "blocked"
  | "planned"
  | "declined"
  | "support";

export type VerdictCode =
  | "feasible"
  | "with_changes"
  | "unrealistic"
  | "impossible"
  | "undetermined"
  | "recommended";

export type Project = {
  id: string;
  goal: string;
  created_at: string;
  updated_at: string;
  stage: Stage;
  verdict: VerdictCode | null;
  /** A watched value has reached its limit, and waits for the user. */
  flagged: boolean;
  /** How far the user has come with the plan they follow. */
  track: { done: number; steps: number; due: boolean; result: Result | null } | null;
};

export type Result = "reached" | "partly" | "missed" | "dropped";
export type Outcome = {
  result: Result;
  ended: string;
  cost: number | null;
  /** The risks that came true, numbered from 1. */
  happened: number[];
  surprises: string[];
  /** Whether Myriad may learn from it. */
  counts: boolean;
};
/** What was predicted beside what happened. */
export type Measured = { predicted: Range; actual: number; inside: boolean };
export type Review = { days: Measured | null; cost: Measured | null; on_time: boolean | null };
/** The plan that the user follows. */
export type Track = {
  version: number;
  way: number;
  started: string;
  /** The day each step was finished, by its number. */
  done: Record<string, string>;
  outcome: Outcome | null;
  title: string;
  steps: number;
  /** It is time to ask how it went. */
  due: boolean;
  review: Review | null;
};

type Counted<K extends string> = Record<Level, { total: number } & Record<K, number>>;
export type History = {
  calibration: {
    goals: number;
    /** How many goals it takes before any of this says something. */
    needed: number;
    days: { total: number; inside: number };
    cost: { total: number; inside: number };
    risks: Counted<"happened">;
    chances: Counted<"kept">;
  };
  goals: {
    id: string;
    goal: string;
    currency: string | null;
    choosing: boolean;
    outcome: Outcome;
    review: Review;
  }[];
};

export type Understanding = {
  target: string;
  success: string[];
  constraints: string[];
  /** Only for a choice between things. */
  options: string[];
  matters: string[];
  reader: number;
  deadline: string | null;
  currency: string | null;
  stakes: string[];
};

export type Fact = {
  number: number;
  source: "goal" | "answer" | "file" | "web";
  /** unsure: found in a file, and waits for the user. unused: another value was chosen. */
  status: "asked" | "known" | "unknown" | "unsure" | "unused";
  label: string;
  /** A few words for a question. Missing in older goals. */
  name?: string | null;
  why: string | null;
  input: "choice" | "number" | "date" | "text" | "file";
  options: string[];
  unit: string | null;
  value: string | number | null;
  evidence: Evidence | null;
  conflicts_with: number | null;
  /** Why another one was picked. Only for facts that are not used. */
  left_out?: "own_words" | "own_file" | "official" | "clearer" | "newer" | "first" | "unsure" | "you" | null;
};

export type Evidence = {
  file_id: string;
  file: string;
  place: "page" | "section" | "sheet" | "text" | "image" | "table" | "rate" | "weather" | "statistic" | "custom";
  where: string;
  quote: string | null;
  sql: string | null;
  /** In plain words. Missing for facts from before these were added. */
  how?: string | null;
  doubt?: string | null;
  scanned: boolean;
  file_changed_at: string;
  found_at: string;
  /** For facts from the web. `file` is then the name of the website. */
  online?: {
    url: string;
    title: string;
    observed: string | null;
    fetched_at: string;
    old_after: string;
    /** Missing for facts from before these were added. */
    key?: string | null;
    span?: "month" | "quarter" | "half" | "year" | null;
    days?: WeatherDay[];
  } | null;
};

/** In °C, mm, percent and m/s. */
export type WeatherDay = {
  day: string;
  low: number;
  high: number;
  rain: number | null;
  rain_chance: number | null;
  wind: number | null;
};

export type Metric = "value" | "low" | "high" | "rain" | "wind";
/** A value that Myriad asks for again while the app is open. */
export type Watch = {
  id: string;
  state: "watching" | "crossed" | "kept" | "ended";
  label: string;
  unit: string | null;
  metric: Metric;
  side: "above" | "below";
  threshold: number;
  value: number;
  /** What the plan was made with. */
  planned: number;
  checked_at: string;
  error: string | null;
};

/** Something to look up online, and what was sent for it. */
export type Lookup = {
  number: number;
  kind: "search" | "page" | "rate" | "weather" | "statistic" | "custom";
  status: "proposed" | "approved" | "skipped" | "done" | "failed";
  query: string | null;
  url: string | null;
  base: string | null;
  quote: string | null;
  place: string | null;
  custom: string | null;
  /** What a statistic or a source of the user's own is called. */
  name: string | null;
  reason: string | null;
  /** The same as in the fact it gave. */
  key: string | null;
  /** How many seconds there are between checks when it is watched. */
  every: number | null;
  sent: { url: string; at: string; cached: boolean; error: string | null }[];
  found: number;
  error: string | null;
  /** Exactly what would be sent. Only as long as it has not been. */
  request: { url: string; host: string } | null;
};
export type LookupChoice = { number: number; approve: boolean; query: string | null };

export type UserFile = {
  id: string;
  name: string;
  status: "reading" | "ready" | "failed";
  error: string | null;
  tables: { name: string; rows: number }[];
  notes: ("cut" | "scanned")[];
  searched: { parts: number; read: number } | null;
};

/** What the user says about a value from a file. */
export type Decision = { number: number; choice: "use" | "both" | "skip" };

/** Where a number or a likelihood comes from. */
export type Source = "calculated" | "data" | "base_rate" | "estimate";
export type Range = {
  low: number;
  high: number;
  typical: number;
  source: Source;
  /** The share of simulated outcomes between low and high. Missing in older plans. */
  coverage?: number | null;
};
export type Level = "low" | "medium" | "high";
export type Reason = { code: string; values: Record<string, number | string>; text: string | null };

export type Verdict = {
  code: VerdictCode;
  choice: string | null;
  source: Source;
  reasons: Reason[];
  change: Reason | null;
  missing: string[];
};

export type Check = {
  name: string;
  needed: number;
  available: number;
  needed_formula: string;
  available_formula: string;
  unit: string;
  met: boolean;
};

/** How often something happens to others, from a publication. Shares are from 0 to 1. */
export type BaseRate = {
  what: string;
  low: number;
  high: number;
  population: string;
  period: string;
  fit: "close" | "partly";
  difference: string;
  name: string;
  url: string | null;
  published: string | null;
  quote: string | null;
  /** It counts those for whom it did not happen. */
  opposite: boolean;
};

export type Chance = {
  low: number;
  middle: number;
  high: number;
  level_low: Level;
  level_high: Level;
  source: Source;
  counts: ("time" | "budget" | "stops")[];
};

/** Something uncertain that moves the total a lot, from `low` to `high`. */
export type Driver = {
  kind: "step_days" | "step_cost" | "risk";
  number: number;
  moves: "days" | "cost" | "stops" | "late";
  low: number;
  high: number;
};

export type Risk = {
  description: string;
  cause: string;
  affects: string;
  step: number | null;
  likelihood: Level;
  impact: Level;
  warning_sign: string;
  prevention: string;
  fallback: string;
  reversible: "yes" | "partly" | "no";
  /** The earlier goal that it was learned from. */
  lesson?: { goal: string; text: string } | null;
  /** What it does to the plan. Missing in older plans. */
  effect?: {
    stops: boolean;
    days: Range | null;
    cost: Range | null;
    chance: { low: number; high: number; source: Source; rate: BaseRate | null };
    same_cause_as: number | null;
  } | null;
};

/** One way to reach the goal. The fields that can be missing are not in older plans. */
export type Way = {
  title: string;
  approach: string;
  best_if?: string | null;
  steps: {
    action: string;
    reason: string;
    owner: string;
    after: number[];
    days: Range;
    cost: Range;
    pays_for: string | null;
    done_when: string;
    assumptions: string[];
    /** Another seller asks less for the same thing. */
    dearer?: { seller: string; price: number; other: string; other_price: number } | null;
  }[];
  total_days: Range;
  total_cost: Range;
  chance?: Chance | null;
  drivers?: Driver[];
  risks: Risk[];
  side_effects: { description: string; effect: "good" | "bad"; affects: string }[];
  assumptions: string[];
  /** What the user's own history has changed, and the ranges as they were without it. */
  corrections?: Correction[];
  plain_days?: Range | null;
  plain_cost?: Range | null;
};

/** How the user's earlier goals move a new range. */
export type Correction = {
  what: "days" | "cost";
  factor: number;
  usual: number;
  goals: { id: string; goal: string; planned: number; actual: number }[];
  tested: number;
  closer: number;
  state: "used" | "too_few" | "no_better" | "as_planned";
};
/** How many of the user's own similar goals were reached. */
export type OwnRate = {
  reached: number;
  total: number;
  low: number;
  high: number;
  goals: string[];
  enough: boolean;
};

/** Where the user's own numbers are heading if nothing changes. */
export type Forecast = {
  key: string;
  label: string;
  unit: string;
  file: string;
  table: string;
  date_column: string;
  value_column: string;
  only: string[];
  rows: "all" | "in" | "out";
  each_period: "sum" | "average" | "last" | "count";
  /** The number at the deadline, or everything added up until then. */
  counts: "level" | "total";
  period: "day" | "week" | "month" | "year";
  state: "chance" | "range" | "unreliable" | "too_short" | "gaps";
  periods: number;
  history: { start: string; value: number }[];
  ahead: { start: string; low: number; middle: number; high: number }[];
  until: string | null;
  /** False if the deadline is further away than can be tested. */
  has_deadline: boolean;
  whole_way: boolean;
  aim: number | null;
  direction: "at_least" | "at_most" | null;
  so_far: number | null;
  chance: { low: number; middle: number; high: number } | null;
  method: string | null;
  error: number | null;
  simple_method: string | null;
  simple_error: number | null;
  tried: string[];
  tests: number;
  inside: number;
  ranged: number;
};

/** The recommended way, with the verdict on the goal and the other ways. */
export type Plan = Way & {
  verdict: Verdict;
  summary: string | null;
  urgent_safety: string | null;
  days_left: number | null;
  budget: number | null;
  checks: Check[];
  options: { option: string; good: string[]; bad: string[] }[];
  amounts: { name: string; value: number; unit: string; formula: string }[];
  /** What an option gives or costs, against a target or a limit. Missing in older plans. */
  comparisons?: {
    option: string;
    name: string;
    value: number;
    wanted: number;
    kind: "at_least" | "at_most";
    unit: string;
    met: boolean;
  }[];
  others?: Way[];
  picked_for?: ("likelier" | "less_lasting" | "cheaper" | "faster" | "close")[];
  do_nothing?: string | null;
  rates?: BaseRate[];
  own_rate?: OwnRate | null;
  forecasts?: Forecast[];
  simulation?: { runs: number; seed: number } | null;
  understanding: Understanding;
  facts: Fact[];
};

export type SavedPlan = { version: number; model_id: string; created_at: string; plan: Plan };
export type JobKind = "understand" | "questions" | "plan";

export type ProjectDetail = {
  id: string;
  goal: string;
  stage: Stage;
  understanding: Understanding | null;
  /** Read by an older version that did not know choices. */
  outdated: boolean;
  facts: Fact[];
  files: UserFile[];
  lookups: Lookup[];
  watches: Watch[];
  online: { mode: Settings["network"]; search: string | null; custom: { id: string; name: string }[] };
  job: {
    kind: JobKind;
    state: "running" | "stopping" | "failed";
    steps: string[];
    step: string;
    /** Which plan of how many, when there are several. */
    part: [number, number] | null;
    loading: boolean;
    error: Problem | null;
  } | null;
  blocker: Verdict | null;
  blocker_checks: Check[];
  versions: { version: number; verdict: VerdictCode; created_at: string }[];
  latest: SavedPlan | null;
  /** Forecasts that the user has said are not about the goal. */
  not_forecast: string[];
  track: Track | null;
};

export type GivenAnswer = { number: number; value: string | number | null };

export type Hardware = {
  os: string;
  os_version: string;
  arch: string;
  cpu: string | null;
  cpu_cores: number | null;
  memory_total: number;
  memory_available: number;
  gpu: {
    name: string;
    cores: number | null;
    backend: string | null;
    unified_memory: boolean;
  } | null;
  disk_total: number;
  disk_free: number;
};

export type Health = {
  status: string;
  database_version: number;
  data_dir: string;
  leftovers_stopped: number;
};

/** A problem with a code that has a translated text. */
export type Problem = {
  code: string;
  detail: string;
  values: { needed?: number; free?: number; suggestion?: string | null };
};

export type ModelState =
  | "not_installed"
  | "downloading"
  | "paused"
  | "verifying"
  | "error"
  | "ready"
  | "missing"
  | "loading"
  | "loaded"
  | "unloading";

export type Model = {
  id: string;
  name: string;
  size: number;
  context_limit: number | null;
  state: ModelState;
  progress: { done: number; speed: number | null; seconds_left: number | null } | null;
  error: Problem | null;
  path: string | null;
} & (
  | {
      source: "catalog";
      repo: string;
      license: string;
      license_url: string;
      memory_mib: number;
      min_memory_gb: number;
      vision: boolean;
      tested: "loaded" | "header";
      fits: boolean;
    }
  | { source: "import" }
  /** Makes forecasts, and is never talked to. */
  | { source: "forecaster"; repo: string; license: string; license_url: string }
);

export type Notice = { code: string; from?: number; to?: number | null };

export type Models = {
  models: Model[];
  forecaster: Model | null;
  runtime: {
    state: "unloaded" | "loading" | "loaded" | "unloading" | "error";
    model_id: string | null;
    context: number | null;
    used_mib: number | null;
    need_mib: number | null;
    busy: boolean;
    tight: boolean;
    unload_in_seconds: number | null;
    notices: Notice[];
    error: Problem | null;
  };
  recommended: string | null;
  memory_total: number;
  folder: string;
  folder_is_default: boolean;
  folder_free: number | null;
  folder_used: number;
};

export type TestResult = { text: string; tokens: number; tokens_per_second: number | null };

export class RequestProblem extends Error {
  constructor(readonly problem: Problem) {
    super(problem.code);
  }
}

/** What the shell reports when the backend cannot start. */
export type StartError = { code: string; detail: string; log: string };

type Connection = { url: string; token: string };

export function isStartError(error: unknown): error is StartError {
  return typeof error === "object" && error !== null && "code" in error && "log" in error;
}

let connection: Promise<Connection> | null = null;

/** The shell starts the backend if needed and returns its address. */
function connect(): Promise<Connection> {
  connection ??= invoke<Connection>("connect").catch((error) => {
    connection = null;
    throw error;
  });
  return connection;
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  const send = async () => {
    const { url, token } = await connect();
    return fetch(url + path, {
      method,
      headers: {
        Authorization: `Bearer ${token}`,
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  };
  let response: Response;
  try {
    response = await send();
  } catch (error) {
    // The backend may have stopped. Ask the shell for a new one, then try once more.
    // A POST is not repeated, because the first attempt may have been saved.
    if (isStartError(error)) throw error;
    connection = null;
    if (method === "POST") throw error;
    response = await send();
  }
  if (response.status === 409) throw new RequestProblem((await response.json()).error);
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status}`);
  const text = await response.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

export const api = {
  health: () => request<Health>("GET", "/health"),
  hardware: () => request<Hardware>("GET", "/hardware"),
  settings: () => request<Settings>("GET", "/settings"),
  saveSettings: (settings: Settings) => request<Settings>("PUT", "/settings", settings),
  projects: () => request<Project[]>("GET", "/projects"),
  createProject: (goal: string) => request<Project>("POST", "/projects", { goal }),
  deleteProject: (id: string) => request<void>("DELETE", `/projects/${id}`),
  project: (id: string) => request<ProjectDetail>("GET", `/projects/${id}`),
  run: (
    id: string,
    kind: JobKind,
    language: string,
    more: { goOn?: boolean; lookUp?: "yes" | "again" | "no" } = {},
  ) =>
    request<void>("POST", `/projects/${id}/run`, {
      kind,
      language,
      go_on: more.goOn ?? false,
      look_up: more.lookUp ?? "yes",
    }),
  saveLookups: (id: string, choices: LookupChoice[]) =>
    request<void>("PUT", `/projects/${id}/lookups`, choices),
  leaveOutForecast: (id: string, key: string, leave_out: boolean) =>
    request<void>("PUT", `/projects/${id}/forecasts`, { key, leave_out }),
  addLink: (id: string, url: string) => request<void>("POST", `/projects/${id}/links`, { url }),
  removeLookup: (id: string, number: number) =>
    request<void>("DELETE", `/projects/${id}/lookups/${number}`),
  addOwnSource: (id: string, custom: string) =>
    request<void>("POST", `/projects/${id}/sources`, { custom }),
  addWatch: (id: string, watch: { fact: number; metric: Metric; side: Watch["side"]; threshold: number }) =>
    request<void>("POST", `/projects/${id}/watches`, watch),
  removeWatch: (id: string, watch: string) =>
    request<void>("DELETE", `/projects/${id}/watches/${watch}`),
  checkWatch: (id: string, watch: string) =>
    request<Watch>("POST", `/projects/${id}/watches/${watch}/check`),
  useWatched: (id: string, language: string) =>
    request<void>("POST", `/projects/${id}/watches/use`, { language }),
  keepPlan: (id: string) => request<void>("POST", `/projects/${id}/watches/keep`),
  lookAtSource: (source: NewSource) =>
    request<{ values: Leaf[] }>("POST", "/live/custom/look", source),
  addSource: (source: NewSource) => request<void>("POST", "/live/custom", source),
  removeSource: (id: string) => request<void>("DELETE", `/live/custom/${id}`),
  sources: () => request<LiveSource[]>("GET", "/live"),
  saveKey: (name: string, key: string) => request<void>("PUT", `/live/keys/${name}`, { key }),
  removeKey: (name: string) => request<void>("DELETE", `/live/keys/${name}`),
  testSearch: () => request<{ results: number }>("POST", "/live/test"),
  cancelRun: (id: string) => request<void>("POST", `/projects/${id}/cancel`),
  saveUnderstanding: (id: string, understanding: Understanding) =>
    request<void>("PUT", `/projects/${id}/understanding`, understanding),
  saveAnswers: (id: string, answers: GivenAnswer[]) =>
    request<void>("PUT", `/projects/${id}/answers`, answers),
  saveDecisions: (id: string, decisions: Decision[]) =>
    request<void>("PUT", `/projects/${id}/found`, decisions),
  addFile: (id: string, path: string) =>
    request<{ id: string }>("POST", `/projects/${id}/files`, { path }),
  removeFile: (id: string, file: string) =>
    request<void>("DELETE", `/projects/${id}/files/${file}`),
  plan: (id: string, version: number) =>
    request<SavedPlan>("GET", `/projects/${id}/plans/${version}`),
  follow: (id: string, version: number, way: number) =>
    request<void>("PUT", `/projects/${id}/track`, { version, way }),
  stopFollowing: (id: string) => request<void>("DELETE", `/projects/${id}/track`),
  markStep: (id: string, step: number, on: string | null) =>
    request<void>("PUT", `/projects/${id}/track/steps/${step}`, { on }),
  saveOutcome: (id: string, started: string, outcome: Outcome | null) =>
    request<void>("PUT", `/projects/${id}/track/outcome`, { started, outcome }),
  /** Answers with where the file ended up. */
  exportPlan: (path: string, kind: "pdf" | "md", document: Document) =>
    request<{ path: string }>("POST", "/export", { path, kind, document }),
  history: () => request<History>("GET", "/history"),
  models: () => request<Models>("GET", "/models"),
  modelAction: (id: string, action: "download" | "pause" | "cancel") =>
    request<void>("POST", `/models/${id}/${action}`),
  loadModel: (id: string, choice: { context: number | null; gpu_layers: number | null }) =>
    request<void>("POST", `/models/${id}/load`, choice),
  deleteModel: (id: string) => request<void>("DELETE", `/models/${id}`),
  unloadModel: () => request<void>("POST", "/models/unload"),
  testModel: (language: string) => request<TestResult>("POST", "/models/test", { language }),
  importModel: (path: string) => request<{ id: string }>("POST", "/models/import", { path }),
  setModelFolder: (path: string | null) => request<void>("PUT", "/models/folder", { path }),
};
