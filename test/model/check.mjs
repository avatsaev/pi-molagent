// A285: the model and effort of a chat, and the last choice for a new one (extension/model.ts), with a stand-in for pi
// that does what pi 1.8 does: a change of model puts the effort back to pi's default and records both in the session,
// then tells model_select, but not when the same model is chosen again. Every case runs with the events at once and late.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export async function run({ check, assert, MIRROR }) {
  const { registerModel } = await import(join(MIRROR, "model.mts"));
  const argv = process.argv, had = process.env.MOLAGENT_CONFIG, got = [];
  delete process.env.MOLAGENT_CONFIG;
  const settle = () => new Promise(r => setTimeout(r, 5));
  const ALL = ["off", "minimal", "low", "medium", "high", "xhigh", "max"];
  const M = id => ({ provider: "p", id, reasoning: id !== "mute", thinkingLevelMap: id === "plain" ? {} : { xhigh: "xhigh", max: "max" } });
  const fit = (id, l) => id === "mute" ? "off" : id === "plain" && ALL.indexOf(l) > 4 ? "high" : l;
  for (const late of [false, true]) {
  const agent = mkdtempSync(join(tmpdir(), "molagent-model-")), file = join(agent, "molagent", "model.json");
  const last = () => { try { const c = JSON.parse(readFileSync(file, "utf8")); return `${c.model} ${c.effort}`; } catch { return "none"; } };
  async function chat({ branch = [], mode = "rpc", args = [], start = "old", level = "medium", reason = "startup", scoped = [] } = {}) {
    let n = 0;
    const on = {}, state = { model: M(start), level }, log = branch.map(e => ({ id: `b${n++}`, ...e }));
    const add = e => log.push({ id: `e${n++}`, ...e });
    const emit = async (t, e = {}) => { for (const h of on[t] ?? []) { if (late && t === "thinking_level_select") await null; await h({ type: t, ...e }, ctx); } };
    const setLevel = l => {
      const now = fit(state.model.id, l), before = state.level;
      state.level = now;
      if (now === before) return;
      add({ type: "thinking_level_change", thinkingLevel: now });
      void emit("thinking_level_select", { level: now, previousLevel: before });
    };
    const setModel = async (m, source = "set", given) => {
      const previousModel = state.model;
      state.model = m; add({ type: "model_change", provider: m.provider, modelId: m.id }); setLevel(given ?? "medium");
      if (previousModel.id !== m.id) await emit("model_select", { model: m, previousModel, source });
      return true;
    };
    const ctx = { mode, cwd: agent, get model() { return state.model; }, sessionManager: { getBranch: () => log, getEntries: () => log },
                  scopedModels: scoped.map(([id, thinkingLevel]) => ({ model: M(id), thinkingLevel })),
                  modelRegistry: { find: (provider, id) => id === "gone" ? undefined : M(id) } };
    registerModel({ on: (t, h) => { (on[t] ??= []).push(h); }, setModel: m => setModel(m), setThinkingLevel: setLevel, getThinkingLevel: () => state.level,
                    appendEntry: (customType, data) => add({ type: "custom", customType, data }) }, agent);
    process.argv = [argv[0], argv[1], ...args];
    try { await emit("resources_discover", { reason }); } finally { process.argv = argv; }
    await settle();
    return { log, pick: async id => { await setModel(M(id)); await settle(); }, cycle: async (id, l) => { await setModel(M(id), "cycle", l); await settle(); },
             effort: async l => { setLevel(l); await settle(); }, rush: async (l, id) => { setLevel(l); await null; await null; await setModel(M(id)); await settle(); },
             now: () => `${state.model.id} ${state.level}` };
  }
  const talk = (id, level) => [{ type: "model_change", provider: "p", modelId: "first" }, { type: "thinking_level_change", thinkingLevel: "low" },
    { type: "message" }, { type: "model_change", provider: "p", modelId: id }, { type: "thinking_level_change", thinkingLevel: level }];
  const see = (what, is, want) => got.push({ what: late ? `${what} (late events)` : what, is, want });

  let c = await chat(); see("no choice yet: pi's default", c.now(), "old medium"); see("nothing saved by a start", last(), "none");
  await c.effort("high"); await c.pick("new"); see("a change of model keeps the effort", c.now(), "new high");
  see("saved", last(), "new high");
  c = await chat(); see("a new chat starts with the last choice", c.now(), "new high");
  c = await chat({ branch: talk("mine", "xhigh") }); see("an opened chat has its own", c.now(), "mine xhigh");
  see("opening it changes no last choice", last(), "new high");
  await c.pick("plain"); see("a model without that effort takes the nearest", c.now(), "plain high");
  await c.pick("other"); see("and the chat's effort is back with the next model", c.now(), "other xhigh");
  see("the effort saved is the chosen one", last(), "other xhigh");
  await c.effort("low"); see("an effort alone is saved", last(), "other low");
  c = await chat({ branch: talk("gone", "high") }); see("a model pi does not have: pi's own stays, with the chat's effort", c.now(), "old high");
  c = await chat({ branch: talk("mine", "high"), args: ["--model", "p/old"] }); see("--model wins, in an opened chat too", c.now(), "old medium");
  c = await chat({ mode: "print" }); see("a script or subagent is left alone", c.now(), "old medium");
  await c.pick("script"); see("and saves nothing", last(), "other low");
  writeFileSync(file, "{ broken"); c = await chat(); see("a broken model.json: pi's default", c.now(), "old medium");
  await c.pick("new"); see("and the next choice writes it anew", last(), "new medium");
  // the review's cases
  c = await chat(); await c.effort("high"); await c.pick("other"); await c.pick("other"); see("the same model again keeps the effort", c.now(), "other high"); see("and the last choice", last(), "other high");
  await c.effort("low"); await c.effort("medium"); see("then pi's default level can be chosen", `${c.now()}, ${last()}`, "other medium, other medium");
  await c.pick("other"); await c.effort("high"); see("also after a reset that changed nothing", `${c.now()}, ${last()}`, "other high, other high");
  c = await chat({ branch: [...talk("first", "high"), { type: "message", message: { role: "assistant", provider: "p", model: "second" } }] });
  see("after going back in the tree: the model that answered last", c.now(), "second high");
  c = await chat({ scoped: [["a", "high"], ["b", "low"], ["c"]] }); await c.effort("xhigh"); await c.cycle("b", "low"); see("a level given with --models stands", c.now(), "b low");
  await c.effort("high"); await c.cycle("c"); see("a model without one keeps the chat's", c.now(), "c high");
  c = await chat(); await c.rush("xhigh", "new"); see("an effort and at once a model", `${c.now()}, ${last()}`, "new xhigh, new xhigh");
  await c.pick("mute"); see("a model without effort levels", `${c.now()}, ${last()}`, "mute off, mute xhigh");
  for (const reason of ["reload", "startup"]) {
    const d = await chat({ branch: [...c.log, { type: "message", message: { role: "user" } }], start: "mute", level: "off", reason });
    see(`${reason} there`, d.now(), "mute off"); await d.pick("new"); see(`and back, after ${reason}`, `${d.now()}, ${last()}`, "new xhigh, new xhigh");
  }
  await (await chat()).pick("elsewhere"); c = await chat({ reason: "reload", start: "new", level: "low" }); see("/reload of an empty chat takes no other chat's choice", c.now(), "new low");
  mkdirSync(agent, { recursive: true }); writeFileSync(join(agent, "molagent.json"), '{"model": {"remember": false}}\n');
  c = await chat(); see("model.remember false: pi's default", c.now(), "old medium");
  await c.effort("high"); await c.pick("other"); see("and pi's own reset", c.now(), "other medium"); see("nothing saved", last(), "elsewhere xhigh");
  rmSync(agent, { recursive: true, force: true });
  }
  if (had !== undefined) process.env.MOLAGENT_CONFIG = had;

  check("A285", "a chat keeps the model and effort chosen in it, a change of model keeps the effort, a new chat starts with the last choice; --model, scripts, subagents and model.remember false leave pi as it is; the same model again, going back in the tree, a level given with --models, a model without levels, /reload", () => {
    const bad = got.filter(g => g.is !== g.want);
    assert(!bad.length, bad.map(g => `${g.what}: ${g.is}, want ${g.want}`).join(" | "));
    return `${got.length} cases`;
  });
}
