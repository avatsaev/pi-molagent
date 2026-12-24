// A285: the model and effort of a chat, and the last choice for a new one (extension/model.ts), with a stand-in for pi
// that does what pi 1.8 does: a change of model puts the effort back to pi's default, then tells model_select.
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export async function run({ check, assert, MIRROR }) {
  const { registerModel, SAVE_AFTER_MS } = await import(join(MIRROR, "model.mts"));
  const agent = mkdtempSync(join(tmpdir(), "molagent-model-")), file = join(agent, "molagent", "model.json");
  const last = () => { try { const c = JSON.parse(readFileSync(file, "utf8")); return `${c.model} ${c.effort}`; } catch { return "none"; } };
  const settle = () => new Promise(r => setTimeout(r, SAVE_AFTER_MS + 60));
  const argv = process.argv;
  const LEVELS = { plain: ["low", "medium", "high"] };
  async function chat({ branch = [], mode = "rpc", args = [], start = "old" } = {}) {
    const on = {}, state = { model: { provider: "p", id: start }, level: "medium" };
    const emit = async (t, e = {}) => { for (const h of on[t] ?? []) await h({ type: t, ...e }, ctx); };
    const setLevel = l => {
      const ok = LEVELS[state.model.id], now = ok && !ok.includes(l) ? "high" : l, before = state.level;
      state.level = now;
      if (now !== before) void emit("thinking_level_select", { level: now, previousLevel: before });
    };
    const setModel = async m => {
      const previousModel = state.model;
      state.model = m; setLevel("medium");
      await emit("model_select", { model: m, previousModel, source: "set" });
      return true;
    };
    const ctx = { mode, cwd: agent, get model() { return state.model; }, sessionManager: { getBranch: () => branch },
                  modelRegistry: { find: (provider, id) => id === "gone" ? undefined : { provider, id } } };
    registerModel({ on: (t, h) => { (on[t] ??= []).push(h); }, setModel, setThinkingLevel: setLevel, getThinkingLevel: () => state.level }, agent);
    process.argv = [argv[0], argv[1], ...args];
    try { await emit("resources_discover", { reason: "startup" }); } finally { process.argv = argv; }
    return { pick: id => setModel({ provider: "p", id }), effort: setLevel, close: () => emit("session_shutdown"), now: () => `${state.model.id} ${state.level}` };
  }
  const talk = (id, level) => [{ type: "model_change", provider: "p", modelId: "first" }, { type: "thinking_level_change", thinkingLevel: "low" },
    { type: "message" }, { type: "model_change", provider: "p", modelId: id }, { type: "thinking_level_change", thinkingLevel: level }];
  const got = [];
  const see = (what, is, want) => got.push({ what, is, want });

  let c = await chat(); see("no choice yet: pi's default", c.now(), "old medium"); see("nothing saved by a start", last(), "none");
  c.effort("high"); await settle(); await c.pick("new"); see("a change of model keeps the effort", c.now(), "new high"); await settle();
  see("saved", last(), "new high");
  c = await chat(); see("a new chat starts with the last choice", c.now(), "new high");
  c = await chat({ branch: talk("mine", "xhigh") }); see("an opened chat has its own", c.now(), "mine xhigh"); await settle();
  see("opening it changes no last choice", last(), "new high");
  await c.pick("plain"); see("a model without that effort takes the nearest", c.now(), "plain high"); await settle();
  await c.pick("other"); see("and the chat's effort is back with the next model", c.now(), "other xhigh"); await settle();
  see("the effort saved is the chosen one", last(), "other xhigh");
  c.effort("low"); await c.close(); see("an effort chosen just before the end is saved", last(), "other low");
  c = await chat({ branch: talk("gone", "high") }); see("a model pi does not have: pi's own stays, with the chat's effort", c.now(), "old high");
  c = await chat({ branch: talk("mine", "high"), args: ["--model", "p/old"] }); see("--model wins, in an opened chat too", c.now(), "old medium");
  c = await chat({ mode: "print" }); see("a script or subagent is left alone", c.now(), "old medium");
  await c.pick("script"); await settle(); see("and saves nothing", last(), "other low");
  writeFileSync(file, "{ broken"); c = await chat(); see("a broken model.json: pi's default", c.now(), "old medium");
  await c.pick("new"); await settle(); see("and the next choice writes it anew", last(), "new medium");
  const had = process.env.MOLAGENT_CONFIG; delete process.env.MOLAGENT_CONFIG;
  mkdirSync(agent, { recursive: true }); writeFileSync(join(agent, "molagent.json"), '{"model": {"remember": false}}\n');
  c = await chat(); see("model.remember false: pi's default", c.now(), "old medium");
  c.effort("high"); await settle(); await c.pick("other"); see("and pi's own reset", c.now(), "other medium"); await settle(); see("nothing saved", last(), "new medium");
  if (had !== undefined) process.env.MOLAGENT_CONFIG = had;
  rmSync(agent, { recursive: true, force: true });

  check("A285", "a chat keeps the model and effort chosen in it, a change of model keeps the effort, a new chat starts with the last choice; --model, scripts, subagents and model.remember false leave pi as it is", () => {
    const bad = got.filter(g => g.is !== g.want);
    assert(!bad.length, bad.map(g => `${g.what}: ${g.is}, want ${g.want}`).join(" | "));
    return `${got.length} cases`;
  });
}
