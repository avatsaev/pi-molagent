// partitions.mjs — the one rule for the partitions molagent never sends a job to (runner.slurm.avoid_partitions), and
// the partition /molagent:init's check job goes to. The doctor (extension/commands.ts), the config's cross-field check
// (extension/config.ts), init's questions, its check job and its dry run (lib/init.mjs, lib/dryrun.mjs) use it.
// Plain Node (ESM, no imports).

/** The partitions the config says never to use: runner.slurm.avoid_partitions, its strings only. */
export function avoidList(cfg) {
  const a = cfg?.runner?.slurm?.avoid_partitions;
  return Array.isArray(a) ? a.filter(x => typeof x === "string" && x !== "") : [];
}

/** Is this partition one the config says never to use? */
export function isAvoided(cfg, name) {
  return typeof name === "string" && name !== "" && avoidList(cfg).includes(name);
}

/** The scheduler's default partition as the probe found it (scheduler.slurm.partitions[].default), or null. */
export function probeDefaultPartition(probe) {
  const parts = probe?.scheduler?.slurm?.partitions;
  return Array.isArray(parts) ? parts.find(p => p && p.default)?.name ?? null : null;
}

/**
 * The partition a job of init goes to, always named: runner.slurm.default_partition (the one answered), else the
 * scheduler's default as the probe found it. Never one the config avoids. { partition, from: "config" | "probe" } or
 * { partition: null, why }.
 */
export function jobPartition(cfg, probe) {
  const set = cfg?.runner?.slurm?.default_partition;
  if (typeof set === "string" && set !== "") {
    if (isAvoided(cfg, set)) return { partition: null, why: `runner.slurm.default_partition is ${set}, which runner.slurm.avoid_partitions also lists` };
    return { partition: set, from: "config" };
  }
  const d = probeDefaultPartition(probe);
  if (!d) return { partition: null, why: "runner.slurm.default_partition is not set and the probe found no default partition of the scheduler" };
  if (isAvoided(cfg, d)) return { partition: null, why: `runner.slurm.default_partition is not set, and the scheduler's default partition ${d} is in runner.slurm.avoid_partitions` };
  return { partition: d, from: "probe" };
}
